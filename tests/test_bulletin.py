"""Formato dei bollettini: niente radio, i pacchetti passano per un vero pacchetto AX.25."""
import random
import unittest

from lora_commander import aprs
from lora_commander.bulletin import SIZE, Bridge, Central, Invalid, check_key, pack, read, river_records
from lora_commander.quakes import Quake
from lora_commander.rivers import River

KEY, NOW = "chiave-di-prova-0123", 1_800_000_000.0


def river(n, level=1.0, first=3.0, second=5.0, ts=NOW - 600, change=0.02):
    return River(f"TOS0{n:07d}", "Arno", f"Ponte {n}", ts, level, first, second, None, change, None, None)


class BulletinTest(unittest.TestCase):
    def setUp(self):
        self.bridge, self.central = Bridge("N0PNT-1", KEY), Central("N0CEN-1", KEY)

    def send(self, packets, lost=lambda i: False):
        for i, info in enumerate(packets):
            if not lost(i):
                frame = aprs.parse_frame(aprs.build_frame("N0PNT-1", "APZTST", [], info))
                self.central.receive(frame.info, frame.source)

    def test_everything_arrives(self):
        rivers = [river(1004005, 0.23), river(2, 5.5, change=0.4), river(3, -0.12, None, None, NOW - 7800, None), river(4, 3.0)]
        rivers.append(River("PIS1", "Serchio", "Altro", NOW - 600, 2.5, 9.0, None, None, -0.1, None, None))
        packets = self.bridge.compose(NOW, rivers, [("n1op-9", 43.72833, 10.89783, NOW - 300)], [Quake(NOW - 3600, 3.4, 9.6, "2 km N Città (PI)", 43.7, 10.9), Quake(NOW - 60, 2.0)])
        self.send(packets)
        c = self.central
        self.assertEqual(c.rivers["TOS01004005"], {"ts": NOW - 600, "level": 0.23, "state": "below", "change1": 0.02})
        self.assertEqual({k: (r["level"], r["state"], r["change1"]) for k, r in c.rivers.items()}, {"TOS01004005": (0.23, "below", 0.02), "TOS00000002": (5.5, "second", 0.4),
                         "TOS00000003": (-0.12, "", None), "TOS00000004": (3.0, "first", 0.02), "PIS1": (2.5, "below", -0.1)})
        self.assertEqual(c.rivers["TOS00000003"]["ts"], NOW - 7800)
        self.assertEqual({k: (v["first"], v["second"]) for k, v in c.limits.items()}, {"TOS01004005": (3, 5), "TOS00000002": (3, 5), "TOS00000004": (3, 5), "PIS1": (9, None)})
        op = c.operators["N1OP-9"]
        self.assertEqual((op["ts"], round(op["lat"], 4), round(op["lon"], 4)), (NOW - 300, 43.7283, 10.8978))
        self.assertEqual([(q["mag"], q["depth"], q["place"], q["ts"]) for q in c.quakes.values()], [(3.4, 10, "2 km N Citta (PI)", NOW - 3600)])
        self.assertEqual((dict(c.refused), c.missing()), ({}, {}))
        for info in packets:
            self.assertTrue(len(info) <= SIZE and info.decode("ascii").isprintable())

    def test_urgent_first_and_twice(self):
        packets = self.bridge.compose(NOW, [river(n) for n in range(10, 80)] + [river(7, 6.0), river(8, 3.5)])
        self.assertIn(b"*10 7#600+2 8!350+2 ", packets[0])
        self.assertEqual(packets[-1], packets[0])

    def test_only_changes_then_everything(self):
        rivers = [river(n) for n in range(100)]
        whole = len(self.bridge.compose(NOW, rivers))
        rivers[5] = river(5, 1.4, ts=NOW)
        second = self.bridge.compose(NOW + 900, rivers)
        self.assertEqual((len(second), second[0].count(b"140")), (1, 1))
        self.assertEqual(self.central.receive(second[0], "N0PNT-1"), True)
        self.assertEqual(len(self.bridge.compose(NOW + 3600, rivers)), whole)
        self.assertEqual(self.bridge.compose(NOW + 4500, rivers), [])

    def test_forged(self):
        good = self.bridge.compose(NOW, [river(1)])[0]
        for bad in (good.replace(b"100", b"900"), good[:-1] + bytes([good[-1] ^ 1]), Bridge("N0PNT-1", "un'altra chiave lunga").compose(NOW, [river(1)])[0]):
            self.assertFalse(self.central.receive(bad, "N0PNT-1"))
        self.assertFalse(self.central.receive(good, "N0BAD-1"))  # la firma vale solo con il nominativo del ponte
        self.assertEqual((self.central.rivers, self.central.refused["firma sbagliata"]), ({}, 4))
        self.assertFalse(self.central.receive(b"!4343.68N/01053.87E>APRS normale", "N0PNT-1"))
        self.assertEqual(sum(self.central.refused.values()), 4)
        self.assertRaises(ValueError, check_key, "corta")

    def test_replayed_old_packet_changes_nothing(self):
        old = self.bridge.compose(NOW, [river(1, 1.0)])
        self.send(self.bridge.compose(NOW + 900, [river(1, 5.5, ts=NOW + 600)]))
        self.send(old)  # registrato e ritrasmesso
        self.assertEqual(self.central.rivers["TOS00000001"]["level"], 5.5)

    def test_signed_nonsense_is_refused_whole(self):
        info = pack("F", NOW, ["1.100", "boh"], "N0PNT-1", check_key(KEY), "*0")[0]
        self.assertFalse(self.central.receive(info, "N0PNT-1"))
        self.assertEqual(self.central.rivers, {})
        self.assertTrue(self.central.receive(pack("Z", NOW, ["novità"[:5]], "N0PNT-1", check_key(KEY))[0], "N0PNT-1"))  # tipo futuro
        self.assertRaises(Invalid, read, b"\xff\xfe", "N0PNT-1", check_key(KEY))

    def test_group_radios_have_their_own_records(self):
        packets = self.bridge.compose(NOW, (), [(c, 43.0, 10.0, NOW) for c in ("DMR1234", "DMR77G2", "N1OP-DMR77", "N1OP-DMR77G2", "N1OP-7")])
        self.assertEqual(len(packets), 1)
        self.assertNotIn(b"DMR", packets[0])
        self.assertIn(b"N1OP-7/", packets[0])
        self.send(self.bridge.compose(NOW + 60, dmr=[("DMR9001", 43.7, 10.9, NOW, NOW - 40, "Alfa", "GRUPPO 1"), ("N1OP-DMR9002G2", 43.7, 10.9, NOW, NOW, "N1OP", "GRUPPO 2"), ("DMR12345678", None, None, 0, 0, "", "GRUPPO 1")]))
        found = {c: (r["ts"], r["located"], r["lat"], r["name"], r["group"]) for c, r in self.central.radios.items()}
        self.assertEqual(found, {"DMR9001": (NOW, NOW - 40, 43.7, "Alfa", "GRUPPO 1"), "N1OP-DMR9002G2": (NOW, NOW, 43.7, "N1OP", "GRUPPO 2"), "DMR12345678": (0, None, None, "", "GRUPPO 1")})

    def test_asking_for_lost_packets(self):
        packets = self.bridge.compose(NOW, [river(n) for n in range(1000, 1150)])
        self.send(packets, lambda i: i in (1, 3, 9))
        self.assertLess(len(self.central.rivers), 150)
        request = self.central.ask(NOW + 60)
        self.assertEqual(len(request), 1)
        self.send(self.bridge.again(request[0], "N0CEN-1"))
        self.assertEqual((len(self.central.rivers), len(self.central.limits), self.central.missing(), self.central.ask(NOW)), (150, 150, {}, []))
        with self.assertRaises(Invalid):  # solo chi ha la chiave può farlo trasmettere
            self.bridge.again(request[0], "N0BAD-1")

    def test_random_losses_never_give_wrong_data(self):
        rivers = [river(n, n / 100) for n in range(200)]
        for seed in range(20):
            chance, self.central = random.Random(seed), Central("N0CEN-1", KEY)
            self.send(Bridge("N0PNT-1", KEY).compose(NOW, rivers), lambda i: chance.random() < .5)
            self.assertTrue(all(r["level"] == int(code[4:]) / 100 for code, r in self.central.rivers.items()))

    def test_same_minute_same_measure(self):
        """L'età è in minuti interi: la stessa misura deve avere sempre la stessa ora, in qualunque secondo parta il bollettino."""
        for second in range(0, 61, 7):
            central = Central("N0CEN-1", KEY)
            for info in Bridge("N0PNT-1", KEY).compose(NOW + second, [river(1)]):
                self.assertTrue(central.receive(info, "N0PNT-1"))
            self.assertEqual(central.rivers["TOS00000001"]["ts"], NOW - 600)

    def test_newline_added_by_the_modem(self):
        info = self.bridge.compose(NOW, [river(1)])[0]
        self.assertTrue(self.central.receive(info + b"\r\n", "N0PNT-1"))

    def test_threshold_is_told_at_once(self):
        self.bridge.compose(NOW, [river(1), river(2, 3.5)])
        self.assertFalse(self.bridge.raised([river(1, 2.9), river(2, 3.6)]))
        self.assertTrue(self.bridge.raised([river(1, 3.1), river(2, 3.5)]))
        self.assertTrue(self.bridge.raised([river(1), river(2, 5.1)]))  # dalla prima alla seconda
        self.bridge.compose(NOW + 60, [river(1), river(2, 5.1)])
        self.assertFalse(self.bridge.raised([river(1), river(2, 5.2)]))

    def test_real_time(self):
        rivers, people = [river(n) for n in range(200)], [("N1OP-9", 43.7, 10.9, NOW - 5)]
        stream = lambda now: self.bridge.stream(now, rivers, people, [Quake(NOW - 3600, 3.0, lat=43.0, lon=11.0)], most=6)
        full = 0
        for turn in range(8):  # in pochi giri passa tutto, anche se nessuno chiede niente
            packets = stream(NOW + 10 * turn)
            self.assertLessEqual(len(packets), 6)
            full += sum(map(len, packets))
            self.send(packets)
        self.assertGreater(full / (8 * 6 * SIZE), .8)  # pacchetti pieni
        self.assertEqual([len(x) for x in (self.central.rivers, self.central.limits, self.central.operators, self.central.quakes)], [200, 200, 1, 1])
        rivers[150], people[0] = river(150, 5.2, ts=NOW + 60), ("N1OP-9", 43.8, 10.9, NOW + 80)
        packets = stream(NOW + 90)
        self.assertIn(b"#520", packets[0])  # le novità passano davanti a tutto
        self.assertIn(b"{{1O", packets[1])
        again = [turn for turn in range(1, 14) if any(b"#520" in p for p in stream(NOW + 90 + 10 * turn))]
        self.assertLessEqual(again[0], 6)  # una superata torna entro il minuto
        self.assertEqual(self.bridge.stream(NOW, []), [])

    def test_no_measure(self):
        self.assertEqual(river_records([river(1, None)], NOW)[1], [])
        self.assertEqual(self.bridge.compose(NOW), [])


if __name__ == "__main__":
    unittest.main()
