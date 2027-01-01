import os
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from lora_commander import dmr
from lora_commander.drivers.dmr import DmrDriver, Tuner
from lora_commander.hub import Board, Hub
from lora_commander.model import Node
from lora_commander.multisend import recipients
from lora_commander.radioid import RadioId
from lora_commander.storage import Store

GOOD = "2026/12/29\t06:38:20\t00001234\t43.76000\t11.25000\t12.300\t 90\t"
FAKE = """#!/bin/sh
echo "$@" > {folder}/args
while [ $# -gt 0 ]; do [ "$1" = "-L" ] && out="$2"; shift; done
for i in 1 2 3; do printf '06:38:14 Sync: +DMR  [slot1]  slot2  | Color Code=01 | IDLE\\n' >&2; done
printf '{good}\\n{good}\\n2026/12/29\\t06:38:21\\t00000077\\t43.7\\t150.1\\t1\\t9\\t\\n' >> "$out"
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

    def test_hytera_lines(self):
        """Ciò che scrive tools/dsd-fme-hytera.patch."""
        self.assertEqual(dmr.parse("2026/12/30\t12:00:00\t00009001\t43.71100\t10.90000\t22\t90\t"), dmr.Fix("9001", 43.711, 10.9, 22.0, 90))
        driver = DmrDriver("dmr", {"frequency": 446.0})
        driver._listen([b" Hytera LRRP SRC: 9990; Request from TGT: 9008;\n", b" Hytera LP; Radio: 9007; No valid position (result 0);\n"] + [b" Hytera LP; Opcode: B003 not decoded;08B003\n"] * 2
                       + [b" Hytera LP; Radio: 9001; Lat: 43.71100; Lon: 10.90000; Spd: 22 km/h; Dir: 90;\n"])
        self.assertEqual((driver.asked > 0, driver.blank, driver.unread), (True, 1, {"B003": 2}))

    def test_noise_is_not_a_signal(self):
        """Senza trasmissioni dsd-fme crede ogni tanto di sentire un pacchetto: righe vere, prese da una frequenza vuota."""
        noise = [b"19:26:19 Sync: +DMR   slot1  [slot2] | CACH/Burst FEC ERR\n", b"19:27:14 Sync: +DMR  [slot1]  slot2  | Color Code=14 | PI   (FEC ERR)\n",
                 b"19:28:49 Sync: +DMR  [slot1]  slot2  | Color Code=13 | R_1U \n", b"19:33:24 Sync: +DMR   slot1  [SLOT2] | Color Code=XX | VC1*\n",
                 b"19:37:02 Sync: +DMR MS/DM MODE/MONO | Color Code=14 | CACH/Burst FEC ERR\n", b"19:38:10 Sync: no sync\n"]
        idle, voice = b"20:00:00 Sync: +DMR   slot1  [slot2] | Color Code=01 | IDLE \n", b" SLCO CRC ERR20:00:00 Sync: -DMR MS/DM MODE/MONO | Color Code=01 | VC2 \n"
        def heard(lines, step=0.03):
            driver, clock = DmrDriver("dmr", {"frequency": 446.0}), iter(i * step for i in range(1000))
            with mock.patch("lora_commander.drivers.dmr.time.monotonic", lambda: next(clock)):
                driver._listen(lines)
            return driver.heard > 0
        self.assertFalse(heard(noise))
        self.assertFalse(heard(noise * 5, step=10))  # arrivavano a più di 10 secondi l'uno dall'altro
        self.assertFalse(heard([idle] * 2))
        self.assertFalse(heard([idle] * 20, step=1.5))  # uno ogni tanto
        self.assertTrue(heard([idle] * 3))
        self.assertTrue(heard([noise[1], voice, noise[0], voice, noise[3], voice]))  # una rete vera ha qualche errore

    def test_settings(self):
        row = {"id": 1, "kind": "civil", "frequency": " 446,00625 ", "group": "  Gruppo   A ", "on": True}
        start = {**dmr.DEFAULT, "networks": [{**dmr.FIRST, "radios": {"1": "Alfa"}, "priority": True}]}
        new = dmr.checked(start, {"on": True, "networks": [row, {**row, "id": None, "frequency": "150.0125", "group": "B", "weak": True}]})
        self.assertEqual(new["networks"], [{"id": 1, "kind": "civil", "frequency": 446.00625, "group": "Gruppo A", "on": True, "weak": False, "priority": True, "radios": {"1": "Alfa"}},
                                           {"id": 2, "kind": "civil", "frequency": 150.0125, "group": "B", "on": True, "weak": True, "priority": False, "radios": {}}])
        again = dmr.checked(new, {"on": True, "networks": [row, {**row, "id": None, "frequency": "150", "group": "C"}]})
        self.assertEqual([n["id"] for n in again["networks"]], [1, 3])  # il numero di una rete tolta non si riusa
        for wrong in ([], [row] * 11, [{**row, "frequency": "", }], [{**row, "kind": "x"}], [{**row, "on": 1}], [{**row, "id": 7}], [row, {**row, "id": None, "group": "B"}], [row, {**row, "id": None, "frequency": "150"}],
                      *([{**row, "frequency": f}] for f in ("5", "1e3", "446; ls", "9999")), *([{**row, "group": g}] for g in (" ", "x" * 41))):
            with self.assertRaises(ValueError, msg=wrong):
                dmr.checked(start, {"on": True, "networks": wrong})
        self.assertEqual(dmr.load(None)["networks"][0]["kind"], "ham")  # si parte da radioamatoriale, ma le reti già salvate non cambiano
        for kind in dmr.KINDS:
            self.assertEqual(dmr.load({"on": True, "next": 2, "networks": [{**dmr.FIRST, "kind": kind}]})["networks"][0]["kind"], kind)
        old = {"on": True, "use": "civil", "civil": {"frequency": 446.0, "group": "Mio", "radios": {"1": "Alfa"}}, "ham": {"frequency": None, "group": "OM", "radios": {}}}  # com'era con due reti fisse
        self.assertEqual(dmr.load(old), {"on": True, "next": 2, "networks": [{**dmr.FIRST, "kind": "civil", "frequency": 446.0, "group": "Mio", "radios": {"1": "Alfa"}}]})
        self.assertEqual([(n["id"], n["kind"], n["on"]) for n in dmr.load({**old, "ham": {**old["ham"], "frequency": 433.0}})["networks"]], [(1, "civil", True), (2, "ham", False)])
        first = {"on": True, "frequency": 446.0, "group": "GRUPPO 1"}  # la prima versione
        for more, radios in (({"names": {}}, {}), ({"names": {"1": "Alfa"}}, {"1": "Alfa"}), ({"radios": {"1": {"name": "", "call": "IU0ABC"}}}, {"1": "IU0ABC"})):
            self.assertEqual(dmr.load({**first, **more}), {"on": True, "next": 2, "networks": [{**dmr.FIRST, "kind": "civil", "frequency": 446.0, "radios": radios}]})
        self.assertEqual(dmr.load(None), dmr.DEFAULT)

    def test_rounds(self):
        # sequenza vera: la centrale fa un giro ogni 44 secondi, ma non tutte le risposte arrivano
        real = [(4.0, "11"), (11.6, "12"), (12.1, "13"), (25.8, "14"), (42.9, "15"), (48.0, "11"), (69.7, "14"), (92.4, "11"), (100.0, "13"), (114.2, "14")]
        rounds, seen = dmr.Rounds(), []
        for ts, radio in real:
            rounds.heard(radio, ts)
            seen.append(rounds.count)
        self.assertEqual(seen, [0, 0, 0, 0, 0, 1, 1, 2, 2, 2])
        rounds = dmr.Rounds()
        for ts in (0, 3, 6):  # tre tentativi con la stessa radio non sono tre giri
            rounds.heard("1", ts)
        self.assertEqual((rounds.count, rounds.any), (0, True))

    def tuner(self, networks, dongles, priority=None):
        tuner = Tuner([mock.Mock(id=b) for b in networks], priority)
        tuner.dongles = dongles
        return tuner

    def test_one_dongle_hops(self):
        def order(tuner, hops):
            out = [None]
            for _ in range(hops):
                out.append(tuner.take(out[-1]))
                time.sleep(0.002)
            return "".join(out[1:])
        self.assertEqual(order(self.tuner("ABC", 1), 7), "ABCABCA")
        self.assertEqual(order(self.tuner("ABCD", 1, "B"), 9), "BABCBDBAB")  # a ogni salto si ripassa dalla prioritaria
        self.assertEqual(order(self.tuner("AB", 1, "A"), 4), "ABAB")
        self.assertEqual(order(self.tuner("A", 1), 3), "AAA")
        alone = self.tuner("A", 1)
        alone.take(None)
        self.assertFalse(alone.waiting("A"))

    def test_more_dongles(self):
        tuner = self.tuner("AB", 2)
        self.assertEqual([tuner.take(None), tuner.take(None)], ["A", "B"])
        self.assertFalse(tuner.waiting("A") or tuner.waiting("B"))  # una a testa: nessuna salta
        tuner = self.tuner("ABC", 2, "C")
        self.assertEqual([tuner.take(None), tuner.take(None)], ["C", "A"])
        self.assertEqual((tuner.waiting("C"), tuner.waiting("A")), (False, True))  # la prioritaria tiene la sua chiavetta
        self.assertEqual([tuner.take("A"), tuner.take("B")], ["B", "A"])

    def test_when_to_leave(self):
        driver = DmrDriver("dmr", {"frequency": 446.0})
        self.assertFalse(driver._enough(60, 1))
        self.assertTrue(driver._enough(70, 61))  # nessun segnale
        self.assertTrue(driver._enough(121, 1))  # segnale senza posizioni
        driver._answers.heard("1", 0)
        self.assertFalse(driver._enough(121, 1))
        self.assertTrue(driver._enough(301, 1))
        driver.rounds = 2
        self.assertTrue(driver._enough(90, 1))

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

    @mock.patch("lora_commander.dmr.APART", 0.0)  # la radio finta manda subito la conferma
    def test_receives_renames_and_stops(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "dsd-fme"
            fake.write_text(FAKE.format(folder=folder, good=GOOD.replace("\t", "\\t")))
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
            with mock.patch("lora_commander.dmr.program", return_value=str(fake)), mock.patch("lora_commander.drivers.dmr.plugged", return_value=1), \
                    mock.patch("lora_commander.drivers.dmr.START_SECONDS", 0.1):
                store = Store()
                hub = Hub([], store)
                hub.start()
                self.addCleanup(hub.stop)
                self.assertEqual(hub.snapshot()["boards"], [])  # spenta finché non la si accende
                one = {"id": 1, "kind": "civil", "frequency": "446.00625", "group": "GRUPPO 1", "on": True}
                hub.change_dmr({"on": True, "networks": [one]})
                wait_for(lambda: hub.snapshot()["nodes"] and hub.dmr_state()["networks"][0]["discarded"])
                node = hub.snapshot()["nodes"][0]
                self.assertEqual((node["node_id"], node["name"], node["lat"], node["comment"], node["internet"]), ("1234", "GRUPPO 1 · 1234", 43.76, "12 km/h, direzione 90°", False))
                self.assertEqual(len(hub.snapshot()["nodes"]), 1)  # quella impossibile non si mostra
                wait_for(lambda: hub.boards["dmr"].status == "online" and hub.dmr_state()["networks"][0]["heard"])
                self.assertEqual(hub.boards["dmr"].driver.info, "446.00625 MHz · in ascolto")
                args = (Path(folder) / "args").read_text()
                self.assertIn("rtl:0:446.006250M:", args)
                self.assertIn("-o null -V 0", args)  # niente voce
                (Path(folder) / "args").unlink()
                hub.change_dmr({"on": True, "networks": [{**one, "group": "Squadre"}]})
                hub.change_dmr_name(1, "1234", "Alfa")
                self.assertEqual(hub.snapshot()["nodes"][0]["name"], "Squadre · 1234 Alfa")
                self.assertFalse((Path(folder) / "args").exists())  # la ricezione non è ripartita
                hub.dmr_priority(1)
                two = {"id": None, "kind": "civil", "frequency": "150.0125", "group": "GRUPPO B", "on": True}
                with mock.patch("lora_commander.drivers.dmr.QUIET", 0.0):  # si salta subito
                    hub.change_dmr({"on": True, "networks": [one, two]})
                    wait_for(lambda: {n["board_id"] for n in hub.snapshot()["nodes"]} == {"dmr", "dmr-2"})
                    wait_for(lambda: all(n["visits"] > 1 for n in hub.dmr_state()["networks"]), 20)
                s = hub.snapshot()
                self.assertEqual(sorted(n["name"] for n in s["nodes"]), ["GRUPPO 1 · 1234 Alfa", "GRUPPO B · 1234"])  # stesso ID, due radio
                self.assertEqual([b["name"] for b in s["boards"]], ["DMR GRUPPO 1", "DMR GRUPPO B"])
                self.assertLessEqual(sum(bool(n["listening"]) for n in s["dmr"]["networks"]), 1)
                hub.change_dmr({"on": False, "networks": [one]})
                self.assertEqual((hub.snapshot()["nodes"], hub.snapshot()["boards"]), ([], []))
                again = Hub([], store)  # dopo un riavvio
                self.assertEqual((again.dmr["on"], again.dmr["networks"]), (False, [{**dmr.FIRST, "kind": "civil", "frequency": 446.00625, "radios": {"1234": "Alfa"}, "priority": True}]))

    def hub(self, kind="civil", calls="IU0ABC-9 N1CALL", **more):
        hub = Hub([], Store(), **more)
        hub.dmr = {"on": True, "next": 3, "networks": [{**dmr.FIRST, "kind": kind, "frequency": 446.0}, {**dmr.FIRST, "kind": "civil", "id": 2, "frequency": 150.0125, "group": "GRUPPO B"}]}
        hub.boards = hub._dmr_boards({})
        hub.change_event("open", name="Prova", calls=calls)
        return hub, lambda radio, lat, ago=0, board="dmr": hub.boards[board].node(Node(board, radio, last_seen=time.time() - ago, lat=lat, lon=11.0))

    def test_doubtful_positions(self):
        group, now = [(43.70, 10.90), (43.72, 10.95), (43.60, 11.00)], 100000.0
        def why(place, last=None, known=True, others=group):
            return dmr.doubt(place, now, last, others, known)
        here, sea = (43.75, 10.88), (39.0, 15.6)
        self.assertEqual(why(here), "")
        self.assertEqual(why(here, known=False), "radio nuova")
        self.assertEqual(why(sea), "lontana dal gruppo")
        self.assertEqual(why(sea, others=group[:2]), "")  # troppo poche per dire dov'è il gruppo
        self.assertEqual(why((43.71, 8.02), (*here, now - 88)), "salto impossibile")
        self.assertEqual(why(sea, (*here, now - 36000)), "lontana dal gruppo")  # in dieci ore ci si arriva, ma va confermata
        self.assertEqual(why((43.77, 10.90), (*here, now - 44)), "")  # 3 km in 44 secondi: possibile
        self.assertEqual(why(sea, (39.01, 15.6, now - 44)), "")  # già confermata laggiù
        held = dmr.Held()
        self.assertFalse(held.accept("7", sea, now, "x"))
        self.assertEqual(held.radios(now), ["7"])
        self.assertFalse(held.accept("7", sea, now + 1, "x"))  # lo stesso pacchetto
        self.assertFalse(held.accept("7", here, now + 44, "x"))  # non conferma l'altra: ora aspetta questa
        self.assertTrue(held.accept("7", here, now + 88, "x"))
        self.assertEqual(held.radios(now), [])
        held.accept("7", here, now, "x")
        self.assertFalse(held.accept("7", here, now + 3700, "x"))  # troppo tardi
        self.assertTrue(held.accept("7", here, now + 3701, ""))
        self.assertEqual(held.radios(now + 3701), [])

    def test_doubtful_positions_stay_out(self):
        hub, hear = self.hub()
        for i in range(3):
            hear(str(i + 1), 43.7)
        hub.dmr_in_event(1, "1", True)
        hub.nodes[("dmr", "1", False)].last_seen -= 60
        driver, board, clock = hub.boards["dmr"].driver, hub.boards["dmr"], time.time()
        def packet(radio, lat, lon, after):
            with tempfile.TemporaryDirectory() as folder, mock.patch("lora_commander.drivers.dmr.time.time", return_value=clock + after):
                (Path(folder) / "x").write_text(f"2026/12/29\t08:00:00\t{radio}\t{lat}\t{lon}\t0\t0\n")
                driver.collect(Path(folder) / "x", board)
        contact = hub.snapshot()["event"]["contacts"]["DMR1"]
        packet(1, 39.0, 15.6, 0)
        packet(9, 43.7, 11.0, 0)
        s = hub.snapshot()
        self.assertEqual({n["node_id"]: n["lat"] for n in s["nodes"]}, {"1": 43.7, "2": 43.7, "3": 43.7})
        self.assertEqual((s["event"]["contacts"]["DMR1"], s["dmr"]["networks"][0]["held"]), (contact, ["1", "9"]))
        packet(1, 43.7001, 11.0, 44)
        packet(9, 43.7, 11.0, 44)
        s = hub.snapshot()
        self.assertEqual({n["node_id"]: n["lat"] for n in s["nodes"]}, {"1": 43.7001, "2": 43.7, "3": 43.7, "9": 43.7})
        self.assertIsNone(s["dmr"]["networks"][0]["held"])
        self.assertNotIn(39.0, [p["lat"] for p in hub.store.event_positions(hub.event.id)])

    def test_same_id_on_two_networks(self):
        hub, hear = self.hub()
        hear("501", 43.0)
        hear("501", 44.0, board="dmr-2")
        self.assertEqual(hub.dmr_all_in_event(), 2)
        self.assertEqual(hub.event.members, ["IU0ABC", "N1CALL", "DMR501", "DMR501G2"])
        hub.change_dmr_name(2, "501", "Beta")
        s = hub.snapshot()
        self.assertEqual({n["station"]: (n["lat"], n["name"], n["operator"]) for n in s["nodes"]}, {"DMR501": (43.0, "GRUPPO 1 · 501", True), "DMR501G2": (44.0, "GRUPPO B · 501 Beta", True)})
        self.assertEqual((s["dmr"]["names"], s["dmr"]["groups"]), ({"DMR501G2": "Beta"}, {"1": "GRUPPO 1", "2": "GRUPPO B"}))
        hub.change_dmr_name(2, "501", "IU0ABC")  # solo quella della seconda rete diventa dell'operatore
        self.assertEqual(hub.event.members, ["IU0ABC", "N1CALL", "DMR501"])
        self.assertEqual({n["station"] for n in hub.snapshot()["nodes"]}, {"DMR501", "IU0ABC-DMR501G2"})
        self.assertEqual(hub.snapshot()["event"]["levels"]["IU0ABC"], "ok")
        with self.assertRaisesRegex(ValueError, "IU0ABC"):
            hub.change_event("add", hub.event.id, calls="DMR0501G2")
        self.assertTrue(hub.report(hub.event.id)[1])

    def test_in_the_event_with_its_own_id(self):
        hub, hear = self.hub(calls="N1CALL DMR0077")
        number = hub.event.id
        hear("1234", 43.0)
        self.assertEqual(hub.event.members, ["N1CALL", "DMR77"])
        self.assertFalse(hub.snapshot()["nodes"][0]["operator"])  # di base non è di nessuno e non è nell'evento
        hub.dmr_in_event(1, "1234", True)
        hub.change_dmr_name(1, "1234", "Alfa")
        s = hub.snapshot()
        self.assertEqual((s["event"]["members"], s["event"]["levels"]["DMR1234"], s["event"]["levels"]["DMR77"]), (["N1CALL", "DMR77", "DMR1234"], "ok", "wait"))
        self.assertEqual((s["nodes"][0]["operator"], s["nodes"][0]["name"], s["dmr"]["names"]), (True, "GRUPPO 1 · 1234 Alfa", {"DMR1234": "Alfa"}))
        self.assertEqual([r["call"] for r in recipients(hub.event, [], [], [])], ["N1CALL"])  # a una radio DMR non si scrive
        with self.assertRaisesRegex(ValueError, "non riceve"):
            hub.multi.start(number, "ciao", {"DMR77": "dmr"})
        hub.dmr_in_event(1, "1234", False)
        self.assertEqual(hub.event.members, ["N1CALL", "DMR77"])
        hub.change_event("add", number, calls="DMR16777215")  # l'ID più lungo
        self.assertTrue(hub.report(number)[1])

    def test_a_callsign_as_name_pairs_the_radio(self):
        hub, hear = self.hub()  # di IU0ABC si segue solo un apparato
        number = hub.event.id
        hear("1234", 43.0)
        hub.change_dmr_name(1, "1234", "iu0abc")
        s = hub.snapshot()
        node = s["nodes"][0]
        self.assertEqual((node["station"], node["name"], node["operator"], s["event"]["levels"]["IU0ABC"], s["event"]["contacts"]["N1CALL"]), ("IU0ABC-DMR1234", "GRUPPO 1 · 1234 IU0ABC", True, "ok", None))
        self.assertEqual(s["event"]["heard"], {})  # non è un apparato a cui scrivere
        self.assertEqual(s["event"]["members"], ["IU0ABC", "N1CALL"])
        for wrong in (lambda: hub.dmr_in_event(1, "1234", False), lambda: hub.change_event("add", number, calls="DMR1234")):
            with self.assertRaisesRegex(ValueError, "IU0ABC"):
                wrong()
        hub.change_dmr_name(1, "1234", "Alfa")
        self.assertIsNone(hub.snapshot()["event"]["contacts"]["IU0ABC"])
        hub.dmr_in_event(1, "1234", True)
        hub.change_dmr_name(1, "1234", "IZ0XYZ")  # era nell'evento con l'ID: ci resta, come operatore
        self.assertEqual(hub.event.members, ["IU0ABC", "N1CALL", "IZ0XYZ"])
        self.assertEqual(hub.snapshot()["event"]["levels"]["IZ0XYZ"], "ok")
        self.assertEqual({p["station"] for p in hub.store.event_positions(number)}, {"IU0ABC-DMR1234", "DMR1234", "IZ0XYZ-DMR1234"})
        self.assertEqual([x["action"] for x in hub.store.event_steps(number)], ["open", "radio", "radio_off", "add", "radio", "remove", "add"])
        self.assertTrue(hub.report(number)[1])

    def test_weak_signal_chain(self):
        """Con «segnale debole» passano tre programmi, e alla fine si fermano tutti."""
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("rtl_sdr", "echo $$ >> {0}/pids; echo \"$@\" > {0}/tuned; exec sleep 60"), ("dmr-ricevi", "echo $$ >> {0}/pids; printf '{1}\\n{1}\\n' >> \"$2\"; exec cat"),
                               ("dsd-fme", "echo $$ >> {0}/pids; exec cat")):
                path = Path(folder) / name
                path.write_text("#!/bin/sh\n" + text.format(folder, GOOD.replace("\t", "\\t")) + "\n")
                path.chmod(0o755)
            driver, sink, stop = DmrDriver("dmr", {"frequency": 446.0, "weak": True}), mock.Mock(), threading.Event()
            with mock.patch("lora_commander.dmr.program", lambda name="dsd-fme": str(Path(folder) / name)), mock.patch.dict(os.environ, PATH=folder + ":" + os.environ["PATH"]):
                thread = threading.Thread(target=driver.listen, args=(sink, 0, stop, lambda: False))
                thread.start()
                wait_for(lambda: driver.fixes == 1)
                stop.set()
                thread.join(8)
            self.assertFalse(thread.is_alive())
            self.assertIn("-f 446050000 -s 240000 -g 49", (Path(folder) / "tuned").read_text())
            for pid in (Path(folder) / "pids").read_text().split():
                self.assertFalse(Path("/proc", pid).exists() and "Z" not in Path("/proc", pid, "stat").read_text().split(")")[1][:3])

    def test_signal_and_errors(self):
        for weak, line, dbm in ((False, b" Signal; RMS: 1149; Errors: %d;\n", -81), (True, b" Signal; Power: -20.0; Errors: %d;\n", -92)):
            driver = DmrDriver("dmr", {"frequency": 446.0, "weak": weak})
            self.assertEqual((driver.signal, driver.level), (None, None))
            driver._listen([b" Channel; RMS: 1149;\n", b" Channel; RMS: 11;\n"] if not weak else [b" Channel; Power: -20.0;\n", b" Channel; Power: -60.1;\n"])
            self.assertEqual((driver.signal, driver.level), (None, dbm))  # segnale che non si decodifica
            driver._listen([line % (i % 4 == 0) for i in range(44)])  # i primi 4 potrebbero essere rumore
            self.assertEqual((driver.signal["dbm"], driver.signal["ber"]), (dbm, 1.2))
            self.assertAlmostEqual(driver.signal["ts"], time.time(), delta=5)

    def test_noise_is_not_a_signal(self):
        driver = DmrDriver("dmr", {"frequency": 446.0, "weak": True})
        with mock.patch("time.monotonic", side_effect=range(100)):
            for _ in range(50):
                driver._measure(b" Signal; Power: -50.0; Errors: 5;\n")
        self.assertIsNone(driver.signal)

    def test_a_group_switched_off_leaves_map_and_event(self):
        hub, hear = self.hub(calls="N1CALL DMR1 DMR2 DMR1G2")
        hub._start_dmr = lambda: None
        hub.change_dmr_name(1, "3", "IZ0XYZ")
        hub.change_event("add", hub.event.id, calls="IZ0XYZ")
        for radio in "123":
            hear(radio, 43.0)
        hear("1", 43.0, board="dmr-2")
        rows = lambda *on: [{"id": n["id"], "kind": n["kind"], "frequency": n["frequency"], "group": n["group"], "on": n["id"] in on} for n in hub.dmr["networks"]]
        with mock.patch("lora_commander.dmr.program", return_value="x"):
            hub.change_dmr({"on": True, "networks": rows(2)})
            s = hub.snapshot()
            self.assertEqual((s["event"]["members"], [n["board_id"] for n in s["nodes"]]), (["N1CALL", "DMR1G2", "IZ0XYZ"], ["dmr-2"]))
            self.assertNotIn("alarm", s["event"]["levels"].values())
            hub.change_dmr({"on": True, "networks": rows(1, 2)})
            self.assertEqual(len(hub.snapshot()["nodes"]), 4)  # con l'ultima posizione dall'archivio
            self.assertEqual(hub.dmr_all_in_event(), 2)
            self.assertEqual(set(hub.event.members), {"N1CALL", "DMR1", "DMR2", "DMR1G2", "IZ0XYZ"})
            hub.change_dmr({"on": False, "networks": rows(1, 2)})  # ricezione tutta spenta
            self.assertEqual(hub.event.members, ["N1CALL", "IZ0XYZ"])

    def test_all_received(self):
        hub, hear = self.hub()
        with self.assertRaisesRegex(ValueError, "nessuna radio"):
            hub.dmr_all_in_event()
        for radio, ago in (("3", 0), ("2", 0), ("9", 90000), ("4", 0)):
            hear(radio, 43.0, ago)
        hub.change_dmr_name(1, "4", "IZ0XYZ")
        self.assertEqual(hub.dmr_all_in_event(), 3)
        self.assertEqual(hub.event.members, ["IU0ABC", "N1CALL", "DMR2", "DMR3", "IZ0XYZ"])  # non quella di ieri
        hub, hear = self.hub("ham")
        hear("2", 43.0)  # rete radioamatoriale: può essere un estraneo
        with self.assertRaisesRegex(ValueError, "radioamatoriali si aggiungono una per una"):
            hub.dmr_all_in_event()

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
            self.assertEqual({n["station"]: (n["operator"], n["name"]) for n in s["nodes"]}, {"IU0ABC-DMR2220001": (True, "GRUPPO 1 · 2220001 IU0ABC"), "DMR2229999": (False, "GRUPPO 1 · 2229999")})
            hub, hear = self.hub("civil", radioid_file=path)  # rete civile: l'elenco suggerisce soltanto
            hear("2220001", 43.0)
            s = hub.snapshot()
            self.assertEqual((s["nodes"][0]["station"], s["nodes"][0]["operator"], s["dmr"]["networks"][0]["radios"]["2220001"]), ("DMR2220001", False, {"name": "", "call": "", "radioid": "IU0ABC", "member": "DMR2220001"}))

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
        board = mock.Mock(id="dmr", status="", error="")
        with mock.patch("lora_commander.drivers.dmr.plugged", return_value=0):
            tuner = Tuner([board])
            tuner.start()
            wait_for(lambda: "chiavetta" in board.error)
            tuner.stop()
        self.assertFalse(board.driver.listen.called)


if __name__ == "__main__":
    unittest.main()
