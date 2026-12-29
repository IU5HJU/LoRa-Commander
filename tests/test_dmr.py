import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lora_commander import dmr
from lora_commander.drivers.dmr import DmrDriver
from lora_commander.hub import Hub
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
        base = {"on": True, "frequency": " 446,00625 ", "group": "  Gruppo   A ", "names": {"0012": " Squadra 1 "}}
        self.assertEqual(dmr.checked(base), {"on": True, "frequency": 446.00625, "group": "Gruppo A", "names": {"12": "Squadra 1"}})
        self.assertIsNone(dmr.checked({**base, "on": False, "frequency": ""})["frequency"])
        for wrong in ({"frequency": ""}, {"frequency": "5"}, {"frequency": "1e3"}, {"frequency": "446; ls"}, {"frequency": "9999"}, {"group": " "}, {"group": "x" * 41},
                      {"names": {"abc": "x"}}, {"names": {"1": ""}}, {"names": []}, {"on": 1}):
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
                data = {"on": True, "frequency": "446.00625", "group": "GRUPPO 1", "names": {}}
                hub.change_dmr(data)
                wait_for(lambda: hub.snapshot()["nodes"] and hub.dmr_state()["discarded"])
                node = hub.snapshot()["nodes"][0]
                self.assertEqual((node["node_id"], node["name"], node["lat"], node["comment"], node["internet"]), ("1234", "GRUPPO 1 · 1234", 43.76, "12 km/h, direzione 90°", False))
                self.assertEqual(len(hub.snapshot()["nodes"]), 1)  # quella impossibile non si mostra
                wait_for(lambda: hub.boards["dmr"].status == "online" and hub.dmr_state()["heard"])
                args = (Path(folder) / "args").read_text()
                self.assertIn("rtl:0:446.006250M:", args)
                self.assertIn("-o null -V 0", args)  # niente voce
                hub.change_dmr({**data, "group": "Squadre", "names": {"1234": "Alfa"}})
                self.assertEqual(hub.snapshot()["nodes"][0]["name"], "Squadre · Alfa")
                hub.change_dmr({**data, "on": False})
                self.assertEqual((hub.snapshot()["nodes"], hub.snapshot()["boards"]), ([], []))
                again = Hub([], store)  # dopo un riavvio
                self.assertEqual((again.dmr["on"], again.dmr["frequency"]), (False, 446.00625))

    def test_without_dongle(self):
        with mock.patch("lora_commander.drivers.dmr.plugged", return_value=False), self.assertRaisesRegex(OSError, "chiavetta"):
            DmrDriver("dmr", {**dmr.DEFAULT, "frequency": 446.0}).run(mock.Mock(), mock.Mock())


if __name__ == "__main__":
    unittest.main()
