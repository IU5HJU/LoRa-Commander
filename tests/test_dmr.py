import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lora_commander import dmr
from lora_commander.drivers.dmr import DmrDriver
from lora_commander.hub import Board, Hub
from lora_commander.model import Node
from lora_commander.multisend import recipients
from lora_commander.storage import Store

GOOD = "2026/12/29\t06:38:20\t00001234\t43.76000\t11.25000\t12.300\t 90\t"
FAKE = """#!/bin/sh
echo "$@" > {folder}/args
while [ $# -gt 0 ]; do [ "$1" = "-L" ] && out="$2"; shift; done
printf '06:38:14 Sync: +DMR  [slot1]  slot2  | Color Code=01 | IDLE\\n' >&2
printf '{good}\\n2026/12/29\\t06:38:21\\t00000077\\t43.7\\t150.1\\t1\\t9\\t\\n' >> "$out"
exec sleep 60
"""


def wait_for(condition, seconds=10):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        if condition():
            return
        time.sleep(0.05)
    raise AssertionError("tempo scaduto")


class DmrTest(unittest.TestCase):
    def test_lines(self):
        fix = dmr.parse(GOOD)
        self.assertEqual((fix.radio, fix.lat, fix.lon, fix.speed, fix.course), ("1234", 43.76, 11.25, 12.3, 90))
        for line in ("", "a\tb", GOOD.replace("00001234", "00000000"), GOOD.replace("43.76000", "x")):
            self.assertIsNone(dmr.parse(line), line)
        for line in (GOOD.replace("11.25000", "111.25000"), GOOD.replace("43.76000", "0.00000"), GOOD.replace("43.76000", "nan")):
            with self.assertRaises(ValueError):
                dmr.parse(line)

    def test_settings(self):
        base = {"on": True, "frequency": " 446,00625 ", "group": "  Gruppo   A "}
        self.assertEqual(dmr.checked(base), {"on": True, "frequency": 446.00625, "group": "Gruppo A"})
        self.assertIsNone(dmr.checked({**base, "on": False, "frequency": ""})["frequency"])
        for wrong in ({"frequency": ""}, {"frequency": "5"}, {"frequency": "1e3"}, {"frequency": "446; ls"}, {"frequency": "9999"}, {"group": " "}, {"group": "x" * 41}, {"on": 1}):
            with self.assertRaises(ValueError, msg=wrong):
                dmr.checked({**base, **wrong})
        self.assertEqual(dmr.label(dmr.DEFAULT, "12"), "GRUPPO 1 · 12")

    def test_receives_renames_and_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "dsd-fme"
            fake.write_text(FAKE.format(folder=folder, good=GOOD.replace("\t", "\\t")))
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            with mock.patch("lora_commander.dmr.program", return_value=str(fake)), mock.patch("lora_commander.drivers.dmr.plugged", return_value=True), \
                    mock.patch("lora_commander.drivers.dmr.START_SECONDS", 0.1):
                store = Store()
                hub = Hub([], store)
                hub.start()
                self.addCleanup(hub.stop)
                self.assertEqual(hub.snapshot()["boards"], [])  # spenta finché non la si accende
                data = {"on": True, "frequency": "446.00625", "group": "GRUPPO 1"}
                hub.change_dmr(data)
                wait_for(lambda: hub.snapshot()["nodes"] and hub.dmr_state()["discarded"])
                node = hub.snapshot()["nodes"][0]
                self.assertEqual((node["node_id"], node["name"], node["lat"], node["comment"], node["internet"]), ("1234", "GRUPPO 1 · 1234", 43.76, "12 km/h, direzione 90°", False))
                self.assertEqual(len(hub.snapshot()["nodes"]), 1)  # quella impossibile non si mostra
                wait_for(lambda: hub.boards["dmr"].status == "online" and hub.dmr_state()["heard"])
                args = (Path(folder) / "args").read_text()
                self.assertEqual(hub.boards["dmr"].driver.info, "446.00625 MHz")
                self.assertIn("rtl:0:446.006250M:", args)
                self.assertIn("-o null -V 0", args)  # niente voce
                (Path(folder) / "args").unlink()
                hub.change_dmr({**data, "group": "Squadre"})
                hub.change_dmr_radio("1234", "Alfa", "")
                self.assertEqual(hub.snapshot()["nodes"][0]["name"], "Squadre · 1234 Alfa")
                self.assertFalse((Path(folder) / "args").exists())  # la ricezione non è ripartita
                hub.change_dmr({**data, "on": False})
                self.assertEqual((hub.snapshot()["nodes"], hub.snapshot()["boards"]), ([], []))
                again = Hub([], store)  # dopo un riavvio
                self.assertEqual((again.dmr["on"], again.dmr["frequency"]), (False, 446.00625))

    def test_pairing(self):
        self.assertEqual(dmr.paired({}, "0012", " Alfa  1 ", "n0call-9", ["N0CALL"]), {"12": {"name": "Alfa 1", "call": "N0CALL"}})
        self.assertEqual(dmr.paired({"12": {"name": "x", "call": ""}}, "12", "", "", []), {})
        old = {"12": {"name": "", "call": "N0OLD"}}  # abbinata in un altro evento: si può ancora darle un nome
        self.assertEqual(dmr.paired(old, "12", "Beta", "N0OLD", [])["12"], {"name": "Beta", "call": "N0OLD"})
        for radio, name, call in (("12", "nove cara", ""), ("0", "x", ""), ("a", "x", ""), ("123456789", "x", ""), ("12", "", "N1CALL"), ("12", None, "")):
            with self.assertRaises(ValueError, msg=(radio, name, call)):
                dmr.paired({}, radio, name, call, ["N0CALL"])
        settings = {"group": "GRUPPO 1", "radios": {"1": {"name": "Alfa", "call": "N0CALL"}, "2": {"name": "", "call": "N0CALL"}, "3": {"name": "Beta", "call": ""}}}
        self.assertEqual([dmr.label(settings, r) for r in "1234"], ["1 Alfa · N0CALL", "2 · N0CALL", "GRUPPO 1 · 3 Beta", "GRUPPO 1 · 4"])

    def test_counts_for_the_operator(self):
        hub = Hub([], Store())
        board = hub.boards["dmr"] = Board(hub, "dmr", "Radio DMR", DmrDriver("dmr", {**dmr.DEFAULT, "frequency": 446.0}))
        hub.change_event("open", name="Prova", calls="N0CALL-9 N1CALL")  # di N0CALL si segue solo un apparato
        hear = lambda lat: board.node(Node("dmr", "1234", last_seen=time.time(), lat=lat, lon=11.0))
        hear(43.0)
        s = hub.snapshot()
        self.assertEqual((s["event"]["contacts"], s["nodes"][0]["operator"], s["nodes"][0]["name"]), ({"N0CALL": None, "N1CALL": None}, False, "GRUPPO 1 · 1234"))
        hub.change_dmr_radio("1234", "", "N0CALL")
        s = hub.snapshot()
        node = s["nodes"][0]
        self.assertTrue(s["event"]["contacts"]["N0CALL"])
        self.assertIsNone(s["event"]["contacts"]["N1CALL"])
        self.assertEqual((s["event"]["levels"]["N0CALL"], node["operator"], node["level"], node["station"], node["name"]), ("ok", True, "ok", "N0CALL-DMR1234", "1234 · N0CALL"))
        self.assertEqual(s["event"]["heard"], {})  # non è un apparato a cui scrivere
        hear(43.1)
        number = hub.event.id
        self.assertEqual([(p["station"], p["lat"], p["network"]) for p in hub.store.event_positions(number)], [("N0CALL-DMR1234", 43.0, "DMR"), ("N0CALL-DMR1234", 43.1, "DMR")])
        hub.change_dmr_radio("1234", "Alfa", "")
        s = hub.snapshot()
        self.assertEqual((s["nodes"][0]["operator"], s["nodes"][0]["name"], s["event"]["contacts"]["N0CALL"]), (False, "GRUPPO 1 · 1234 Alfa", None))
        self.assertEqual([x["action"] for x in hub.store.event_steps(number)], ["open", "radio", "radio_off"])
        self.assertTrue(hub.report(number)[1])

    def test_in_the_event_with_its_own_id(self):
        hub = Hub([], Store())
        board = hub.boards["dmr"] = Board(hub, "dmr", "Radio DMR", DmrDriver("dmr", {**dmr.DEFAULT, "frequency": 446.0}))
        with self.assertRaisesRegex(ValueError, "evento"):
            hub.change_dmr_radio("1234", "", "DMR")
        hub.change_event("open", name="Prova", calls="N0CALL DMR0077")
        number = hub.event.id
        self.assertEqual(hub.event.members, ["N0CALL", "DMR77"])
        hear = lambda radio, lat: board.node(Node("dmr", radio, last_seen=time.time(), lat=lat, lon=11.0))
        hear("1234", 43.0)
        self.assertFalse(hub.snapshot()["nodes"][0]["operator"])  # di base non è di nessuno e non è nell'evento
        hub.change_dmr_radio("1234", "Alfa", "DMR")
        s = hub.snapshot()
        self.assertEqual((s["event"]["members"], s["event"]["levels"]["DMR1234"], s["event"]["levels"]["DMR77"]), (["N0CALL", "DMR77", "DMR1234"], "ok", "wait"))
        self.assertEqual((s["nodes"][0]["operator"], s["nodes"][0]["name"], s["event"]["contacts"]["N0CALL"]), (True, "GRUPPO 1 · 1234 Alfa", None))
        self.assertEqual(hub.recipients(hub.event, []), {})
        self.assertEqual([r["call"] for r in recipients(hub.event, {}, "")], ["N0CALL"])  # a una radio DMR non si scrive
        hub.change_dmr_radio("1234", "Beta", "DMR")  # solo il nome
        self.assertEqual(len(hub.event.members), 3)
        hub.change_dmr_radio("1234", "Beta", "N0CALL")  # da sola a operatore: non deve restare in allarme come DMR1234
        s = hub.snapshot()
        self.assertEqual((s["event"]["members"], s["nodes"][0]["station"], s["event"]["levels"]["N0CALL"]), (["N0CALL", "DMR77"], "N0CALL-DMR1234", "ok"))
        with self.assertRaisesRegex(ValueError, "abbinata a N0CALL"):
            hub.change_event("add", number, calls="DMR1234")
        hub.change_dmr_radio("1234", "Beta", "DMR")  # e ritorno
        s = hub.snapshot()
        self.assertEqual((s["nodes"][0]["station"], s["event"]["contacts"]["N0CALL"], s["dmr"]["radios"]["1234"]["call"]), ("DMR1234", None, ""))
        self.assertEqual({p["station"] for p in hub.store.event_positions(number)}, {"DMR1234", "N0CALL-DMR1234"})
        hub.change_dmr_radio("1234", "", "")
        self.assertEqual(hub.event.members, ["N0CALL", "DMR77"])
        self.assertTrue(hub.report(number)[1])
        with self.assertRaisesRegex(ValueError, "non riceve"):
            hub.multi.start("dmr", number, "ciao", ["DMR77"])
        hub.change_event("add", number, calls="DMR16777215")  # l'ID più lungo

    def test_without_dongle(self):
        with mock.patch("lora_commander.drivers.dmr.plugged", return_value=False), self.assertRaisesRegex(OSError, "chiavetta"):
            DmrDriver("dmr", {**dmr.DEFAULT, "frequency": 446.0}).run(mock.Mock(), mock.Mock())


if __name__ == "__main__":
    unittest.main()
