"""Taratura della radio: livelli audio di Dire Wolf, porte seriali e CAT con Hamlib, su una radio finta."""
import json
import os
import pty
import shutil
import tempfile
import threading
import time
import tty
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from lora_commander import cat, direwolf
from lora_commander.hub import Hub
from lora_commander.server import Server
from lora_commander.storage import Store


def wait_for(condition, timeout=12.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("condizione non raggiunta")


class FakeRadio:
    """Una seriale virtuale con in fondo una FT-817 (comandi di 5 byte) o una Yaesu recente («ID;»)."""

    def __init__(self, kind):
        self.master, slave = pty.openpty()
        tty.setraw(slave)
        self.path, self.slave, self.kind, self.heard, self.open = os.ttyname(slave), slave, kind, [], True
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        buffer = b""
        while self.open:
            try:
                buffer += os.read(self.master, 64)
            except OSError:
                return
            while self.kind == "FT-817" and len(buffer) >= 5:
                command, buffer = buffer[:5], buffer[5:]
                self.heard.append(command)
                os.write(self.master, bytes.fromhex("1448000008") if command[4] == 3 else b"\0")
            while self.kind == "ID" and b";" in buffer:
                command, _, buffer = buffer.partition(b";")
                self.heard.append(command)
                if command.endswith(b"ID"):
                    os.write(self.master, b"ID0570;")

    def close(self):
        self.open = False
        os.close(self.slave)
        os.close(self.master)

    def port(self, role="cat"):
        return {"device": self.path, "path": self.path, "product": "finta", "role": role, "radio": True}


class LevelsTest(unittest.TestCase):
    def test_lines_of_direwolf(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "livelli.json"
            self.assertIsNone(direwolf.levels(path))
            monitor = direwolf.Monitor(path)
            for line in ("Digipeater WIDE2 (probably N1AAA-1) audio level = 119(15/6)     \n", "N2BBB audio level = 5(0/0)\n", "\n",
                         "[0.3] N2BBB>APRS:testo audio level = 900(1/1)\n", "ADEVICE0: Sample rate approx. 44.1 k, 0 errors, receive audio level CH0 3\n"):
                monitor.line(line, 10.0)
            data = direwolf.levels(path)
            self.assertEqual([(p["call"], p["level"]) for p in data["packets"]], [("N1AAA-1", 119), ("N2BBB", 5)])
            self.assertEqual((data["live"], data["rate"], data["errors"], len(data["log"])), (3, 44.1, 0, 3))
        direwolf.Monitor(Path("/non/esiste/x.json")).line("ADEVICE0: Sample rate approx. 44.1 k, 0 errors, receive audio level CH0 3", 1.0)

    def test_every_second_stays_out_of_the_journal(self):
        for line in ("ADEVICE0: Sample rate approx. 44.1 k, 0 errors, receive audio level CH0 3", "Audio input level is too high. This may"):
            self.assertIsNone(direwolf.KEEP.search(line))


class PortsTest(unittest.TestCase):
    def test_roles_without_opening(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            hub = root / "usb1/1-1/1-1.4"
            for number, (name, role) in enumerate((("ttyUSB0", "Enhanced Com Port"), ("ttyUSB1", "Standard Com Port"))):
                place = hub / f"1-1.4.1/1-1.4.1:1.{number}"
                (place / name).mkdir(parents=True)
                (place / "bInterfaceNumber").write_text(f"0{number}\n")
                (place / "interface").write_text(role + "\n")
                (root / "class/tty" / name).mkdir(parents=True)
                (root / "class/tty" / name / "device").symlink_to(place / name)
            (hub / "1-1.4.1/idVendor").write_text("10c4")
            (hub / "1-1.4.1/product").write_text("CP2105")
            sound = hub / "1-1.4.2/1-1.4.2:1.0"
            sound.mkdir(parents=True)
            (hub / "1-1.4.2/idVendor").write_text("08bb")
            (root / "class/sound/card3").mkdir(parents=True)
            (root / "class/sound/card3/device").symlink_to(sound)
            found = cat.ports(root / "class", root / "dev")
        self.assertEqual([(Path(p["device"]).name, p["role"], p["radio"], p["product"]) for p in found],
                         [("ttyUSB0", "cat", True, "CP2105"), ("ttyUSB1", "ptt", True, "CP2105")])


class CatTest(unittest.TestCase):
    def radio(self, kind):
        radio = FakeRadio(kind)
        self.addCleanup(radio.close)
        return radio

    def test_identify(self):
        old, new = self.radio("FT-817"), self.radio("ID")
        self.assertEqual(cat.identify(old.path), {"model": 1020, "speed": 38400, "id": "FT-817"})
        self.assertEqual(cat.identify(new.path)["model"], 1035)
        self.assertEqual({c[4] for c in old.heard}, {3})  # alla radio è arrivata solo la lettura della frequenza
        self.assertLessEqual({c.strip(b"\0\x03") for c in new.heard}, {b"", b"ID"})

    @unittest.skipUnless(shutil.which("rigctl"), "manca Hamlib")
    def test_reads_the_radio_and_cannot_transmit(self):
        radio, saved = self.radio("FT-817"), []
        link = cat.Cat(None, saved.append, lambda: [radio.port()])
        link.start()
        self.addCleanup(lambda: (link.stop(), link.thread.join(10)))
        config = {"model": 1020, "port": radio.path, "speed": 38400}
        link.configure(config)
        self.assertEqual(saved, [config])
        wait_for(lambda: link.state()["status"] == "online")
        self.assertEqual((link.state()["frequency"], link.state()["mode"]), (144_800_000, "FM"))
        self.assertEqual(set(cat.QUESTIONS.values()), {b"f\n", b"m\n"})
        self.assertLessEqual({c[4] for c in radio.heard}, {0x03, 0xbb})  # lettura di frequenza e memoria; 08 sarebbe il PTT
        self.assertEqual(link.search(radio.path)["model"], 1020)  # rigctl lascia la porta e poi riprende
        wait_for(lambda: link.state()["status"] == "online")
        link.configure(None)
        wait_for(lambda: link.state()["status"] == "off")
        self.assertIsNone(saved[-1])

    @unittest.skipUnless(shutil.which("rigctl"), "manca Hamlib")
    def test_silent_radio(self):
        radio = self.radio("spenta")
        link = cat.Cat({"model": 1020, "port": radio.path, "speed": 4800}, ports=lambda: [radio.port()])
        with mock.patch.object(cat, "REPLY_SECONDS", 1.0):
            link.start()
            wait_for(lambda: link.state()["status"] == "offline")
            self.assertIn("non risponde", link.state()["error"])
            link.stop()
            link.thread.join(10)
        self.assertFalse(link.thread.is_alive())

    def test_wrong_choices(self):
        link = cat.Cat(ports=lambda: [{**FakePort, "role": "ptt", "path": "/ptt"}, FakePort])
        link._models = [{"id": 1020, "brand": "Yaesu", "name": "FT-817"}]
        good = {"model": 1020, "port": "/cat", "speed": 4800}
        for bad in ({"port": "/ptt"}, {"port": "/etc/passwd"}, {"port": None}, {"model": 5}, {"model": "1020"}, {"speed": 1}):
            with self.assertRaises(ValueError, msg=bad):
                link.configure({**good, **bad})
        self.assertIsNone(link.config)
        with self.assertRaises(ValueError):
            link.search("/ptt")


FakePort = {"device": "/cat", "path": "/cat", "product": "x", "role": "cat", "radio": True}


class PageTest(unittest.TestCase):
    def test_api(self):
        store = Store()
        hub = Hub([{"id": "vhf", "name": "VHF", "driver": "aprs", "options": {"callsign": "N0ME-8", "audio": "CODEC"}}], store)
        hub.cat.ports, hub.cat._models = lambda: [FakePort], [{"id": 1020, "brand": "Yaesu", "name": "FT-817"}]
        server = Server(("127.0.0.1", 0), hub, login=None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), store.close()))
        url = f"http://127.0.0.1:{server.server_port}/api/radio"

        def post(**data):
            request = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
            try:
                return urllib.request.urlopen(request).status
            except urllib.error.HTTPError as error:
                return error.code
        with mock.patch.object(direwolf, "levels", lambda: {"ts": 1}):
            state = json.load(urllib.request.urlopen(url))
        self.assertEqual((state["cards"][0]["card"], state["audio"], state["ports"], state["cat"]["status"]), ("CODEC", {"ts": 1}, [FakePort], "off"))
        self.assertEqual(json.load(urllib.request.urlopen(url + "/models"))["models"][0]["id"], 1020)
        choice = {"model": 1020, "port": "/cat", "speed": 4800}
        self.assertEqual([post(action="save", **choice), post(action="save", **{**choice, "port": "/x"}), post(action="boh"), post(action="save")], [200, 400, 400, 400])
        self.assertEqual(Hub([], store).cat.config, choice)  # resta dopo un riavvio
        self.assertEqual(post(action="off"), 200)
        self.assertIsNone(Hub([], store).cat.config)


if __name__ == "__main__":
    unittest.main()
