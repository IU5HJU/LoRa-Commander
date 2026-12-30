import time
import unittest

from lora_commander import tracks
from lora_commander.hub import Hub
from lora_commander.model import Node
from lora_commander.roles import moves, role
from lora_commander.storage import Store

T = 1_800_000_000.0


def path(*places):
    """(minuti, metri a nord) -> soste"""
    points = []
    for minute, north in places:
        tracks.add(points, T + minute * 60, 43.7 + north / 111195, 10.9)
    return points


class RoleTest(unittest.TestCase):
    def kind(self, station, *places):
        return role(station, path(*places))[0]

    def test_speed(self):
        self.assertEqual("vehicle", self.kind("N0CALL-5", (0, 0), (5, 2000), (10, 4000)))
        self.assertEqual("foot", self.kind("N0CALL-5", *((i * 5, i * 330) for i in range(6))))  # 4 km/h
        self.assertEqual("vehicle", self.kind("N0CALL-5", (0, 0), (180, 40000), (185, 40010), (190, 40100)))  # anche dopo un silenzio: di meno non può essere andata
        self.assertEqual("", self.kind("N0CALL-5", (0, 0), (180, 4000), (181, 4000)))  # a piedi o su un mezzo che si è fermato?

    def test_still_with_noise(self):
        noisy = [(i * 10, (0, 60, -55, 20, 70)[i % 5]) for i in range(12)]
        self.assertEqual("", self.kind("N0CALL-5", *noisy[:4]))  # è presto
        self.assertEqual("fixed", self.kind("N0CALL-5", *noisy))
        self.assertEqual("fixed", self.kind("N0CALL-5", *noisy, (111, 9000)))  # un pacchetto rovinato
        self.assertEqual("fixed", self.kind("N0CALL-5", *noisy, (111, 400)))
        self.assertEqual("fixed", self.kind("N0CALL-5", *noisy, (111, 9000), (112, 0)))
        self.assertEqual("vehicle", self.kind("N0CALL-5", *noisy, (113, 1500), (115, 3000)))  # è partita davvero

    def test_ssid(self):
        for call, expected in (("N0CALL-9", "vehicle"), ("N0CALL-8", "vehicle"), ("N0CALL-7", "foot"), ("N0CALL", ""), ("N0CALL-1", ""), ("N0CALL-5", ""),
                               ("N0CALL-10", ""), ("N0CALL-11", ""), ("N0CALL-12", ""), ("N0CALL-14", ""), ("N0CALL-DMR9001", ""), ("DMR9001", "")):
            self.assertEqual(expected, self.kind(call, (0, 0)), call)
        still, drive = ((0, 0), (90, 0)), ((0, 0), (5, 3000), (10, 6000))
        self.assertEqual("vehicle", self.kind("N0CALL-9", *still))  # un mezzo parcheggiato
        self.assertEqual("fixed", self.kind("N0CALL-7", *still))
        for call in ("N0CALL-7", "N0CALL-11", "N0CALL-1", "N0CALL"):
            self.assertEqual("vehicle", self.kind(call, *drive), call)

    def test_got_off(self):
        drive = [(i * 2, i * 1500) for i in range(6)]
        walk = [(10 + i * 5, 7500 + i * 300) for i in range(1, 9)]
        self.assertEqual("vehicle", self.kind("N0CALL-5", *drive, (100, 7500)))  # parcheggiato resta un mezzo
        self.assertEqual("vehicle", self.kind("N0CALL-5", *drive, *walk[:3]))  # potrebbe essere una coda
        self.assertEqual("foot", self.kind("N0CALL-5", *drive, *walk))
        self.assertEqual("vehicle", self.kind("N0CALL-9", *drive, *walk))

    def test_dmr_radio_is_how_it_moves_now(self):
        """Una portatile: in auto, poi si scende e si fa il controllo a piedi, poi si riparte."""
        drive = [(i * 2, i * 1500) for i in range(6)]
        walk = [(10 + i * 4, 7500 + i * 70) for i in range(1, 6)]
        stop = [(m, 7855) for m in (35, 40, 45)]
        for name in ("DMR9001", "DMR9001G2", "N0CALL-DMR9001"):
            self.assertEqual("vehicle", self.kind(name, *drive), name)
            self.assertEqual("vehicle", self.kind(name, *drive, *walk[:2]), name)  # è presto
            self.assertEqual("foot", self.kind(name, *drive, *walk), name)
            self.assertEqual("still", self.kind(name, *drive, *walk, *stop), name)
            self.assertEqual("vehicle", self.kind(name, *drive, *walk, *stop, (47, 9500)), name)  # riparte: basta una posizione
        self.assertIn("prima a piedi", role("DMR9001", path(*drive, *walk, *stop))[1])
        self.assertIn("prima in auto", role("DMR9001", path(*drive, (12, 7520), (25, 7510)))[1])
        self.assertEqual(["", *["vehicle"] * 5, *["foot"] * 5], moves(path(*drive, *walk)))

    def test_dmr_radio_wrong_position(self):
        noisy = [(i * 10, (0, 60, -55, 20, 70)[i % 5]) for i in range(12)]
        for wrong in ([(111, 10000)], [(111, 3000), (115, 0), (160, 10000)], [(111, 400)]):
            self.assertEqual("fixed", self.kind("DMR9001", *noisy, *wrong), wrong)
        self.assertEqual("", self.kind("DMR9001", (0, 0), (180, 4000), (181, 4000)))
        self.assertEqual("still", self.kind("DMR9001", (0, 0), (2, 1500), (4, 3000), (6, 3000), (30, 3000), (31, 13000)))

    def test_wrong_clock(self):
        self.assertNotIn("km/h", role("N0CALL-9", path((0, 0), (0.1, 600), (0.2, 1200)))[1])

    def test_page(self):
        """Sulle mappe solo radio il ruolo viene solo da ciò che si è sentito via radio."""
        hub, now = Hub([{"id": "a", "name": "A", "driver": "simulator"}], Store()), time.time()
        for minutes, km in ((30, 0), (25, 3), (20, 6)):
            hub.boards["a"].node(Node("a", "N1CALL-5", last_seen=now - minutes * 60, lat=43.7 + km / 111.195, lon=10.9, internet=minutes != 20))
        see = lambda internet: {(n["internet"], n["role"]) for n in hub.snapshot(internet=internet)["nodes"]}
        self.assertEqual({(False, "")}, see(False))
        self.assertEqual({(False, "vehicle"), (True, "vehicle")}, see(True))
