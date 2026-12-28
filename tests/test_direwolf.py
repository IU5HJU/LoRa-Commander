"""APRS da Internet attraverso Dire Wolf: password, configurazione, canale separato, dati solo sulla mappa Internet."""
import json
import stat
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from lora_commander import aprs, direwolf
from lora_commander.drivers.aprs import AprsDriver, kiss_decode, kiss_encode
from lora_commander.filters import Filter
from lora_commander.hub import Hub
from lora_commander.storage import Store

BOARDS = [{"id": "radio", "driver": "aprs", "options": {"callsign": "N0ME-9"}},
          {"id": "net", "driver": "aprs", "options": {"callsign": "N0ME-12", "source": "internet"}}]


def wrapped(text):
    """Come Dire Wolf consegna una riga di APRS-IS: dentro un pacchetto X>X."""
    return aprs.build_frame("X", "X", [], b"}" + text.encode())


class ConfigurationTest(unittest.TestCase):
    def test_passcode(self):
        self.assertEqual([aprs.passcode(c) for c in ("N0CALL", "n0call-12")], [13023, 13023])  # valore noto

    def test_only_the_callsign_is_needed(self):
        text = direwolf.configuration(direwolf.board({"boards": [BOARDS[1]]}))
        self.assertIn(f"IGLOGIN N0ME-12 {aprs.passcode('N0ME')}\n", text)
        self.assertIn(f"ICHANNEL {aprs.INTERNET_CHANNEL}\n", text)
        for word in ("IGTXVIA", "BEACON", "PTT"):  # niente trasmissioni
            self.assertNotIn(word, text)
        for options in ({}, {"callsign": "N0CALL-12"}, {"callsign": "ABC"}, {"callsign": "N0ME-16"}, {"callsign": "N0ME", "server": "a\nb"},
                        {"callsign": "N0ME", "filter": "r/1\nIGTXVIA 0"}):
            with self.assertRaises(ValueError, msg=options):
                direwolf.configuration(options)

    def test_radio_only_receives(self):
        vhf = {"id": "vhf", "driver": "aprs", "options": {"callsign": "N0ME-8", "audio": "CODEC"}}
        text = direwolf.radio_configuration(direwolf.radio_board({"boards": [*BOARDS, vhf]}))
        self.assertIn("ADEVICE plughw:CARD=CODEC,DEV=0 null\n", text)
        self.assertIn("KISSPORT 0\nKISSPORT 8011\n", text)
        for word in ("IG", "PTT", "BEACON", "DIGIPEAT", "pass"):  # né in aria né in Internet
            self.assertNotIn(word, text)
        driver = AprsDriver("vhf", vhf["options"])
        self.assertEqual((driver.port, driver.internet, driver.max_text_bytes), (8011, False, 0))
        for bad in ({"callsign": "N0ME-8", "audio": "a b"}, {"callsign": "N0ME-8", "audio": "X\nPTT"}, {"callsign": "N0CALL", "audio": "CODEC"}, {**vhf["options"], "tx": True}):
            with self.assertRaises(ValueError, msg=bad):
                direwolf.radio_configuration(bad)
        for boards in (BOARDS, [{**vhf, "enabled": False}]):
            with self.assertRaises(ValueError):
                direwolf.radio_board({"boards": boards})

    def test_launcher_hides_the_password(self):
        with tempfile.TemporaryDirectory() as folder:
            config, program = Path(folder) / "c.json", Path(folder) / "finto"
            config.write_text(json.dumps({"boards": BOARDS}))
            program.write_text('#!/bin/sh\necho "[ig] user N0ME-12 pass 12345 vers"\nstat -c %a "$(dirname "$2")"\ngrep -c IGLOGIN "$2"\n'
                               'echo "Ready to accept KISS"\necho "[ig>tx] IGate server"\necho posizione\necho "[ig] # logresp N0ME-12 verified"\n')
            program.chmod(program.stat().st_mode | stat.S_IXUSR)
            with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()):
                self.assertEqual(direwolf.main(str(config), str(program)), 0)
                self.assertEqual(direwolf.main(str(Path(folder) / "manca.json")), 2)
            self.assertEqual(out.getvalue(), "[ig] user N0ME-12 pass *** vers\n700\n1\nReady to accept KISS\n[ig] # logresp N0ME-12 verified\n")


class InternetTest(unittest.TestCase):
    def setUp(self):
        self.hub = Hub(BOARDS, Store())
        self.hub.feed.get = self.hub.vona.get = lambda: []  # nelle prove niente Internet

    def hear(self, board, frame):
        self.hub.boards[board].driver.handle(frame, self.hub.boards[board])

    def net(self, text):
        self.hear("net", wrapped(text))

    def test_channels_do_not_mix(self):
        frame = b"trama"
        internet = b"\xa0" + kiss_encode(frame).strip(b"\xc0")[1:]
        self.assertEqual((kiss_decode(internet), kiss_decode(internet, aprs.INTERNET_CHANNEL)), (None, frame))
        self.assertIsNone(kiss_decode(kiss_encode(frame).strip(b"\xc0"), aprs.INTERNET_CHANNEL))

    def test_internet_only_on_the_internet_map(self):
        self.hub.change_event("open", name="X", calls="N1OP N2OP")
        self.net("N1OP-9>APRS,TCPIP*,qAC,T2ROMA:!4346.00N/01056.00E-da internet")
        self.net("N7WX>APRS,qAR,I5IG-L:!4346.00N/01056.00E_220/010g005t077h50")
        self.net("N8DS-B>APDG01,TCPIP*,qAC,N8DS-BS:!4330.00N/01100.00E&")  # SSID con lettera, non valido in radio
        self.hear("radio", aprs.build_frame("N2OP-7", "APZTST", [], b"!4340.00N/01050.00E-via radio"))
        radio, all_ = self.hub.snapshot(), self.hub.snapshot(internet=True)
        self.assertEqual({n["node_id"] for n in radio["nodes"]}, {"N2OP-7", "N1OP-9"})  # dell'evento, quindi su ogni mappa
        self.assertEqual({n["node_id"]: (n["internet"], n["operator"]) for n in all_["nodes"]},
                         {"N2OP-7": (False, True), "N1OP-9": (True, True), "N7WX": (True, False), "N8DS-B": (True, False)})
        self.assertEqual(radio["weather"], [])
        [w] = all_["weather"]
        self.assertEqual((w["station"], w["internet"], w["network"], round(w["lat"], 2)), ("N7WX", True, "APRS-IS (Internet)", 43.77))
        for s in (radio, all_):  # il pannello distingue la radio da Internet
            self.assertIsNone(s["event"]["contacts"]["N1OP"])
            self.assertEqual(list(s["event"]["online"]), ["N1OP"])
        self.assertEqual({p["station"]: p["network"] for p in self.hub.store.event_positions(self.hub.event.id)},
                         {"N1OP-9": "APRS-IS (Internet)", "N2OP-7": "APRS / packet AX.25"})
        self.assertEqual({n.node_id for n in self.hub.store.stations_since(0)}, {"N1OP-9", "N2OP-7"})  # gli altri no
        self.assertNotIn("N1OP-9", self.hub.located)
        again = Hub(BOARDS, self.hub.store)  # dopo un riavvio l'operatore c'è ancora
        self.assertEqual({n["node_id"] for n in again.snapshot()["nodes"]}, {"N1OP-9", "N2OP-7"})
        self.assertNotIn("N1OP-9", again.located)
        self.assertEqual(self.hub.store.weather_since(0), [])

    def test_operator_heard_both_ways(self):
        self.hub.change_event("open", name="X", calls="N1OP")
        self.hear("radio", aprs.build_frame("N1OP-9", "APZTST", [], b"!4346.00N/01056.00E-radio"))
        self.net("N1OP-9>APRS,TCPIP*:!4346.00N/01056.00E-")

        def shown():
            return [(n["node_id"], n["internet"]) for n in self.hub.snapshot(internet=True)["nodes"] if not n.get("double")]
        self.assertEqual(shown(), [("N1OP-9", False)])  # insieme: vale la radio
        radio, net = self.hub.nodes["radio", "N1OP-9", False], self.hub.nodes["net", "N1OP-9", True]
        radio.last_seen = radio.located = time.time() - 3600
        self.assertEqual(shown(), [("N1OP-9", True)])  # la radio tace: vale Internet, e non è in silenzio
        self.assertFalse([n for n in self.hub.snapshot()["nodes"] if n.get("double")])  # sulle altre mappe resta il punto via radio
        self.assertEqual(self.hub.snapshot()["event"]["levels"], {"N1OP": "ok"})
        net.last_seen = net.located = time.time() - 2900
        self.assertEqual(self.hub.snapshot()["event"]["levels"], {"N1OP": "wait"})  # appena aggiunto
        self.hub.event.joined["N1OP"] -= 7200
        self.assertEqual(self.hub.snapshot()["event"]["levels"], {"N1OP": "warn"})
        net.last_seen = net.located = time.time() - 5 * 3600
        self.assertEqual(len(self.hub.snapshot()["nodes"]), 2)  # un operatore non si dimentica
        self.hub.change_event("close", self.hub.event.id)
        self.assertEqual([n["internet"] for n in self.hub.snapshot()["nodes"]], [False])

    def test_messages(self):
        for _ in range(2):  # chi non riceve la ricevuta ripete
            self.net("N5AA-7>APRS,TCPIP*,qAC,T2ROMA::N0ME-12  :ciao da Internet{42")
        [m] = self.hub.snapshot(Filter())["messages"]
        self.assertEqual((m["sender"], m["recipient"], m["text"], m["board_id"]), ("N5AA-7", "N0ME-12", "ciao da Internet", "net"))
        self.net("contenuto incomprensibile")
        self.assertEqual(len(self.hub.snapshot(internet=True)["nodes"]), 1)

    def test_quake_from_internet_does_not_ring(self):
        self.hub.positions["N0ME-9"] = (43.8, 10.88)
        text = "TERREMOTO M 4.5 a Firenze"
        self.net(f"N5AA-7>APRS,TCPIP*,qAC,T2ROMA::BLN1     :{text}")
        self.assertEqual((self.hub.snapshot()["quakes"], self.hub.snapshot()["quake_alarms"]), ([], []))
        [q] = self.hub.snapshot(internet=True)["quakes"]
        self.assertFalse(q["radio"])
        self.hear("radio", aprs.build_frame("N6BB", "APZTST", [], b":BLN1     :" + text.encode()))
        [q] = self.hub.snapshot()["quakes"]
        self.assertEqual([o["station"] for o in q["origins"]], ["N6BB"])  # sulle mappe radio niente provenienza Internet
        self.assertEqual(len(self.hub.snapshot()["quake_alarms"]), 1)
        [q] = self.hub.snapshot(internet=True)["quakes"]
        self.assertEqual(sorted(o["station"] for o in q["origins"]), ["N5AA-7", "N6BB"])

    def test_old_internet_stations_are_forgotten_and_sending_is_off(self):
        self.net("N1AA>APRS,TCPIP*:!4346.00N/01056.00E-")
        next(iter(self.hub.nodes.values())).last_seen = time.time() - 4 * 3600
        self.assertEqual(self.hub.snapshot(internet=True)["nodes"], [])
        with self.assertRaises(ValueError):
            AprsDriver("n", {"callsign": "N0ME-12", "source": "internet", "tx": True})


if __name__ == "__main__":
    unittest.main()
