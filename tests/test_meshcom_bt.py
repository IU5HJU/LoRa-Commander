"""Prove del driver MeshCom via Bluetooth contro un nodo finto. Le trame FROM_* sono prodotte dal codice del firmware
(encodeAPRS e blePhoneFrame di icssw-org/MeshCom-Firmware), non da un nodo vero."""
import asyncio
import hashlib
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from lora_commander.drivers import NotConnected, meshcom_bt
from lora_commander.hub import Hub
from lora_commander.storage import Store

from .test_hub import wait_for

FROM_DIRECT = bytes.fromhex("403a4dd548ae954e3043414c4c2d312c4e3043414c4c2d393e4e3043414c4c2d323a6369616f20c3a87b31323300"
                            "04030dbb1709237e6b2fe16000")
FROM_GROUP = bytes.fromhex("403a4dd548ae954e3043414c4c2d313e574944452c3232323a616c2067727570706f3a206f6b203e203100"
                           "04030cb61709237e6b2fe16000")
FROM_POSITION = bytes.fromhex("40214dd548ae954e3043414c4c2d312c4e3043414c4c2d393e2a21343334372e34304e2f30313035342e3030"
                              "452370726f76612f423d3038302f413d3030303136310004031"
                              "0961709237e6b2fe16000")
SENT_AT = 1798300000  # ora scritta nelle trame


def frame(source, target, text):
    body = b":" + bytes(4) + b"\x05" + f"{source}>{target}:{text}".encode() + b"\0\x04\x03"
    return b"@" + body + (sum(body) & 0xFFFF).to_bytes(2, "big") + bytes(4) + bytes(4) + b"\0"


class FakeNode:
    """Sta al posto della libreria bleak: un nodo MeshCom con nome, indirizzo e PIN."""
    address, name, pin = "AA:BB:CC:DD:EE:FF", "MC-1a2b-N0CALL-7", 0

    def __init__(self):
        self.written, self.client, self.fail_writes = [], None, False
        node = self

        class Scanner:
            @staticmethod
            async def find_device_by_filter(wanted, timeout):
                device = SimpleNamespace(address=node.address, name=node.name)
                return device if wanted(device, SimpleNamespace(local_name=node.name)) else None

        class Client:
            def __init__(self, device, disconnected_callback):
                self.lost = disconnected_callback

            async def __aenter__(self):
                self.loop = asyncio.get_running_loop()
                node.client = self
                return self

            async def __aexit__(self, *_):
                node.client = None

            async def start_notify(self, uuid, callback):
                self.callback = callback

            async def write_gatt_char(self, uuid, data, response):
                if node.fail_writes:
                    raise OSError("radio spenta")
                node.written.append(bytes(data))
                if data[1] == 0x10:
                    if node.pin and data[4:] != hashlib.sha256(b"%06d" % node.pin).digest():
                        self.lost(self)
                    else:
                        self.callback(None, bytearray(b'D{"TYP":"I","CALL":"N0CALL-7","BPIN":123}\0\0'))

        self.BleakScanner, self.BleakClient = Scanner, Client

    def notify(self, data):
        self.client.loop.call_soon_threadsafe(self.client.callback, None, bytearray(data))

    def drop(self):
        self.client.loop.call_soon_threadsafe(self.client.lost, self.client)


class MeshComBluetoothTest(unittest.TestCase):
    def start(self, node=None, **options):
        self.node = node or FakeNode()
        patch = mock.patch.object(meshcom_bt, "_bleak", lambda: self.node)
        patch.start()
        self.addCleanup(patch.stop)
        self.hub = Hub([{"id": "m", "driver": "meshcom-bt", "options": {"device": "N0CALL-7", **options}}], Store(),
                       first_delay=0.05)
        self.board = self.hub.boards["m"]
        self.hub.start()
        self.addCleanup(self.hub.stop)

    def connect(self, **options):
        self.start(**options)
        wait_for(lambda: self.board.driver._link)

    def messages(self):
        return [(m.direction, m.sender, m.recipient, m.text) for m in self.hub.store.last()]

    def nodes(self):
        return {n["node_id"]: n for n in self.hub.snapshot()["nodes"]}

    def test_receives_messages_and_positions(self):
        self.connect()
        self.assertEqual(self.board.status, "online")
        for data in (FROM_DIRECT, FROM_GROUP, FROM_POSITION):
            self.node.notify(data)
        wait_for(lambda: len(self.messages()) == 2 and self.nodes().get("N0CALL-1", {}).get("lat"))
        self.assertEqual(self.messages(), [("rx", "N0CALL-1", "N0CALL-2", "ciao è"),
                                           ("rx", "N0CALL-1", "222", "al gruppo: ok > 1")])
        node = self.nodes()["N0CALL-1"]
        self.assertAlmostEqual(node["lat"], 43.79)
        self.assertAlmostEqual(node["lon"], 10.9)
        self.assertEqual(node["battery"], 80)

    def test_time_of_queued_messages(self):
        for now, expected in ((SENT_AT + 3600, SENT_AT), (SENT_AT - 60, None), (SENT_AT + 30 * 86400, None)):
            with mock.patch.object(meshcom_bt.time, "time", lambda now=now: now):
                self.assertEqual(meshcom_bt.parse_frame(FROM_DIRECT).get("heard_at"), expected)

    def test_heard_list_gives_signal(self):
        self.connect()
        self.node.notify(b"D" + json.dumps({"TYP": "MH", "CALL": "N0CALL-3", "RSSI": -101, "SNR": 4, "AGE": 10}).encode()
                         + b"\0\0")
        wait_for(self.nodes)
        node = self.nodes()["N0CALL-3"]
        self.assertEqual((node["rssi"], node["snr"]), (-101, 4))
        self.assertAlmostEqual(self.hub.snapshot()["now"] - node["last_seen"], 600, delta=5)

    def test_send_and_no_duplicate_from_echo(self):
        self.connect()
        self.hub.send("m", "--reboot")
        self.hub.send("m", "ciao", "n0call-2")
        self.assertEqual(self.node.written[1:], [b"\x0d\xa0{*}--reboot", b"\x10\xa0{N0CALL-2}ciao"])
        self.node.notify(frame("N0CALL-7", "*", "--reboot"))
        self.node.notify(frame("N0CALL-7", "N0CALL-2", "ciao{123"))
        self.node.notify(frame("response", "*", "--comando"))
        self.node.notify(frame("N0CALL-7", "*", "dal pulsante"))
        wait_for(lambda: len(self.messages()) == 3)
        self.assertEqual([m[3] for m in self.messages()], ["--reboot", "ciao", "dal pulsante"])
        self.assertTrue(all(m[0] == "tx" and m[1] == "N0CALL-7" for m in self.messages()))

    def test_pin(self):
        node = FakeNode()
        node.pin = 42
        self.connect(node=node, pin=42)
        self.assertEqual(node.written[0][:4], b"\x24\x10\x20\x30")

    def test_wrong_pin_is_explained(self):
        node = FakeNode()
        node.pin = 42
        self.start(node=node, pin=1)
        wait_for(lambda: self.board.error)
        self.assertIn("PIN", self.board.error)
        with self.assertRaises(NotConnected):
            self.hub.send("m", "ciao")

    def test_reconnects_after_drop(self):
        self.connect()
        self.node.drop()
        wait_for(lambda: len(self.node.written) == 2 and self.board.driver._link)
        self.assertEqual(self.board.status, "online")

    def test_failed_write_is_not_stored(self):
        self.connect()
        self.node.fail_writes = True
        with self.assertRaises(NotConnected):
            self.hub.send("m", "ciao")
        self.assertEqual(self.messages(), [])

    def test_garbage_does_not_drop_the_link(self):
        self.connect()
        damaged = bytearray(FROM_DIRECT)
        damaged[-15] ^= 1
        with self.assertLogs("lora_commander", "WARNING") as logs:
            for data in (b"", b"D{", b"D[1]", b"@:", b"@A1234567", bytes(damaged)):
                self.node.notify(data)
            self.node.notify(FROM_GROUP)
            wait_for(self.messages)
        self.assertNotIn("BPIN", str(logs.output))
        self.assertEqual([m[3] for m in self.messages()], ["al gruppo: ok > 1"])
        self.assertIsNotNone(self.board.driver._link)

    def test_device_is_matched_by_address_name_or_callsign(self):
        for wanted, found in (("aa:bb:cc:dd:ee:ff", True), ("MC-1a2b-N0CALL-7", True), ("n0call-7", True),
                              ("N0CALL", False), ("AA:BB:CC:DD:EE:00", False)):
            driver = meshcom_bt.MeshComBluetoothDriver("m", {"device": wanted})
            device = SimpleNamespace(address=FakeNode.address, name=FakeNode.name)
            self.assertEqual(driver._is_wanted(device, SimpleNamespace(local_name=None)), found, wanted)

    def test_rejects_bad_options_and_text(self):
        for options in ({}, {"device": "X", "pin": 1234567}, {"device": "X", "pin": "abc"}):
            with self.assertRaises(ValueError):
                Hub([{"id": "m", "driver": "meshcom-bt", "options": options}], Store())
        self.connect()
        with self.assertRaises(ValueError):
            self.hub.send("m", "ciao", "DESTINATARIO-LUNGO")
        with self.assertRaises(ValueError):
            self.hub.send("m", "x" * 157, "N0CALL-22")


if __name__ == "__main__":
    unittest.main()
