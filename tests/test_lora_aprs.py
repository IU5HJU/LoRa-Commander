"""LoRa APRS: riconoscere gli apparati e ricevere da una scheda con il firmware iGate CA2RXU (KISS su rete)."""
import socket
import time
import unittest

from lora_commander import aprs
from lora_commander.hub import Hub
from lora_commander.storage import Store

NET = {"id": "net", "name": "APRS da Internet", "driver": "aprs", "options": {"callsign": "N0ME-12", "source": "internet"}}


def firmware_kiss(line):
    """Una riga TNC2 come la codifica il firmware (src/kiss_utils.cpp, encodeKISS)."""
    head, _, info = line.partition(":")
    source, _, rest = head.partition(">")
    destination, *path = rest.split(",")

    def address(call):
        used = call.endswith("*")
        call, _, ssid = call.rstrip("*").partition("-")
        return bytes(ord(c) << 1 & 255 for c in call[:6].ljust(6)) + bytes([(int(ssid or 0) << 1 | 0x60 | (0x80 if used else 0)) & 255])
    body = bytearray(b"".join(map(address, [destination, source, *path])))
    body[-1] |= 1
    return b"\xc0\x00" + bytes(body) + b"\x03\xf0" + info.encode() + b"\xc0"


def wait_for(check, seconds=5):
    end = time.time() + seconds
    while not check():
        if time.time() > end:
            raise AssertionError("tempo scaduto")
        time.sleep(0.02)


class DeviceTest(unittest.TestCase):
    def test_device_network(self):
        for tocall, network in {"APLRT1": "LoRa APRS", "APLHI0": "LoRa APRS", "APLRFD": "LoRa APRS", "APRSMC": "MeshCom", "APZVLR": "VoLoRa",
                                "APDW18": None, "APLINK": None, "APRS": None, "": None}.items():
            self.assertEqual(aprs.device_network(tocall), network, tocall)

    def test_internet_stations_say_their_network(self):
        hub = Hub([NET], Store())
        hub.feed.get = hub.vona.get = lambda: []
        hub.change_event("open", name="X", calls="N1OP N2OP")

        def net(text):
            hub.boards["net"].driver.handle(aprs.build_frame("X", "X", [], b"}" + text.encode()), hub.boards["net"])
        net("N1OP-9>APLRT1,WIDE1-1,qAR,N5GW-10:!4346.00N/01056.00E>in campo")
        net("N2OP-9>APDW18,TCPIP*,qAC,T2X:!4346.00N/01056.00E>")
        net("N1OP-9>APLRT1,WIDE1-1,qAR,N5GW-10::N0ME-12  :arrivato")
        net("N3WX-1>APLHM0,TCPIP*,qAC,T2X:!4346.00N/01056.00E_220/004g005t050h50b10150")
        s = hub.snapshot(internet=True)
        self.assertEqual({n["node_id"]: n["network"] for n in s["nodes"]}, {"N1OP-9": "LoRa APRS", "N2OP-9": None, "N3WX-1": "LoRa APRS"})
        self.assertEqual((s["messages"][0]["network"], s["weather"][0]["network"]), ("LoRa APRS", "LoRa APRS (Internet)"))
        places = {p["station"]: p["network"] for p in hub.store.event_positions(hub.event.id)}
        self.assertEqual(places, {"N1OP-9": "LoRa APRS (Internet)", "N2OP-9": "APRS-IS (Internet)"})
        again = Hub([NET], hub.store)
        self.assertEqual(again.nodes["net", "N1OP-9", True].network, "LoRa APRS")


class BoardTest(unittest.TestCase):
    def setUp(self):
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.config = {"id": "lora", "name": "LoRa APRS", "driver": "aprs", "network": "LoRa APRS",
                       "options": {"host": "127.0.0.1", "port": self.server.getsockname()[1], "callsign": "N0ME-7"}}

    def test_receive(self):
        hub = Hub([self.config], Store())
        hub.start()
        self.addCleanup(hub.stop)
        self.server.settimeout(5)
        board, _ = self.server.accept()
        self.addCleanup(board.close)
        data = b"".join(map(firmware_kiss, [
            "N1OP-9>APLRT1,WIDE1-1:!4346.00N/01056.00E>via radio",
            "N1OP-9>APLRT1,N5DG-3*,WIDE2-1::N0ME-7   :ciao{12",
            "N7WX-1>APLRG1:!4340.00N/01100.00E_220/004g005t050h50b10150",
            "N8IS-1>APRS,TCPIP*,qAC,T2TEST:!4346.00N/01056.00E>preso da APRS-IS"]))
        for i in range(0, len(data), 50):  # la rete spezza i pacchetti dove capita
            board.sendall(data[i:i + 50])
        wait_for(lambda: len(hub.nodes) == 3)
        s = hub.snapshot()
        self.assertEqual({n["node_id"] for n in s["nodes"]}, {"N1OP-9", "N7WX-1"})  # niente Internet sulle mappe radio
        self.assertEqual([(m["sender"], m["recipient"], m["text"]) for m in s["messages"]], [("N1OP-9", "N0ME-7", "ciao")])
        self.assertEqual([(w["station"], w["network"], w["internet"]) for w in s["weather"]], [("N7WX-1", "LoRa APRS", False)])
        self.assertEqual(hub.nodes["lora", "N8IS-1", True].internet, True)
        self.assertEqual(hub.boards["lora"].driver._sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE), 1)
        with self.assertRaises(ValueError):  # non si trasmette
            hub.send("lora", "prova")

    def test_disabled_board(self):
        self.assertEqual(list(Hub([{**self.config, "enabled": False}, NET], Store()).boards), ["net"])


if __name__ == "__main__":
    unittest.main()
