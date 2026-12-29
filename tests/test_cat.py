"""Taratura della radio: livelli audio di Dire Wolf, porte seriali e CAT con Hamlib, su una radio finta."""
import json
import os
import pty
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from lora_commander import afsk, aprs, cat, direwolf, radio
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


class RadioTest(unittest.TestCase):
    """Qualsiasi radio: con o senza CAT, con ogni tipo di PTT. Nessuna porta vera viene aperta."""
    BOARD = {"id": "vhf", "name": "VHF", "driver": "aprs", "options": {"callsign": "N0ME-8", "audio": "CODEC", "port": 1}}
    PTT = {**FakePort, "path": "/dev/finta1", "device": "/dev/finta1", "role": "ptt"}
    CAT = {**FakePort, "path": "/dev/finta0", "device": "/dev/finta0"}

    def hub(self, folder, store=None):
        hub = Hub([self.BOARD], store or Store(), radio_file=Path(folder) / "radio.json")
        hub.cards = lambda: [{"id": "CODEC", "output": True}, {"id": "Mic", "output": False}]
        hub.cat.ports, hub.cat._models = lambda: [self.CAT, self.PTT], [{"id": 1035, "brand": "Yaesu", "name": "FT-991"}]
        return hub

    def test_receives_only_until_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store()
            hub = self.hub(folder, store)
            conf = lambda: direwolf.radio_configuration(self.BOARD["options"], json.loads((Path(folder) / "radio.json").read_text()))
            hub.change_radio({"audio": "CODEC", "ptt": "RTS", "port": "/dev/finta1", "tx": False})
            self.assertNotIn("PTT", conf())  # scelta la porta, ma con la trasmissione spenta non si apre
            self.assertIn("DEV=0 null", conf())
            with self.assertRaises(ValueError):
                hub.send("vhf", "ciao")
            hub.change_radio({"audio": "CODEC", "ptt": "RTS DTR", "port": "/dev/finta1", "tx": True})
            self.assertIn("PTT /dev/finta1 RTS DTR\n", conf())
            self.assertEqual(hub.boards["vhf"].driver.max_text_bytes, 67)
            self.assertTrue(self.hub(folder, store).boards["vhf"].driver.tx)  # resta dopo un riavvio
            for method, line in (("CM108", "PTT CM108\n"), ("VOX", "MODEM 1200\nKISSPORT")):
                hub.change_radio({"ptt": method, "tx": True, "port": "/dev/finta1"})
                self.assertIn(line, conf())
                self.assertIsNone(hub.radio["port"])

    def test_wrong_radio(self):
        with tempfile.TemporaryDirectory() as folder:
            hub = self.hub(folder)
            for bad in ({"ptt": "RTS"}, {"ptt": "RTS", "port": "/etc/passwd"}, {"ptt": "GPIO"}, {"ptt": "CAT"}, {"tx": True}, {"tx": 1}, {"audio": "x"},
                        {"audio": "Mic", "ptt": "VOX", "tx": True}):
                with self.assertRaises(ValueError, msg=bad):
                    hub.change_radio(bad)
            self.assertEqual(hub.radio, radio.DEFAULT)
            for chosen in ({"tx": True, "ptt": "none"}, {"tx": True, "ptt": "RTS", "port": "/dev/x\nIGTXVIA 0"}):
                with self.assertRaises(ValueError):
                    direwolf.radio_configuration(self.BOARD["options"], chosen)

    def test_cat_and_ptt_never_share_a_port(self):
        with tempfile.TemporaryDirectory() as folder:
            hub, choice = self.hub(folder), {"model": 1035, "port": "/dev/finta0", "speed": 38400}
            hub.change_radio({"ptt": "DTR", "port": "/dev/finta0"})
            with mock.patch.object(cat.os, "open", side_effect=AssertionError("porta aperta")):
                for wrong in (lambda: hub.cat.search("/dev/finta0"), lambda: hub.cat.configure(choice)):
                    with self.assertRaisesRegex(ValueError, "PTT"):
                        wrong()
            hub.change_radio({"ptt": "none"})
            hub.cat.configure(choice)
            with self.assertRaises(ValueError):
                hub.change_radio({"ptt": "RTS", "port": "/dev/finta0"})
            hub.change_radio({"ptt": "CAT", "tx": True})
            self.assertTrue(hub.cat.lent)  # la porta passa a Dire Wolf
            self.assertIn("PTT RIG 1035 /dev/finta0 38400\n", direwolf.radio_configuration(self.BOARD["options"], json.loads((Path(folder) / "radio.json").read_text())))
            with self.assertRaises(ValueError):
                hub.cat.configure(None)

    def test_ptt_key_always_releases(self):
        calls = []
        def ioctl(fd, what, mask):
            calls.append((what, struct.unpack("I", mask)[0]))
            if fail and what == termios.TIOCMBIS:
                raise OSError("guasto")
        both = termios.TIOCM_RTS | termios.TIOCM_DTR
        for fail in (False, True):
            calls.clear()
            with mock.patch.object(radio.fcntl, "ioctl", ioctl), mock.patch.object(radio.time, "sleep"):
                if fail:
                    with self.assertRaises(OSError):
                        radio.key("/dev/null", "RTS")
                else:
                    radio.key("/dev/null", "RTS")
            self.assertEqual(calls, [(termios.TIOCMBIC, both), (termios.TIOCMBIS, termios.TIOCM_RTS), (termios.TIOCMBIC, both)])
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(radio, "key") as key:
            hub = self.hub(folder)
            with self.assertRaises(ValueError):
                hub.test_ptt()
            key.assert_not_called()

    def test_volume(self):
        text = ("Simple mixer control 'Mic',0\n  Capabilities: cvolume\n  Mono: Capture 3 [10%]\nSimple mixer control 'PCM',0\n"
                "  Capabilities: pvolume pswitch\n  Front Left: Playback 56 [74%] [-20.00dB] [on]\n")
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(radio.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout=text)
            hub = self.hub(folder)
            self.assertEqual(hub.radio_state()["volume"], {"control": "PCM", "percent": 74, "db": -20.0})
            hub.change_volume(40)
            self.assertEqual(run.call_args[0][0], ["amixer", "-c", "CODEC", "sset", "PCM", "40%", "unmute"])
            hub.change_radio({"ptt": "VOX"})
            self.assertEqual(hub.radio["volume"], 40)  # cambiare PTT non lo perde
            for bad in (-1, 101, "40", True, None):
                with self.assertRaises(ValueError, msg=bad):
                    hub.change_volume(bad)
        self.assertTrue(direwolf.same_radio('{"tx": false, "volume": 1}', '{"tx": false, "volume": 9}'))
        self.assertFalse(direwolf.same_radio('{"tx": false}', '{"tx": true}'))

    def test_packet_and_who_repeated_it(self):
        with tempfile.TemporaryDirectory() as folder:
            hub, sent, log = self.hub(folder), [], []

            def play(card, wav):
                sent.append((card, wav))
                log.extend(f"[0.3] N0ME-8>APZLRC,{path}:>LoRa-Commander {mark}" for path in ("IR5X,WIDE1*,WIDE2-1", "IR5P*,WIDE2-1", "IR5X,WIDE1,IR5P,WIDE2*", "WIDE1-1"))
                log.append("[0.3] N0ME-8>APZLRC,IR9OLD*:>LoRa-Commander prova vecchia")
            mark = "prova abcd"
            levels = lambda: {"live": 3, "log": log}
            with mock.patch.object(radio, "play", play), mock.patch.object(direwolf, "levels", levels), mock.patch("lora_commander.hub.secrets.token_hex", lambda n: "abcd"), \
                    mock.patch.object(radio, "key", side_effect=lambda port, method, action: action()) as key:
                with self.assertRaises(ValueError):
                    hub.test_packet()  # nessun PTT scelto
                self.assertEqual(sent, [])
                hub.change_radio({"ptt": "RTS", "port": "/dev/finta1"})
                self.assertEqual(hub.test_packet(), ["IR5X", "IR5P"])
                self.assertEqual((key.call_args[0][:2], sent[0][0]), (("/dev/finta1", "RTS"), "CODEC"))
                hub.change_radio({"ptt": "RTS", "port": "/dev/finta1", "tx": True})
                with self.assertRaises(ValueError):
                    hub.test_packet()  # la scheda è di Dire Wolf
                self.assertEqual(len(sent), 1)

    @unittest.skipUnless(shutil.which("atest"), "manca Dire Wolf")
    def test_direwolf_understands_the_packet(self):
        frame = aprs.build_frame("N0ME-8", "APZLRC", ["WIDE1-1"], b">LoRa-Commander prova \x7f~~~")  # molti uno di fila
        self.assertEqual(afsk.crc(b"123456789"), 0x906E)  # valore noto di CRC-16/X-25
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "p.wav"
            path.write_bytes(afsk.sound(frame))
            out = subprocess.run(["atest", "-B", "1200", str(path)], capture_output=True, text=True, errors="replace").stdout
        self.assertIn("N0ME-8>APZLRC,WIDE1-1:>LoRa-Commander prova", out)

    def test_direwolf_restarts_with_the_new_radio(self):
        with tempfile.TemporaryDirectory() as folder:
            config, program, seen = Path(folder) / "config.json", Path(folder) / "finto", Path(folder) / "visti"
            config.write_text(json.dumps({"boards": [self.BOARD]}))
            program.write_text(f'#!/bin/sh\ngrep -E "ADEVICE|PTT" "$2" >> {seen}\necho fine >> {seen}\nexec sleep 30\n')
            program.chmod(0o755)
            child = subprocess.Popen([sys.executable, "-m", "lora_commander.direwolf", str(config), str(program), "radio"], stdout=subprocess.DEVNULL)
            try:
                wait_for(lambda: seen.exists() and seen.read_text().count("fine") == 1)
                (Path(folder) / "radio.json").write_text(json.dumps({"audio": "Altra", "ptt": "DTR", "port": "/dev/finta1", "tx": True}))
                wait_for(lambda: seen.read_text().count("fine") == 2)
                child.terminate()
                self.assertEqual(child.wait(5), 0)
            finally:
                child.kill()
                child.wait()
            self.assertEqual(seen.read_text().splitlines(), ["ADEVICE plughw:CARD=CODEC,DEV=0 null", "fine",
                                                             "ADEVICE plughw:CARD=Altra,DEV=0 plughw:CARD=Altra,DEV=0", "PTT /dev/finta1 DTR", "fine"])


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
