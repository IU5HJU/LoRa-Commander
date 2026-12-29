"""Livello dei fiumi: tabella con la forma di quella del Centro Funzionale della Toscana."""
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from datetime import datetime

from lora_commander.hub import Hub
from lora_commander.quakes import Feed
from lora_commander.rivers import CET, HEADINGS, alarms, places, read_page
from lora_commander.server import Server
from lora_commander.storage import Store

from .test_hub import AUTH, wait_for

HEAD = "html += '<th>Livelli</th>" + "".join(f"<th>{h}</th>" for h in HEADINGS) + "<th>Stato</th>';"
NOW = datetime(2026, 12, 28, 13, 20, tzinfo=CET).timestamp()


def row(code="T1", river="Arno", name="Ponte (GPRS)", second="5.50", first="3.00", level="0.89", flow="", changes=("-0.02", "-0.12", "-0.23"), when="28/12 13.15"):
    cells = [code, river, name, "FI", "-", "A3", second, first, level, flow, *changes, when, "", "1", "0", "", "", "", "", ""]
    return "x[0] = new Array(" + ",".join(f'"{c}"' for c in cells) + ");"


def read(*rows, now=NOW):
    return read_page("var x = new Array();" + "".join(rows) + HEAD, now, {"T1": (43.7, 11.2)})


class RiverTest(unittest.TestCase):
    def test_values(self):
        [r, other] = read(row(flow="101.30"), row(code="T2", name="S. Giovanni alla Vena valle (RADIO)", second="", first="", level="-9999"))
        self.assertEqual((r.river, r.name, r.level, r.first, r.second, r.flow), ("Arno", "Ponte", 0.89, 3.0, 5.5, 101.3))
        self.assertEqual(((r.change1, r.change3, r.change6), r.lat, NOW - r.ts), ((-0.02, -0.12, -0.23), 43.7, 300))
        self.assertEqual((other.name, other.level, other.state, other.lat), ("S. Giovanni alla Vena valle", None, "", None))

    def test_state_and_trend(self):
        for level, first, second, expected in (("2.99", "3.00", "5.50", "below"), ("3.00", "3.00", "5.50", "first"), ("5.50", "3.00", "5.50", "second"),
                                               ("9", "", "", ""), ("-5.30", "3.00", "4.50", "below"), ("6", "", "5.50", "second")):
            self.assertEqual(read(row(level=level, first=first, second=second))[0].state, expected, level)
        for change, expected in (("0.03", 1), ("0.02", 0), ("-0.02", 0), ("-0.03", -1), ("", 0)):
            self.assertEqual(read(row(changes=(change, "", "")))[0].trend, expected, change)

    def test_year_is_the_last_one_passed(self):
        new_year = datetime(2027, 1, 1, 0, 5, tzinfo=CET).timestamp()
        self.assertEqual(new_year - read(row(when="31/12 23.45"), now=new_year)[0].ts, 1200)
        self.assertEqual(new_year - read(row(when="01/01 00.00"), now=new_year)[0].ts, 300)

    def test_changed_page_is_refused(self):
        swapped = HEAD.replace("liv.2", "x").replace("liv.1", "liv.2").replace("x", "liv.1")
        for page in ("", HEAD, row(), row() + swapped, HEAD + row(when="ieri"), HEAD + row().replace('"FI",', "")):
            with self.assertRaises(ValueError):
                read_page(page, NOW, {})

    def test_positions(self):
        known = places()
        self.assertGreater(len(known), 190)
        self.assertTrue(all(42 < lat < 44.6 and 9.5 < lon < 12.6 for lat, lon in known.values()))

    def test_alarms(self):
        held = {}

        def now(level, **more):
            return [(a["name"], a["number"], a["limit"]) for a in alarms(read(row(level=level, **more)), held)]
        self.assertEqual(now("2.99"), [])
        self.assertEqual(now("3.00"), [("Ponte", 1, 3.0)])
        self.assertEqual(now("2.95"), [("Ponte", 1, 3.0)])  # oscilla: non è finita
        self.assertEqual(now("-9999"), [("Ponte", 1, 3.0)])  # senza misura resta com'era
        self.assertEqual(now("5.50"), [("Ponte", 2, 5.5)])
        self.assertEqual(now("5.46"), [("Ponte", 2, 5.5)])
        self.assertEqual(now("5.44"), [("Ponte", 1, 3.0)])
        self.assertEqual(now("2.94"), [])
        self.assertEqual(now("2.96"), [])
        self.assertEqual(now("9", first="", second=""), [])

    def test_alarms_on_every_river(self):
        rows = read(row("A", "Arno", "Signa", level="4"), row("B", "Sieve", "Dicomano (GPRS)", level="3.1"), row("C", "Cecina", "Volterra", level="6"), row("D", "Era", "Capannoli", level="1"))
        self.assertEqual([(a["river"], a["number"], a["code"]) for a in alarms(rows, {})], [("Cecina", 2, "C"), ("Arno", 1, "A"), ("Sieve", 1, "B")])
        self.assertEqual((rows[0].province, rows[0].area, rows[0].zone), ("FI", "-", "A3"))

    def test_only_on_the_internet_map(self):
        hub = Hub([{"id": "a", "driver": "simulator", "options": {}}], Store())
        hub.feed = hub.vona = Feed(lambda: [])
        hub.rivers = Feed(lambda: read(row(level="4")))
        self.assertEqual((hub.snapshot()["rivers"], hub.snapshot()["river_feed"], hub.rivers.time), ([], None, None))
        hub.snapshot(internet=True)
        wait_for(lambda: hub.rivers.time)
        [r] = hub.snapshot(internet=True)["rivers"]
        self.assertEqual((r["state"], r["trend"], r["level"]), ("first", 0, 4.0))
        watching = hub.snapshot(watch_rivers=True)  # l'avviso vale con ogni mappa, ma i livelli in Zona non si danno
        self.assertEqual((watching["rivers"], [a["name"] for a in watching["river_alarms"]], watching["river_feed"]["failed"]), ([], ["Ponte"], False))
        self.assertIsNone(hub.snapshot()["river_alarms"])
        self.assertLessEqual(set(r), set(watching["river_alarms"][0]))  # la pagina li descrive con la stessa funzione

    def test_alarms_unknown_until_the_first_download(self):
        hub = Hub([{"id": "a", "driver": "simulator", "options": {}}], Store())
        hub.rivers = Feed(read)  # nessuna riga: errore
        self.assertIsNone(hub.snapshot(watch_rivers=True)["river_alarms"])
        wait_for(lambda: hub.rivers.failed)
        s = hub.snapshot(watch_rivers=True)
        self.assertEqual((s["river_alarms"], s["river_feed"], s["river_times"]), (None, {"time": None, "failed": True, "radio": None}, {}))


class EventRiversTest(unittest.TestCase):
    def setUp(self):
        self.hub = Hub([{"id": "a", "driver": "simulator", "options": {}}], Store())
        self.hub.clock.state = lambda: {"ok": True}
        self.hub.feed = self.hub.vona = Feed(lambda: [])
        self.hub.rivers = Feed(lambda: read(row("A", level="4"), row("B", "Era", "Capannoli"), row("C", "Mare", "Porto", first="", second="")))
        self.hub.change_event("open", name="Piena", calls="N1OP")
        self.event = self.hub.event.id

    def ready(self):
        self.hub.rivers.get()
        wait_for(lambda: self.hub.rivers.time)

    def test_shared_by_every_page(self):
        with self.assertRaisesRegex(ValueError, "non sono ancora arrivati"):
            self.hub.change_rivers("add", self.event, ["A"])
        self.ready()
        self.assertIsNone(self.hub.snapshot()["river_alarms"])  # nessuno le segue ancora
        self.hub.change_rivers("add", self.event, ["A"])
        self.hub.change_rivers("add", self.event, ["A", "B"])  # da un'altra postazione: non si perde niente
        s = self.hub.snapshot()  # mappa Zona, la pagina non chiede i fiumi
        self.assertEqual((s["event"]["rivers"], s["rivers"], [a["code"] for a in s["river_alarms"]]), ({"A": "Arno · Ponte", "B": "Era · Capannoli"}, [], ["A"]))
        self.assertEqual(Hub([], self.hub.store).snapshot()["event"]["rivers"], s["event"]["rivers"])  # resta dopo un riavvio
        self.hub.change_rivers("remove", self.event, ["B", "Z"])
        self.assertEqual(list(self.hub.snapshot()["event"]["rivers"]), ["A"])
        self.assertEqual([(x["action"], x["calls"]) for x in self.hub.store.event_steps(self.event) if x["action"].startswith("river")],
                         [("river_add", "Arno · Ponte"), ("river_add", "Era · Capannoli"), ("river_remove", "Era · Capannoli")])
        steps = zipfile.ZipFile(io.BytesIO(self.hub.report(self.event)[1])).read("xl/worksheets/sheet6.xml").decode()
        self.assertIn("Idrometri seguiti, tolti", steps)
        self.hub.change_event("close", self.event)
        with self.assertRaisesRegex(ValueError, "non è più aperto"):
            self.hub.change_rivers("add", self.event, ["B"])
        self.hub.change_event("open", name="Altro", calls="N1OP")
        self.assertEqual(self.hub.snapshot()["event"]["rivers"], {})

    def test_refused(self):
        self.ready()
        with self.assertRaisesRegex(ValueError, "non aggiunte: C, Z"):
            self.hub.change_rivers("add", self.event, ["A", "C", "Z"])
        self.assertEqual(list(self.hub.snapshot()["event"]["rivers"]), ["A"])
        with self.assertRaises(ValueError):
            self.hub.change_rivers("x", self.event, ["A"])

    def test_http(self):
        self.ready()
        server = Server(("127.0.0.1", 0), self.hub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(data):
            try:
                return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/rivers", json.dumps(data).encode(),
                                                                     {**AUTH, "Content-Type": "application/json"})).status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code
        good = {"action": "add", "event": self.event, "codes": ["A"]}
        self.assertEqual([post(good), post({**good, "codes": "A"}), post({**good, "codes": [1]}), post({**good, "event": "1"}), post([]), post({**good, "event": 99}), post({**good, "codes": ["TOS01004679"] * 200})],
                         [200, 400, 400, 400, 400, 400, 400])
        self.assertLess(len(json.dumps({**good, "codes": ["TOS01004679"] * 200})), 4096)  # tutte insieme ci stanno


if __name__ == "__main__":
    unittest.main()
