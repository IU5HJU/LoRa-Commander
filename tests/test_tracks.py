import time
import unittest
import unittest.mock
from datetime import datetime, timedelta

from lora_commander import tracks
from lora_commander.hub import Hub
from lora_commander.model import Node
from lora_commander.storage import Store
from lora_commander.tracks import Point

T = 1_800_000_000.0


def line(*places):
    """(minuti, nord in metri, est in metri) -> punti"""
    points = []
    for minute, north, east in places:
        tracks.add(points, T + minute * 60, 43.7 + north / 111195, 10.9 + east / 80390)
    return points


class PointsTest(unittest.TestCase):
    def test_still_is_one_point(self):
        points = line((0, 0, 0), (5, 20, 10), (10, -30, 0), (60, 5, 5))
        self.assertEqual(1, len(points))
        self.assertEqual(3600, points[0].until - points[0].ts)
        self.assertFalse(tracks.mobile(points))

    def test_slow_walk(self):
        points = line(*((i, i * 20, 0) for i in range(30)))
        self.assertTrue(tracks.mobile(points))
        self.assertTrue(all(tracks.metres(a, b) >= tracks.MOVE for a, b in zip(points, points[1:])))

    def test_out_of_order_and_late_packets(self):
        points = line((0, 0, 0), (1, 500, 0), (2, 1000, 0))
        self.assertIsNone(tracks.add(points, T + 30, 43.8, 10.9))
        self.assertIsNone(tracks.add(points, T + 130, points[1].lat, points[1].lon))  # ripetuto in ritardo da un digipeater
        self.assertIsNotNone(tracks.add(points, T + 3600, points[1].lat, points[1].lon))  # questo è un ritorno vero

    def test_impossible_jump(self):
        points = line((0, 0, 0), (1, 500, 0), (2, 60000, 0), (3, 900, 0))
        self.assertEqual(3, len(tracks.cleaned(points)))

    def test_there_and_back(self):
        """Un solo pacchetto con la latitudine sbagliata, poi di nuovo lo stesso posto."""
        points = tracks.cleaned(line((0, 0, 0), (4, 9800, 0), (6, 0, 0)))
        self.assertFalse(tracks.mobile(points))
        real = line((0, 0, 0), (20, 9800, 0), (40, 0, 0))  # andata e ritorno credibili
        self.assertEqual(3, len(tracks.cleaned(real)))

    def test_two_distant_devices_are_not_a_vehicle(self):
        self.assertFalse(tracks.mobile(line((0, 0, 0), (1, 90000, 0))))

    def test_thinned_keeps_the_ends(self):
        points = line(*((i, i * 60, 0) for i in range(2000)))
        few = tracks.thinned(points)
        self.assertLessEqual(len(few), tracks.MAX_POINTS)
        self.assertEqual((points[0], points[-1]), (few[0], few[-1]))
        jumping = [Point(T + i * 9999, T + i * 9999, 45 * (-1) ** i, 0) for i in range(1000)]
        self.assertLessEqual(len(tracks.thinned(jumping)), tracks.MAX_POINTS)


class ColorsTest(unittest.TestCase):
    """Due percorsi vicini si devono distinguere; lontani possono avere lo stesso colore."""
    def road(self, north, east=0):
        return line(*((i, north + i * 300, east) for i in range(20)))

    def test_neighbours_differ(self):
        colors = tracks.paint({f"N{i}CALL-9": self.road(0, i * 200) for i in range(8)}, {})
        self.assertEqual(8, len(set(colors.values())))
        self.assertEqual(3, len({c for s, c in tracks.paint({f"N{i}CALL-9": self.road(0, i * 200) for i in range(3)}, {}).items()}))
        few = list(tracks.paint({f"N{i}CALL-9": self.road(0, i * 200) for i in range(3)}, {}).values())
        self.assertLess(max(tracks.ALIKE[a, b] for a in few for b in few if a != b), 0.2)  # se sono pochi, ben diversi

    def test_crossing_between_two_far_points(self):
        a, b = line((0, 0, -9000), (10, 0, 9000)), line((0, -9000, 0), (10, 9000, 0))  # si incrociano dove nessuno dei due ha un punto
        self.assertGreaterEqual(tracks._near(tracks._places(a), tracks._places(b)), 1)

    def test_colors_stay_until_they_clash(self):
        roads = {"N1CALL-9": self.road(0), "N2CALL-9": self.road(0, 60000)}
        same = {"N1CALL-9": tracks.COLORS[4], "N2CALL-9": tracks.COLORS[4]}
        self.assertEqual(same, tracks.paint(roads, same))
        roads["N2CALL-9"] = self.road(0, 300)
        after = tracks.paint(roads, same)
        self.assertEqual(tracks.COLORS[4], after["N1CALL-9"])
        self.assertNotEqual(tracks.COLORS[4], after["N2CALL-9"])
        self.assertEqual(after, tracks.paint(roads, after))

    def test_more_stations_than_colors(self):
        roads = {f"N{i}CALL-9": self.road(0, i * 100) for i in range(30)}
        colors = tracks.paint(roads, {})
        self.assertEqual(set(tracks.COLORS), set(colors.values()))
        self.assertEqual(colors, tracks.paint(roads, colors))


class HubTest(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.boards = [{"id": "a", "driver": "simulator"}, {"id": "net", "driver": "simulator"}]
        self.hub = Hub(self.boards, self.store)
        self.now = time.time()

    def hear(self, call, minutes_ago, km, internet=False, hub=None, lat=True):
        (hub or self.hub).boards["net" if internet else "a"].node(Node("net" if internet else "a", call, last_seen=self.now - minutes_ago * 60,
                                                                       lat=43.7 + km / 111.195 if lat else None, lon=10.9 if lat else None, internet=internet))

    def calls(self, seconds=3600, internet=False, hub=None):
        return (hub or self.hub).track_state(seconds, internet)["tracks"]

    def test_only_who_moves(self):
        for i in range(4):
            self.hear("N0CALL-9", 20 - i, i)
            self.hear("N0CALL-1", 20 - i, 0)
        self.assertEqual(["N0CALL-9"], list(self.calls()))
        self.assertEqual({}, self.calls(600))

    def test_message_without_position_is_not_a_position(self):
        self.hear("N0CALL-9", 20, 0)
        self.hear("N0CALL-9", 19, 1)
        self.hear("N0CALL-9", 1, 0, lat=False)
        self.assertEqual(round(self.now - 19 * 60), self.calls()["N0CALL-9"][-1][1])

    def test_internet_never_on_radio_maps(self):
        self.hear("N0CALL-9", 20, 0)
        self.hear("N0CALL-9", 18, 1, internet=True)
        self.assertEqual({}, self.calls())
        self.assertEqual(2, len(self.calls(internet=True)["N0CALL-9"]))

    def test_after_a_restart(self):
        self.hub.change_event("open", name="Prova", calls="N1CALL")
        for i in range(3):
            self.hear("N0CALL-9", 20 - i, i)
            self.hear("N0CALL-8", 20 - i, i, internet=True)  # non è dell'evento: solo in memoria
            self.hear("N1CALL-9", 20 - i, i, internet=True)
        self.hear("N0CALL-9", 5, 2)
        again = Hub(self.boards, self.store)
        self.assertEqual({"N0CALL-9", "N0CALL-8", "N1CALL-9"}, set(self.calls(internet=True)))
        self.assertEqual({"N0CALL-9", "N1CALL-9"}, set(self.calls(internet=True, hub=again)))
        self.assertEqual(self.calls(), self.calls(hub=again))

    def test_from_the_event_log_the_first_time(self):
        self.store._db.execute("DROP TABLE tracks")
        for i, network in enumerate(("DMR", "DMR", "APRS-IS (Internet)")):
            self.store.event_position(1, "N0CALL-9", self.now - 1000 + i * 60, 43.7 + i / 100, 10.9, network)
        self.store._db.execute("CREATE TABLE tracks (station TEXT, internet INTEGER, ts REAL, until REAL, lat REAL, lon REAL, PRIMARY KEY (station, internet, ts))")
        self.store._tracks_new = True
        hub = Hub(self.boards, self.store)
        self.assertEqual(2, len(self.calls(hub=hub)["N0CALL-9"]))
        self.assertEqual(3, len(self.calls(internet=True, hub=hub)["N0CALL-9"]))
        self.assertEqual([], self.store.old_positions(0))
        self.assertEqual(self.calls(hub=hub), self.calls(hub=Hub(self.boards, self.store)))

    def test_memory_is_freed_but_not_the_archive(self):
        self.hear("N0CALL-9", 0, 0)
        self.hub.tracks.prune(self.now + 8 * 86400)
        self.assertEqual({}, self.hub.tracks.points)
        self.assertEqual(1, len(self.store.track_points(0)))

    def book(self, day=None):
        import io, zipfile
        from xml.etree import ElementTree
        data = zipfile.ZipFile(io.BytesIO(self.hub.report(self.hub.event.id, day)[1]))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        return [[{c.get("r")[0]: "".join(c.itertext()) for c in row} for row in ElementTree.fromstring(data.read(f"xl/worksheets/sheet{i}.xml")).iter(ns + "row")][1:] for i in (2, 8, 9)]

    def test_report(self):
        self.hub.change_event("open", name="Prova", calls="N0CALL N1CALL")
        self.hub.event.opened = self.now - 7200
        for call, minutes, km in (("N0CALL-9", 130, 50), ("N0CALL-9", 110, 0), ("N0CALL-9", 105, 2), ("N0CALL-9", 95, 2), ("N0CALL-9", 40, 5), ("N0CALL-9", 39, 90),
                                  ("N0CALL-7", 100, 0), ("N0CALL-7", 90, 1), ("N1CALL-1", 100, 0), ("N1CALL-1", 90, 0)):
            self.hear(call, minutes, km)
        people, days, trail = self.book()
        self.assertEqual([("N0CALL", "5", "N0CALL-9"), ("N1CALL", None, None)], [(p["A"], p.get("K") and p["K"].removesuffix(".0"), p.get("L")) for p in people])
        self.assertAlmostEqual(6, sum(float(d["D"]) for d in days), places=1)
        self.assertAlmostEqual(3, sum(float(d.get("E", 0)) for d in days), places=1)  # 55 minuti di silenzio
        car = [r for r in trail if r["A"] == "N0CALL-9"]
        self.assertEqual(["0", "10", "0", "0"], [r["E"] for r in car])
        self.assertEqual("24", car[1]["J"])
        self.assertIn("mezz'ora", car[2]["L"])
        self.assertIn("impossibile", car[3]["L"])
        self.assertEqual({None}, {r.get("K") for r in car} | {d.get(c) for d in days for c in "FGH"})  # solo radio DMR
        self.assertEqual({"N0CALL-9", "N0CALL-7"}, {r["A"] for r in trail})

    def test_every_track_has_a_color_the_same_for_all(self):
        for call in ("N0CALL-9", "N1CALL-9"):
            for minutes, km in ((30, 0), (20, 2), (10, 4)):
                self.hear(call, minutes, km)
        first = self.hub.track_state(3600, False)
        self.assertEqual({"N0CALL-9", "N1CALL-9"}, set(first["tracks"]))
        self.assertEqual(set(first["tracks"]), set(first["colors"]))
        self.assertEqual(2, len(set(first["colors"].values())))
        self.assertEqual(first["colors"], self.hub.track_state(3600, False)["colors"])
        self.assertEqual(first["colors"], self.hub.track_state(86400, False)["colors"])

    def test_dmr_radio_by_car_on_foot_and_still(self):
        """In auto, controllo a piedi, sosta a cavallo della mezzanotte, di nuovo in auto. Le giornate sommate danno il registro generale."""
        first = datetime(2026, 1, 10, tzinfo=self.hub.zone)
        self.hub.change_event("open", name="Prova", calls="DMR9001")
        event, start = self.hub.event, first.timestamp() + 23 * 3600
        event.opened = start - 3600
        walk = [(10 + i * 4, 7.5 + i * .07) for i in range(1, 6)]
        for minute, km in [*((i * 2, i * 1.5) for i in range(6)), *walk, (45, 7.85), (75, 7.85), (90, 7.85), (92, 9.35), (94, 10.85)]:
            self.store.event_position(event.id, "DMR9001", start + minute * 60, 43.7 + km / 111.195, 10.9, "DMR")
        _, total, trail = self.book()
        self.assertEqual(["in auto"] * 5 + ["a piedi"] * 4 + ["a piedi, poi ferma"] + ["in auto"] * 2, [r.get("K") for r in trail[1:]])
        self.assertEqual([("7.5", "0.3", "30"), ("3.0", "0.0", "30")], [(d["F"], d["G"], d["H"]) for d in total])
        for number, row in enumerate(total):
            day = self.book((first + timedelta(days=number)).date())[1][0]
            self.assertEqual([row[c] for c in "ADFG"], [day[c] for c in "ADFG"])
            self.assertEqual(("15", "30")[number], day["H"])  # la prima giornata finisce con l'ultima posizione prima di mezzanotte

    def test_operators_of_that_day(self):
        self.hub.change_event("open", name="Prova", calls="N0CALL N1CALL")
        event, days = self.hub.event, [datetime(2026, 1, d, tzinfo=self.hub.zone) for d in (10, 11, 12)]
        event.opened = days[0].timestamp() + 8 * 3600
        self.hub.clock.state = lambda: {"ok": True}
        with self.store._lock:
            self.store._db.execute("DELETE FROM event_steps")
            for day, hour, action, calls in ((0, 8, "open", "N0CALL N1CALL"), (0, 9, "device", "N0CALL-9"), (0, 10, "remove", "N1CALL"), (0, 11, "add", "N1CALL"),
                                             (1, 7, "add", "DMR9001 N2CALL"), (1, 9, "device_new", "N0CALL"), (1, 10, "block", "N3CALL"),
                                             (1, 18, "remove", "DMR9001"), (1, 18, "remove", "N1CALL"), (2, 8, "remove", "N0CALL")):
                self.store._db.execute("INSERT INTO event_steps (event_id, ts, action, calls) VALUES (?, ?, ?, ?)", (event.id, days[day].timestamp() + hour * 3600, action, calls))
        event.change("remove", "N0CALL N1CALL")
        event.change("add", "N2CALL")
        event.change("block", "N3CALL")
        seen = [[(p["A"], p["B"], p.get("C")) for p in self.book(d.date())[0]] for d in days]
        self.assertEqual([("N0CALL", "operatore", "N0CALL-9"), ("N1CALL", "operatore", "tutti")], seen[0])
        self.assertEqual([("N0CALL", "operatore", "tutti"), ("N2CALL", "operatore", "tutti"), ("DMR9001", "radio DMR GRUPPO 1 (tolta alle 18:00)", "tutti"),
                          ("N1CALL", "operatore tolto alle 18:00", "tutti"), ("N3CALL", "bloccato", None)], seen[1])
        self.assertEqual([("N2CALL", "operatore", "tutti"), ("N0CALL", "operatore tolto alle 08:00", "tutti"), ("N3CALL", "bloccato", None)], seen[2])
        self.assertEqual({"N2CALL", "N0CALL", "N1CALL", "DMR9001", "N3CALL"}, {p["A"] for p in self.book()[0]})  # quello generale ha tutti

    def test_days_add_up_across_midnight(self):
        from datetime import datetime, timedelta
        zone = self.hub.zone
        midnight = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        self.hub.change_event("open", name="Prova", calls="N0CALL")
        self.hub.event.opened = midnight - 7200
        self.hub.event.closed = None
        for i in range(8):
            self.store.event_position(self.hub.event.id, "N0CALL-9", midnight - 1900 + i * 600, 43.7 + i / 111.195, 10.9, "DMR")
        with unittest.mock.patch("lora_commander.report.time.time", return_value=midnight + 9000):
            total = {d["A"]: d["D"] for d in self.book()[1]}
            today = datetime.fromtimestamp(midnight, zone).date()
            single = [self.book(d)[1] for d in (today - timedelta(days=1), today)]
        self.assertEqual(["3", "4"], [v.removesuffix(".0") for v in total.values()])
        self.assertEqual([[(k, v)] for k, v in total.items()], [[(d["A"], d["D"]) for d in rows] for rows in single])


if __name__ == "__main__":
    unittest.main()
