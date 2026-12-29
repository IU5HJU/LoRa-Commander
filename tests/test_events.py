"""Evento di protezione civile: operatori, diretti da decidere, blocchi."""
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from lora_commander.events import read_calls, read_devices
from lora_commander.filters import Filter
from lora_commander.hub import Hub
from lora_commander.model import Message, Node, Weather
from lora_commander.server import Server
from lora_commander.storage import Store

from .test_hub import AUTH

BOARD = [{"id": "a", "driver": "simulator", "options": {"callsign": "N0ME-11"}}]
EVENT = Filter(view="event")


def quiet(s):
    return [c for c, level in s["event"]["levels"].items() if level in ("warn", "alarm")]


class EventTest(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.hub = Hub(BOARD, self.store)
        self.hub.clock.state = lambda: {"ok": True}

    def rx(self, sender, to, text, ts=None):
        self.store.add(Message("a", "rx", sender, text, recipient=to, ts=ts or time.time()))

    def see(self, chosen=EVENT):
        s = self.hub.snapshot(chosen)
        return [(m["text"], m["ask"]) for m in s["messages"]], s["event"]["pending"], s["hidden"]

    def test_who_is_seen(self):
        self.rx("N1OP-1", "222", "vecchissimo", time.time() - 3 * 86400)
        self.hub.change_event("open", name="Alluvione  Empoli", calls="n1op, N2OP-7")
        for sender, to, text in (("N1OP-12", None, "op a tutti"), ("N2OP-1", "22298", "op a gruppo"),
                                 ("N1OP-1", "N9XX", "op ad altri"), ("N1OPX-1", None, "nome simile"),
                                 ("N7EX-1", "222", "estraneo"), ("N7EX-1", "N9XX", "estraneo ad altri"),
                                 ("N7EX-1", "N0ME-11", "estraneo a noi"), ("N7EX-2", "N0ME", "ancora"),
                                 ("N8EX", "N0ME-7", "altro"), ("N0ME-7", "222", "nostro portatile")):
            self.rx(sender, to, text)
        self.store.add(Message("a", "tx", "N0ME-11", "inviato", ts=time.time()))
        operators = [("op a tutti", False), ("op a gruppo", False), ("op ad altri", False)]
        ours = [("nostro portatile", False), ("inviato", False)]
        strangers = [("estraneo a noi", True), ("ancora", True), ("altro", True)]
        self.assertEqual(self.see(), (operators + strangers + ours, 2, 3))
        self.assertIn(("altro", True), self.see(Filter())[0])  # si può decidere anche da «Tutto»
        # gli altri filtri della postazione non nascondono gli operatori
        self.assertEqual(self.see(Filter(all=False, group=False, others=False, view="event"))[0], operators + strangers + ours)

        number = self.hub.event.id
        self.hub.change_event("block", number, calls="N7EX-1")
        self.assertEqual(self.see(), (operators + strangers[2:] + ours, 1, 5))
        self.hub.change_event("add", number, calls="N8EX")
        self.assertEqual(self.see()[:2], (operators + [("altro", False)] + ours, 0))
        self.assertIn(("estraneo a noi", False), self.see(Filter())[0])  # bloccato, ma non perso
        self.hub.change_event("add", number, calls="N7EX")  # ci si ripensa
        self.assertEqual((self.hub.event.members, self.hub.event.blocked), (["N1OP", "N2OP", "N8EX", "N7EX"], []))
        self.hub.change_event("remove", number, calls="N7EX")
        self.assertEqual(self.see()[1], 1)

    def test_contacts_and_silence(self):
        now = time.time()
        board = self.hub.boards["a"]
        self.hub.change_event("open", name="X", calls="N1OP N2OP N3OP N4OP N0ME")
        board.node(Node("a", "N1OP-7", last_seen=now - 4000, lat=43.7, lon=10.9))
        board.node(Node("a", "N1OP-7", last_seen=now - 60))  # un messaggio: la posizione resta quella di prima
        board.node(Node("a", "N1OP-9", last_seen=now - 9000, lat=43.7, lon=10.9))
        self.rx("N2OP-1", "222", "eccomi", now - 1700)
        board.node(Node("a", "N2OP-1", last_seen=now - 5000, lat=43.7, lon=10.9))
        board.node(Node("a", "N3OP", last_seen=now - 2900, lat=43.7, lon=10.9))
        board.node(Node("a", "N7EX", last_seen=now, lat=43.7, lon=10.9))
        self.assertEqual(quiet(self.hub.snapshot()), [])  # il silenzio di prima dell'evento non conta
        self.hub.event.joined = {c: now - 7200 for c in self.hub.event.members}
        s = self.hub.snapshot(EVENT)
        self.assertEqual({c: ts and round(now - ts) for c, ts in s["event"]["contacts"].items()},
                         {"N1OP": 60, "N2OP": 1700, "N3OP": 2900, "N4OP": None, "N0ME": None})
        self.assertEqual(quiet(s), ["N3OP"])  # N4OP: l'evento è appena aperto
        nodes = {n["node_id"]: n for n in s["nodes"]}
        self.assertEqual({c for c, n in nodes.items() if n["operator"]}, {"N1OP-7", "N1OP-9", "N2OP-1", "N3OP"})
        self.assertEqual([c for c, n in nodes.items() if n["level"] in ("warn", "alarm")], ["N3OP"])
        self.assertEqual(round(now - nodes["N1OP-7"]["located"]), 4000)
        self.hub.event.added = {c: now - 2900 for c in self.hub.event.members}
        self.assertEqual(quiet(self.hub.snapshot()), ["N3OP", "N4OP"])  # noi mai

    def test_report(self):
        now, board = time.time(), self.hub.boards["a"]
        board.node(Node("a", "N1OP-7", last_seen=now - 500, lat=43.7, lon=10.9))
        self.hub.change_event("open", name="Alluvione d'Empoli è <1>", calls="N1OP N2OP")
        number = self.hub.event.id
        board.node(Node("a", "N1OP-7", last_seen=now + 1, lat=43.8, lon=10.8))
        board.node(Node("a", "N9XX", last_seen=now + 1, lat=40, lon=10))
        self.rx("N2OP-1", "222", "=1+1 <b>&\x07")
        self.rx("N7EX", "N0ME-11", "disturbo")
        self.rx("N8EX", "222", "fuori")
        self.hub.change_event("block", number, calls="N7EX")
        self.hub.change_event("remove", number, calls="N2OP")
        self.hub.change_event("close", number)
        board.node(Node("a", "N1OP-7", last_seen=now + 900, lat=1, lon=1))  # dopo la chiusura non conta
        name, data = self.hub.report(number)
        self.assertRegex(name, r"^registro-alluvione-d-empoli-e-1-\d{4}-\d\d-\d\d\.xlsx$")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for part in z.namelist():
                ElementTree.fromstring(z.read(part))
            sheets = [[["".join(c.itertext()) for c in row] for row in ElementTree.fromstring(
                z.read(f"xl/worksheets/sheet{i}.xml")).iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row")]
                for i in range(1, 7)]
        summary, people, log, track, natural, steps = sheets
        self.assertEqual(len(natural), 1)  # solo l'intestazione
        self.assertEqual([(r[0], r[1], next(x for x in r[2:] if x.isdigit())) for r in people[1:]], [("N1OP", "operatore", "0"),
                         ("N2OP", "operatore tolto", "1"), ("N7EX", "bloccato", "1")])
        self.assertEqual([r[4] for r in log[1:]], ["=1+1 <b>&", "disturbo"])
        self.assertEqual([r[1:4] for r in track[1:]], [["N1OP-7", "43.7", "10.9"], ["N1OP-7", "43.8", "10.8"]])
        self.assertEqual([r[1:] for r in steps[1:]], [["Evento aperto", "N1OP, N2OP"], ["Bloccati", "N7EX"], ["Tolti", "N2OP"], ["Evento chiuso"]])
        written = datetime(1899, 12, 30) + timedelta(days=float(steps[1][0]))  # ora italiana, qualunque sia quella del computer
        self.assertLess(abs(written - datetime.now(ZoneInfo("Europe/Rome")).replace(tzinfo=None)), timedelta(seconds=30))
        self.assertIsNone(self.hub.report(number + 1))
        self.hub.clock.state = lambda: {"ok": False}
        self.hub.change_event("reopen", number)
        self.assertEqual([s["action"] for s in self.store.event_steps(number)][-2:], ["reopen", "clock"])

    def test_report_quakes_and_volcanoes(self):
        now, board = time.time(), self.hub.boards["a"]
        board.driver.network = "MeshCom"
        text = "TERREMOTO M 3.1 a Norcia - Prof. 9 km - " + datetime.fromtimestamp(now - 60, ZoneInfo("UTC")).strftime("%d/%m/%Y %H:%M UTC")
        volcano = "VULCANI: STROMBOLI [ARANCIONE] 21/12/2025 20:22 ora ITA - INGV VONA"

        def heard(station, body, ts):
            board.message(Message("a", "rx", station, body, ts=ts))
        heard("N1Q", text.replace("3.1", "5.5"), now - 90000)  # più di 24 ore prima dell'apertura
        heard("N2Q", "Esercitazione " + text, now - 3600)
        self.hub.change_event("open", name="X", calls="N1OP")
        event = self.hub.event
        heard("N3Q", text, now + 1)
        heard("N4Q", text, now + 2)
        heard("N5Q", volcano, now + 3)
        event.closed = now + 10
        self.store.save_event(event)
        heard("N6Q", text, now + 20)  # dopo la chiusura: non è una provenienza di questo registro
        heard("N6Q", text.replace("3.1", "4.4"), now + 21)
        board.weather(Weather("a", "N7Q", "sensor", now + 200 * 86400, temp=1))  # la pulizia del meteo non tocca questi dati
        with zipfile.ZipFile(io.BytesIO(self.hub.report(event.id)[1])) as z:
            rows = [[c.get("r")[0] + ":" + "".join(c.itertext()) for c in row] for row in ElementTree.fromstring(
                z.read("xl/worksheets/sheet5.xml")).iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row")][1:]
        self.assertEqual([[c for c in r if c[0] in "BDEFGM"] for r in rows], [
            ["B:terremoto", "D:Norcia (PG)", "E:3.1", "F:9.0", "M:ESERCITAZIONE, prima dell'apertura"],
            ["B:terremoto", "D:Norcia (PG)", "E:3.1", "F:9.0"],
            ["B:vulcano", "D:Stromboli", "G:arancione, codice aviazione (VONA)"]])
        sources = next(c for c in rows[1] if c[0] == "K")
        self.assertRegex(sources, r"^K:MeshCom N3Q \(.*\); MeshCom N4Q \([^;]*\)$")

    def test_chosen_device(self):
        now, board = time.time(), self.hub.boards["a"]

        def node(call, ago, own=False):
            board.node(Node("a", call, last_seen=now - ago, lat=43.7, lon=10.9, own=own))
        node("N1OP-10", 10)  # nodo fisso a casa
        node("N1OP-9", 3000)
        node("N0ME-11", 10, own=True)
        node("N0ME-9", 3000)
        self.hub.change_event("open", name="X", calls="N1OP N2OP n0me")
        event = self.hub.event
        event.added = {c: now - 7200 for c in event.members}
        event.joined = dict(event.added)

        def see():
            s = self.hub.snapshot(EVENT)
            return quiet(s), sorted(n["node_id"] for n in s["nodes"] if n["operator"]), s
        self.assertEqual(see()[0], ["N2OP"])  # il nodo fisso copre il silenzio, e la nostra stazione non si cerca
        for calls in ("n1op-9", "N0ME-9"):
            self.hub.change_event("device", event.id, calls=calls)
        self.assertEqual(see()[0], ["N2OP"])  # non tacevano: con il nuovo apparato hanno tempo per farsi sentire
        event.joined = {c: now - 7200 for c in event.members}  # e se poi non lo fanno
        silent, operators, s = see()
        self.assertEqual((event.members, silent, operators), (["N1OP", "N2OP", "N0ME"], ["N1OP", "N2OP", "N0ME"], ["N0ME-9", "N1OP-9"]))
        self.assertEqual([d["id"] for d in s["event"]["heard"]["N1OP"]], ["N1OP-10", "N1OP-9"])
        self.rx("N1OP-10", "222", "da casa")  # si legge, ma non è un contatto dal campo
        silent, _, s = see()
        self.assertEqual((silent[0], [m["text"] for m in s["messages"]]), ("N1OP", ["da casa"]))
        self.rx("N1OP-9", "222", "dal campo")
        self.assertEqual(see()[0], ["N2OP", "N0ME"])
        before = len(self.store.event_positions(event.id))
        node("N1OP-10", -1)
        node("N1OP-9", -1)
        self.assertEqual([p["station"] for p in self.store.event_positions(event.id)][before:], ["N1OP-9"])
        self.assertEqual(self.store.events()[0].devices, {"N1OP": ["N1OP-9"], "N0ME": ["N0ME-9"]})
        with zipfile.ZipFile(io.BytesIO(self.hub.report(event.id)[1])) as z:
            people, steps = z.read("xl/worksheets/sheet2.xml").decode(), z.read("xl/worksheets/sheet6.xml").decode()
        self.assertEqual(people.count(">N1OP<"), 1)
        self.assertIn(">N1OP-9<", people)
        self.assertIn("Apparato seguito", steps)
        self.hub.change_event("device", event.id, calls="N1OP")  # di nuovo tutti
        self.assertEqual(event.devices, {"N0ME": ["N0ME-9"]})
        self.hub.change_event("device", event.id, calls="N0ME-11")  # la nostra stazione non va cercata
        self.assertNotIn("N0ME", see()[0])
        self.hub.change_event("remove", event.id, calls="N0ME-9")
        self.assertEqual((event.members, event.devices), (["N1OP", "N2OP"], {}))
        with self.assertRaises(ValueError):
            self.hub.change_event("device", event.id, calls="N0ME-9")

    def test_levels_and_settings(self):
        self.hub.change_event("open", name="X", calls="N1OP N2OP N3OP")
        event, now = self.hub.event, time.time()
        event.added = {c: now - 7200 for c in event.members}
        event.joined = dict(event.added)
        self.store._db.execute("UPDATE event_steps SET ts = ts - 7200")

        def levels():
            return self.hub.snapshot()["event"]["levels"]
        for call, minutes in (("N1OP", 44), ("N2OP", 46), ("N3OP", 76)):
            self.hub.boards["a"].node(Node("a", call, last_seen=now - minutes * 60))
        self.hub.change_event("add", event.id, calls="N4OP")  # appena aggiunto: non è già in ritardo
        self.assertEqual(levels(), {"N1OP": "ok", "N2OP": "warn", "N3OP": "alarm", "N4OP": "wait"})
        event.added["N4OP"] -= 2760
        self.assertEqual(levels()["N4OP"], "warn")
        event.added["N4OP"] -= 1860
        self.assertEqual(levels()["N4OP"], "alarm")
        self.hub.change_event("device", event.id, calls="N4OP-9")
        self.assertEqual(levels()["N4OP"], "alarm")  # taceva già: cambiare apparato non lo scusa
        again = self.store.events()[0].added  # dopo un riavvio si ritrova dalle operazioni
        self.assertAlmostEqual(again["N4OP"], now, delta=5)
        self.assertAlmostEqual(again["N1OP"], now - 7200, delta=5)

        # sentito l'ultima volta molto prima di essere aggiunto: il tempo parte dall'aggiunta
        self.hub.boards["a"].node(Node("a", "N5OP", last_seen=now - 90 * 60))
        self.hub.boards["a"].node(Node("a", "N6OP", last_seen=now - 5 * 60))
        self.hub.change_event("add", event.id, calls="N5OP N6OP")
        self.assertEqual([levels()[c] for c in ("N5OP", "N6OP")], ["wait", "ok"])
        event.joined["N5OP"] -= 4560
        self.assertEqual(levels()["N5OP"], "alarm")
        self.hub.change_event("remove", event.id, calls="N5OP")
        self.hub.change_event("remove", event.id, calls="N6OP")

        self.hub.change_settings({"silence_warn": 5, "silence_alarm": 45})
        self.assertEqual([levels()[c] for c in ("N1OP", "N2OP")], ["warn", "alarm"])
        self.assertEqual(Hub(BOARD, self.store).settings, {"silence_warn": 5, "silence_alarm": 45})
        self.assertEqual((self.store.event_steps(event.id)[-1]["action"], self.store.event_steps(event.id)[-1]["calls"]), ("limits", "5 45"))
        for bad in ({"silence_warn": 45}, {"silence_warn": 0}, {"silence_alarm": 1441}, {"silence_warn": 2.5}, {"silence_warn": True},
                    {"silence_warn": None}, {"altro": 1}, [], "x"):
            with self.assertRaises(ValueError, msg=bad):
                self.hub.change_settings(bad)
        self.assertEqual(self.hub.settings, {"silence_warn": 5, "silence_alarm": 45})
        self.hub.change_event("close", event.id)
        self.hub.change_settings({"silence_warn": 6})  # senza evento non c'è registro in cui scriverlo
        event.added["N4OP"] -= 9000
        self.hub.change_event("reopen", event.id)
        self.assertEqual(levels()["N4OP"], "wait")

    def test_adding_again_starts_over(self):
        self.hub.change_event("open", name="X", calls="N1OP N2OP")
        event, now = self.hub.event, time.time()
        event.added = {c: now - 86400 for c in event.members}
        event.joined = dict(event.added)
        self.store._db.execute("UPDATE event_steps SET ts = ts - 86400")
        for call in ("N1OP-9", "N2OP-9"):
            self.hub.boards["a"].node(Node("a", call, last_seen=now - 108 * 60))
        levels = lambda hub: hub.snapshot()["event"]["levels"]
        self.assertEqual(levels(self.hub), {"N1OP": "alarm", "N2OP": "alarm"})
        self.hub.change_event("add", event.id, calls="N1OP-9")  # era nell'evento da ieri: inserirlo di nuovo fa ripartire il conto
        self.assertEqual(levels(self.hub), {"N1OP": "wait", "N2OP": "alarm"})
        self.assertEqual(levels(Hub(BOARD, self.store)), {"N1OP": "wait", "N2OP": "alarm"})  # anche dopo un riavvio
        self.hub.change_event("device", event.id, calls="N2OP-9")  # cambiare solo apparato a chi già tace non lo scusa
        self.assertEqual(levels(self.hub)["N2OP"], "alarm")
        event.joined["N1OP"] -= 76 * 60
        self.assertEqual(levels(self.hub)["N1OP"], "alarm")  # se continua a tacere l'allarme torna

    def test_another_device_starts_over_unless_silent(self):
        self.hub.change_event("open", name="X", calls="N1OP N2OP N3OP N4OP")
        event, now = self.hub.event, time.time()
        event.added = {c: now - 86400 for c in event.members}
        event.joined = dict(event.added)
        self.store._db.execute("UPDATE event_steps SET ts = ts - 86400")
        for call, minutes in (("N1OP-7", 1), ("N1OP-9", 120), ("N2OP-7", 100), ("N2OP-9", 120), ("N3OP-7", 50), ("N3OP-9", 120), ("N4OP-7", 1)):
            self.hub.boards["a"].node(Node("a", call, last_seen=now - minutes * 60))
        levels = lambda hub: hub.snapshot()["event"]["levels"]
        self.assertEqual(levels(self.hub), {"N1OP": "ok", "N2OP": "alarm", "N3OP": "warn", "N4OP": "ok"})
        for call in ("N1OP-9", "N2OP-9", "N3OP-9", "N4OP-9"):  # il 9 di N4OP non si è mai sentito
            self.hub.change_event("device", event.id, calls=call)
        expected = {"N1OP": "wait", "N2OP": "alarm", "N3OP": "alarm", "N4OP": "wait"}
        self.assertEqual(levels(self.hub), expected)
        self.assertEqual(levels(Hub(BOARD, self.store)), expected)  # anche dopo un riavvio
        self.assertEqual([s["action"] for s in self.store.event_steps(event.id)], ["open", "device_new", "device", "device", "device_new"])
        self.assertTrue(self.hub.report(event.id)[1])

    def test_read_devices(self):
        self.assertEqual(read_devices("n1op-9, N1OP-7 N2OP N3OP-1 N3OP N4OP-"), {"N1OP": ["N1OP-9", "N1OP-7"], "N2OP": [], "N3OP": [], "N4OP": []})
        for text in ("N1OP-123", "N1OP-1-2", "-9", "N1OP-é"):
            with self.assertRaises(ValueError, msg=text):
                read_devices(text)

    def test_errors(self):
        self.assertEqual(read_calls(" iz5iof-11,IW5EIV;iu5kzg\nIZ5IOF "), ["IZ5IOF", "IW5EIV", "IU5KZG"])
        for name, calls in (("", "N1OP"), ("x" * 61, "N1OP"), ("X", ""), ("X", "ABC"), ("X", "12345"), ("X", "N1<b>")):
            with self.assertRaises(ValueError, msg=(name, calls)):
                self.hub.change_event("open", name=name, calls=calls)
        self.assertIsNone(self.hub.event)
        self.hub.change_event("open", name="X", calls="N1OP")
        number = self.hub.event.id
        for args in (("open", None, "Y", "N1OP"), ("add", number + 1, "", "N2OP"), ("add", number, "", ""), ("boh", number)):
            with self.assertRaises(ValueError, msg=args):
                self.hub.change_event(*args)
        self.assertEqual(self.hub.event.members, ["N1OP"])

    def test_survives_restart_close_and_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "e.db")
            store = Store(path)
            hub = Hub(BOARD, store)
            hub.change_event("open", name="Primo", calls="N1OP")
            hub.change_event("block", hub.event.id, calls="N7EX")
            store.close()
            store = Store(path)
            hub = Hub(BOARD, store)
            event = hub.snapshot()["event"]
            self.assertEqual((event["name"], event["members"], event["blocked"]), ("Primo", ["N1OP"], ["N7EX"]))
            hub.change_event("close", event["id"])
            self.assertIsNone(hub.snapshot(EVENT)["event"])
            self.assertEqual(hub.snapshot()["past_events"][0]["name"], "Primo")
            hub.change_event("reopen", event["id"])
            self.assertEqual(hub.event.members, ["N1OP"])
            store.close()

    def test_http(self):
        server = Server(("127.0.0.1", 0), self.hub)
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def post(data, kind="application/json"):
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/event",
                                             json.dumps(data).encode(), {**AUTH, "Content-Type": kind})
            try:
                with urllib.request.urlopen(request) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                error.close()
                return error.code
        try:
            opening = {"action": "open", "name": "X", "calls": "N1OP"}
            self.assertEqual([post(opening, "text/plain"), post({**opening, "calls": ["N1OP"]}), post([]), post(opening),
                              post(opening)], [415, 400, 400, 200, 400])
            self.assertEqual(self.hub.event.name, "X")
            url = f"http://127.0.0.1:{server.server_port}/api/event/{self.hub.event.id}.xlsx"
            with urllib.request.urlopen(urllib.request.Request(url, headers=AUTH)) as response:
                self.assertIn("registro-x-", response.headers["Content-Disposition"])
                self.assertEqual(response.read(2), b"PK")
            with self.assertRaises(urllib.error.HTTPError) as missing:
                urllib.request.urlopen(urllib.request.Request(url.replace(".xlsx", "9.xlsx"), headers=AUTH))
            missing.exception.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
