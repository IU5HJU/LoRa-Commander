"""La radio dei bollettini scelta dalla pagina Motore: controlli, file, Dire Wolf, cambio a programma acceso. Nessuna radio."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from lora_commander import bulletin_radio, direwolf, radio
from lora_commander.hub import Hub
from lora_commander.server import Server
from lora_commander.storage import Store
from tests.test_bulletin_boards import KEY, Air

CARDS = [{"id": "CODEC", "output": True}, {"id": "Device", "output": True}, {"id": "Mic", "output": False}]
PORTS = [{"path": p, "device": p, "role": "", "radio": False, "product": "x"} for p in ("/dev/ttyUSB0", "/dev/ttyUSB1")]
BRIDGE = {"role": "bridge", "callsign": "n1pnt-6", "key": KEY, "modem": "local", "audio": "Device", "ptt": "RTS", "serial": "/dev/ttyUSB1", "speed": 9600, "burst": 30, "tx": False}
APRS = {"id": "vhf", "name": "Radio APRS", "driver": "aprs", "options": {"callsign": "N1PNT-8", "audio": "CODEC"}}


class RadioTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(bulletin_radio, "place", lambda card: "1-1.3:1.0"))

    def hub(self, boards=(APRS,)):
        hub = Hub(boards, Store(), first_delay=.1, radio_file=self.folder / "radio.json")
        hub.cards, hub.cat.ports = lambda: CARDS, lambda: PORTS
        hub.radio["port"] = "/dev/ttyUSB0"
        self.addCleanup(hub.stop)
        return hub

    def test_saved_and_reread(self):
        hub = self.hub()
        self.assertNotIn("bollettini", hub.boards)
        hub.change_bulletin_radio(BRIDGE)
        self.assertEqual(hub.boards["bollettini"].driver.callsign, "N1PNT-6")
        file = self.folder / "bollettini.json"
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(KEY, json.dumps(hub.bulletin_state()))  # la chiave non torna mai alla pagina
        self.assertNotIn(KEY, json.dumps(hub.snapshot()))
        hub.change_bulletin_radio({**BRIDGE, "key": "", "speed": 1200})  # vuota: resta quella di prima
        again = self.hub()
        self.assertEqual((again.bulletin_radio["key"], again.boards["bollettini"].driver.speed), (KEY, 1200))
        again.change_bulletin_radio({"role": "off"})
        self.assertNotIn("bollettini", again.boards)
        self.assertNotIn("bollettini", self.hub().boards)

    def test_page_wins_over_config(self):
        board = {"id": "ponte", "driver": "bulletin", "options": {"role": "bridge", "callsign": "N1PNT-6", "key": KEY, "speed": 9600}}
        hub = self.hub([APRS, board])
        self.assertEqual((hub.bulletin_radio["role"], hub.bulletin_radio["modem"], hub.bulletin_radio["speed"]), ("bridge", "local", 9600))
        hub.change_bulletin_radio({"callsign": "N1PNT-5"})
        self.assertEqual(self.hub([APRS, board]).boards["ponte"].driver.callsign, "N1PNT-5")

    def test_broken_file_does_not_stop_the_program(self):
        for text in ("{", "[]", '{"role": "bridge"}'):
            (self.folder / "bollettini.json").write_text(text)
            self.assertEqual(list(self.hub().boards), ["vhf"])

    def test_wrong_choices(self):
        hub = self.hub()
        for bad, why in (({"callsign": "N1PNT-8"}, "Radio APRS"), ({"callsign": "N1PNT-16"}, "SSID"), ({"callsign": "N0CALL-5"}, "nominativo"), ({"key": "corta"}, "16"), ({"key": ""}, "chiave"),
                         ({"audio": "CODEC"}, "APRS"), ({"audio": "Altra"}, "collegata"), ({"serial": "/dev/ttyUSB0"}, "PTT della radio APRS"), ({"serial": "/dev/ttyUSB9"}, "porta"),
                         ({"tx": True, "ptt": "none"}, "PTT"), ({"tx": True, "audio": "Mic"}, "uscita"), ({"tx": True, "audio": None}, "scheda audio"), ({"speed": 2400}, "velocità"),
                         ({"modem": "network", "host": "127.0.0.1", "port": 8011}, "sua frequenza"), ({"modem": "network", "host": "", "port": 8021}, "indirizzo"), ({"modem": "network", "host": "a b"}, "indirizzo"),
                         ({"burst": 1}, "secondi"), ({"tx": 1}, "valida"), ({"altro": 1}, "sconosciuta"), ({"role": "x"}, "centrale operativa")):
            with self.subTest(bad), self.assertRaisesRegex(ValueError, why):
                hub.change_bulletin_radio({**BRIDGE, **bad})
        self.assertFalse((self.folder / "bollettini.json").exists())
        hub.change_bulletin_radio(BRIDGE)
        for taken in ({"audio": "Device", "ptt": "none", "tx": False}, {"audio": "CODEC", "ptt": "RTS", "port": "/dev/ttyUSB1", "tx": False}):  # vale anche al contrario
            with self.assertRaisesRegex(ValueError, "bollettini"):
                hub.change_radio(taken)

    def test_other_port_of_the_aprs_interface(self):
        hub, both = self.hub(), [f"/dev/serial/by-id/usb-CP2105_006B-if0{n}-port0" for n in (0, 1)]
        hub.cat.ports = lambda: [{**PORTS[0], "path": p} for p in (*both, "/dev/serial/by-id/usb-CP2105_0077-if00-port0")]
        hub.radio["port"] = both[1]
        self.assertEqual([p["used"] for p in hub.bulletin_state()["ports"]], ["la radio APRS", "il PTT della radio APRS", ""])
        with self.assertRaisesRegex(ValueError, "radio APRS"):
            hub.change_bulletin_radio({**BRIDGE, "serial": both[0]})

    def test_direwolf_cannot_transmit_until_allowed(self):
        chosen = {**bulletin_radio.DEFAULT, **BRIDGE, "callsign": "N1PNT-6", "place": "1-1.3:1.0"}
        text = bulletin_radio.configuration(chosen)
        self.assertIn("ADEVICE plughw:CARD=Device,DEV=0 null\n", text)
        self.assertNotIn("PTT", text)
        text = bulletin_radio.configuration({**chosen, "tx": True})
        self.assertIn("PTT /dev/ttyUSB1 RTS\n", text)
        self.assertIn("MODEM 9600\n", text)
        self.assertNotIn(KEY, text)
        for idle in ({"role": "off"}, {"modem": "network"}, {"audio": None}):
            self.assertIsNone(bulletin_radio.configuration({**chosen, **idle}))
        with self.assertRaisesRegex(ValueError, "presa USB"):  # due interfacce uguali che si sono scambiate il nome
            bulletin_radio.configuration({**chosen, "place": "1-1.4:1.0"})

    def test_from_the_page_to_the_other_computer(self):
        air = Air()
        self.addCleanup(air.close)
        hub = self.hub()
        hub.start()
        net = {**BRIDGE, "modem": "network", "host": "127.0.0.1", "port": air.port, "speed": 100_000, "tx": True}
        def wait(what):
            end = time.time() + 8
            while not what():
                self.assertLess(time.time(), end)
                time.sleep(.05)
        hub.bulletin_data = lambda: {"operators": [("N1OP-9", 43.7, 10.9, time.time())]}
        hub.change_bulletin_radio(net)
        wait(lambda: any(b"{{1O" in f for f in air.said))
        first = hub.bulletin_thread
        hub.change_bulletin_radio({"tx": False})  # si ferma subito, senza riavviare il programma
        self.assertFalse(first.is_alive())
        said = len(air.said)
        time.sleep(.6)
        self.assertEqual(len(air.said), said)
        hub.change_bulletin_radio({"role": "central", "tx": True})
        self.assertEqual(hub.snapshot()["bulletins"]["boards"][0]["role"], "central")
        wait(lambda: hub.boards["bollettini"].status == "online")
        hub.central.rivers["TOS01004005"] = {"ts": 1.0, "level": 1.0, "state": "below", "change1": None}
        hub.change_bulletin_radio({"speed": 9600})
        self.assertIn("TOS01004005", hub.central.rivers)  # ciò che si è ricevuto resta

    def test_ptt_and_volume(self):
        hub = self.hub()
        with self.assertRaises(ValueError):
            hub.test_bulletin_ptt()
        hub.change_bulletin_radio(BRIDGE)
        with mock.patch.object(radio, "key") as key, mock.patch.object(radio, "set_volume") as volume:
            hub.test_bulletin_ptt()
            key.assert_called_once_with("/dev/ttyUSB1", "RTS")
            hub.change_bulletin_volume(40)
            volume.assert_called_once_with("Device", 40)
            hub.change_bulletin_radio({"tx": True})
            with self.assertRaisesRegex(ValueError, "spegnila"):
                hub.test_bulletin_ptt()
        self.assertEqual(bulletin_radio.load(self.folder / "bollettini.json")["volume"], 40)

    def test_api(self):
        hub = self.hub()
        server = Server(("127.0.0.1", 0), hub, None, None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/bulletins"
        def post(data):
            try:
                return urllib.request.urlopen(urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})).status
            except urllib.error.HTTPError as error:
                return error.code
        self.assertEqual([post({"action": "radio", "radio": BRIDGE}), post({"action": "radio", "radio": 3}), post({"action": "radio"}), post({"action": "x"}), post({"live": True}), post({"live": 1})],
                         [200, 400, 400, 400, 200, 400])
        with urllib.request.urlopen(url) as reply:
            state = json.load(reply)
        self.assertEqual((state["radio"]["key"], [c["used"] for c in state["inputs"]], state["ports"][0]["used"]), (True, [True, False, False], "il PTT della radio APRS"))

    def test_launcher_waits_then_follows_the_page(self):
        """Il servizio resta acceso senza aprire niente; appena si salva parte Dire Wolf, qui uno finto."""
        fake, file = self.folder / "direwolf", self.folder / "bollettini.json"
        fake.write_text('#!/bin/sh\necho "Ready to accept KISS"\ncp "$2" ' + str(self.folder / "visto") + "\nexec sleep 60\n")
        fake.chmod(0o755)
        child = subprocess.Popen([sys.executable, "-m", "lora_commander.direwolf", str(self.folder / "config.json"), str(fake), "bulletins"], stdout=subprocess.PIPE, text=True,
                                 cwd=Path(__file__).parent.parent, env={**os.environ, "PYTHONUNBUFFERED": "1"})
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.kill)
        self.assertIn("in attesa", child.stdout.readline())
        chosen = {**bulletin_radio.DEFAULT, **BRIDGE, "callsign": "N1PNT-6"}
        for tx in (False, True):
            bulletin_radio.save(file, {**chosen, "tx": tx})
            end = time.time() + 10
            while time.time() < end and not ((self.folder / "visto").exists() and ("PTT" in (self.folder / "visto").read_text()) == tx):
                time.sleep(.1)
            self.assertEqual("PTT" in (self.folder / "visto").read_text(), tx)
        child.terminate()
        self.assertEqual(child.wait(5), 0)


if __name__ == "__main__":
    unittest.main()
