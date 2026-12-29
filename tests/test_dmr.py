import os
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lora_commander import dmr
from lora_commander.drivers.dmr import DmrDriver
from lora_commander.hub import Board, Hub
from lora_commander.model import Node
from lora_commander.multisend import recipients
from lora_commander.radioid import RadioId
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


def hub_board(hub, use):
    hub.dmr = {**hub.dmr, use: {**hub.dmr[use], "frequency": 446.0}}
    return Board(hub, dmr.BOARDS[use], "Radio DMR", DmrDriver(dmr.BOARDS[use], hub.dmr[use]))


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
        data = {"on": True, "use": "civil", "civil": {"frequency": " 446,00625 ", "group": "  Gruppo   A "}, "ham": {"frequency": "", "group": "OM"}}
        new = dmr.checked({**dmr.DEFAULT, "civil": {**dmr.DEFAULT["civil"], "radios": {"1": "Alfa"}}}, data)
        self.assertEqual((new["civil"], new["ham"]["group"]), ({"frequency": 446.00625, "group": "Gruppo A", "radios": {"1": "Alfa"}}, "OM"))
        for wrong in ({"use": "ham"}, {"use": "x"}, {"on": 1}, *({"civil": {"frequency": f, "group": g}} for f, g in (("", "A"), ("5", "A"), ("1e3", "A"), ("446; ls", "A"), ("9999", "A"), ("446", " "), ("446", "x" * 41)))):
            with self.assertRaises(ValueError, msg=wrong):
                dmr.checked(dmr.DEFAULT, {**data, **wrong})
        old = dmr.load({"on": True, "frequency": 446.0, "group": "Mio", "radios": {"1": {"name": "Alfa", "call": ""}, "2": {"name": "", "call": "N0CALL"}}})  # com'era con una rete sola
        self.assertEqual((old["on"], old["use"], old["civil"], old["ham"]), (True, "civil", {"frequency": 446.0, "group": "Mio", "radios": {"1": "Alfa", "2": "N0CALL"}}, dmr.DEFAULT["ham"]))

    def test_names(self):
        self.assertEqual(dmr.named({"1": "x"}, "12", "  Alfa  1 "), {"1": "x", "12": "Alfa 1"})
        self.assertEqual(dmr.named({"12": "x"}, "12", " "), {})
        self.assertEqual(dmr.named({}, "12", "iu0abc"), {"12": "IU0ABC"})
        for call in ("IU0ABC", "I0ABC", "9A1AB", "E71AB", "K1ABC"):
            self.assertEqual(dmr.call_of(call), call)
        for name in ("Alfa", "SQ1", "SQ1A", "A12", "MEZZO12", "12", "", "PC ROMA1"):
            self.assertEqual(dmr.call_of(name.upper()), "", name)
        with self.assertRaises(ValueError):
            dmr.named({}, "12", "nove cara")
        for radio in ("0", "a", "123456789", 12):
            with self.assertRaises(ValueError):
                dmr.number(radio)
        self.assertEqual([dmr.label({"group": "G", "radios": {"1": "Alfa"}}, r, c) for r, c in (("1", "IU0ABC"), ("2", "IU0ABC"), ("3", ""))], ["G · 1 Alfa", "G · 2 IU0ABC", "G · 3"])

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
                data = {"on": True, "use": "civil", "civil": {"frequency": "446.00625", "group": "GRUPPO 1"}, "ham": {"frequency": "433.45", "group": "OM"}}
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
                hub.change_dmr({**data, "civil": {"frequency": "446.00625", "group": "Squadre"}, "ham": {"frequency": "433.5", "group": "OM"}})
                hub.change_dmr_name("civil", "1234", "Alfa")
                self.assertEqual(hub.snapshot()["nodes"][0]["name"], "Squadre · 1234 Alfa")
                self.assertFalse((Path(folder) / "args").exists())  # la ricezione non è ripartita
                hub.change_dmr({**data, "use": "ham"})  # altra rete: stesso ID, ma un'altra radio
                wait_for(lambda: hub.snapshot()["nodes"])
                s = hub.snapshot()
                self.assertEqual([(n["board_id"], n["name"]) for n in s["nodes"]], [("dmr-ham", "OM · 1234")])
                self.assertEqual([b["id"] for b in s["boards"]], ["dmr-ham"])
                self.assertIn("rtl:0:433.450000M:", (Path(folder) / "args").read_text())
                hub.change_dmr({**data, "on": False})
                self.assertEqual((hub.snapshot()["nodes"], hub.snapshot()["boards"]), ([], []))
                again = Hub([], store)  # dopo un riavvio
                self.assertEqual((again.dmr["on"], again.dmr["civil"]["frequency"], again.dmr["civil"]["radios"]), (False, 446.00625, {"1234": "Alfa"}))

    def hub(self, use="civil", calls="IU0ABC-9 N1CALL", **more):
        hub = Hub([], Store(), **more)
        hub.dmr = {**hub.dmr, "on": True, "use": use}
        board = hub.boards[dmr.BOARDS[use]] = hub_board(hub, use)
        hub.change_event("open", name="Prova", calls=calls)
        return hub, lambda radio, lat, ago=0: board.node(Node(board.id, radio, last_seen=time.time() - ago, lat=lat, lon=11.0))

    def test_in_the_event_with_its_own_id(self):
        hub, hear = self.hub(calls="N1CALL DMR0077")
        number = hub.event.id
        hear("1234", 43.0)
        self.assertEqual(hub.event.members, ["N1CALL", "DMR77"])
        self.assertFalse(hub.snapshot()["nodes"][0]["operator"])  # di base non è di nessuno e non è nell'evento
        hub.dmr_in_event("civil", "1234", True)
        hub.change_dmr_name("civil", "1234", "Alfa")
        s = hub.snapshot()
        self.assertEqual((s["event"]["members"], s["event"]["levels"]["DMR1234"], s["event"]["levels"]["DMR77"]), (["N1CALL", "DMR77", "DMR1234"], "ok", "wait"))
        self.assertEqual((s["nodes"][0]["operator"], s["nodes"][0]["name"], s["dmr"]["names"]), (True, "GRUPPO 1 · 1234 Alfa", {"1234": "Alfa"}))
        self.assertEqual([r["call"] for r in recipients(hub.event, {}, "")], ["N1CALL"])  # a una radio DMR non si scrive
        with self.assertRaisesRegex(ValueError, "non riceve"):
            hub.multi.start("dmr", number, "ciao", ["DMR77"])
        hub.dmr_in_event("civil", "1234", False)
        self.assertEqual(hub.event.members, ["N1CALL", "DMR77"])
        hub.change_event("add", number, calls="DMR16777215")  # l'ID più lungo
        self.assertTrue(hub.report(number)[1])

    def test_a_callsign_as_name_pairs_the_radio(self):
        hub, hear = self.hub()  # di IU0ABC si segue solo un apparato
        number = hub.event.id
        hear("1234", 43.0)
        hub.change_dmr_name("civil", "1234", "iu0abc")
        s = hub.snapshot()
        node = s["nodes"][0]
        self.assertEqual((node["station"], node["name"], node["operator"], s["event"]["levels"]["IU0ABC"], s["event"]["contacts"]["N1CALL"]), ("IU0ABC-DMR1234", "GRUPPO 1 · 1234 IU0ABC", True, "ok", None))
        self.assertEqual(s["event"]["heard"], {})  # non è un apparato a cui scrivere
        self.assertEqual(s["event"]["members"], ["IU0ABC", "N1CALL"])
        for wrong in (lambda: hub.dmr_in_event("civil", "1234", False), lambda: hub.change_event("add", number, calls="DMR1234")):
            with self.assertRaisesRegex(ValueError, "IU0ABC"):
                wrong()
        hub.change_dmr_name("civil", "1234", "Alfa")
        self.assertIsNone(hub.snapshot()["event"]["contacts"]["IU0ABC"])
        hub.dmr_in_event("civil", "1234", True)
        hub.change_dmr_name("civil", "1234", "IZ0XYZ")  # era nell'evento con l'ID: ci resta, come operatore
        self.assertEqual(hub.event.members, ["IU0ABC", "N1CALL", "IZ0XYZ"])
        self.assertEqual(hub.snapshot()["event"]["levels"]["IZ0XYZ"], "ok")
        self.assertEqual({p["station"] for p in hub.store.event_positions(number)}, {"IU0ABC-DMR1234", "DMR1234", "IZ0XYZ-DMR1234"})
        self.assertEqual([x["action"] for x in hub.store.event_steps(number)], ["open", "radio", "radio_off", "add", "radio", "remove", "add"])
        self.assertTrue(hub.report(number)[1])

    def test_all_received(self):
        hub, hear = self.hub()
        with self.assertRaisesRegex(ValueError, "nessuna radio"):
            hub.dmr_all_in_event()
        for radio, ago in (("3", 0), ("2", 0), ("9", 90000), ("4", 0)):
            hear(radio, 43.0, ago)
        hub.change_dmr_name("civil", "4", "IZ0XYZ")
        self.assertEqual(hub.dmr_all_in_event(), 3)
        self.assertEqual(hub.event.members, ["IU0ABC", "N1CALL", "DMR2", "DMR3", "IZ0XYZ"])  # non quella di ieri

    def test_radioid(self):
        with tempfile.TemporaryDirectory() as folder:
            path, text = Path(folder) / "radioid.db", ["2220001;IU0ABC;Nome\n2220002;IZ0XYZ;\n222001;IR0AA;\nrovinata\n"]
            listed = RadioId(path, read=lambda: text[0], fewest=2)
            self.assertEqual(listed.call("2220001"), "")
            listed.update()
            self.assertEqual([listed.call(r) for r in ("2220001", "2220002", "222001", "x")], ["IU0ABC", "IZ0XYZ", "", ""])
            text[0] = "pagina di errore"
            with self.assertRaises(ValueError):
                listed.update()
            again = RadioId(path)  # dopo un riavvio, senza Internet
            self.assertEqual((again.call("2220001"), again.count), ("IU0ABC", 2))
            self.assertNotIn(b"Nome", path.read_bytes())  # i nomi delle persone non si tengono
            hub, hear = self.hub("ham", radioid_file=path)
            hear("2220001", 43.0)
            hear("2229999", 43.0)
            s = hub.snapshot()
            self.assertEqual({n["station"]: (n["operator"], n["name"]) for n in s["nodes"]}, {"IU0ABC-DMR2220001": (True, "RADIOAMATORI · 2220001 IU0ABC"), "DMR2229999": (False, "RADIOAMATORI · 2229999")})
            hub, hear = self.hub("civil", radioid_file=path)  # rete civile: l'elenco suggerisce soltanto
            hear("2220001", 43.0)
            s = hub.snapshot()
            self.assertEqual((s["nodes"][0]["station"], s["nodes"][0]["operator"], s["dmr"]["radios"]["2220001"]), ("DMR2220001", False, {"name": "", "call": "", "radioid": "IU0ABC"}))

    def test_radioid_downloads_by_itself(self):
        with tempfile.TemporaryDirectory() as folder:
            stop, done = threading.Event(), threading.Event()
            listed = RadioId(Path(folder) / "radioid.db", read=lambda: "2220001;IU0ABC;\n", fewest=1)
            listed.start(stop, done.set)
            self.assertTrue(done.wait(5))
            stop.set()
            listed.thread.join(5)
            self.assertEqual(listed.call("2220001"), "IU0ABC")

    def test_without_dongle(self):
        with mock.patch("lora_commander.drivers.dmr.plugged", return_value=False), self.assertRaisesRegex(OSError, "chiavetta"):
            DmrDriver("dmr", {"frequency": 446.0, "group": "G", "radios": {}}).run(mock.Mock(), mock.Mock())


if __name__ == "__main__":
    unittest.main()
