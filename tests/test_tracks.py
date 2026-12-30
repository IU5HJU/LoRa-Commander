import time
import unittest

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


if __name__ == "__main__":
    unittest.main()
