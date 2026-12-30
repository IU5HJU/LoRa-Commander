"""Il riassunto in fondo ai bollettini: si rimanda solo ciò che all'altro manca. Niente radio."""
import json
import random
import unittest
from types import SimpleNamespace

from lora_commander.bulletin import Bridge, Central, Sheet
from lora_commander.rivers import River

KEY, NOW = "chiave-di-prova-0123", 1_800_000_000.0
A, B = "N0PNT-1", "N0CEN-1"


def river(n, level=1.0, ts=NOW - 600, change=0.0):
    return River(f"TOS0{n:07d}", "Arno", f"Ponte {n}", ts, level, 3.0, 5.0, None, change, None, None)


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.a, self.b = (Bridge(A, KEY), Central(A, KEY)), (Bridge(B, KEY), Central(B, KEY))
        self.rivers = [river(n, round(1 + n / 100, 2), NOW - (600 if n % 2 else 1200)) for n in range(190)]
        self.messages = [SimpleNamespace(ts=NOW - 60 * n, sender="N1OP-9", recipient="", text=f"Messaggio {n}") for n in range(20)]

    def data(self):
        return {"rivers": self.rivers, "messages": self.messages}

    def turn(self, now, who="a", data=None, lost=lambda i: False):
        """Un bollettino intero da una parte all'altra. Quanti pacchetti di dati, e quante voci chi riceve scopre che mancano all'altro."""
        (bridge, own), (other, central), call = (self.a, self.b, A) if who == "a" else (self.b, self.a, B)
        data = data if data is not None else self.data() if who == "a" else {}
        packets = bridge.compose(now, **data)
        summary = bridge.tell(now, own.summary(), data.get("rivers", ()))
        self.assertEqual(len(set(summary)), 1)
        missing = 0
        for i, info in enumerate(packets + summary):
            if not lost(i):
                self.assertTrue(central.receive(info, call, now))
        if central.answer:
            missing, central.answer = other.heard(central.answer, now), None
        return len(packets), missing

    def same(self):
        c = self.b[1]
        wrong = [(r.code, c.rivers.get(r.code), r) for r in self.rivers if tuple((c.rivers.get(r.code) or {}).get(x) for x in ("ts", "level", "change1")) != (r.ts, r.level, r.change1)]
        self.assertEqual((wrong[:3], len(wrong)), ([], 0))
        self.assertEqual(({m["text"] for m in c.messages.values()}, len(c.limits)), ({m.text for m in self.messages}, 190))

    def later(self, seconds, change=()):
        """Misure nuove per tutti: solo alcune con un livello diverso."""
        self.rivers = [river(n, round(r.level + (0.07 if n in change else 0), 2), r.ts + seconds, 0.07 if n in change else 0.0) for n, r in enumerate(self.rivers)]

    def test_only_the_differences_for_a_whole_day(self):
        whole = self.turn(NOW + .7)[0]
        self.assertGreater(whole, 20)
        self.assertEqual(self.turn(NOW + 20, "b"), (0, 0))
        self.assertEqual(self.turn(NOW + 40)[0], 0)
        for turn in range(1, 40):  # dieci ore: l'invio completo di ogni ora non serve più
            self.later(900, change=[turn])
            packets, _ = self.turn(NOW + 900 * turn)
            self.assertLessEqual(packets, 2)
            self.same()  # e i fiumi fermi hanno l'ora della misura nuova
            self.assertEqual(self.turn(NOW + 900 * turn + 20, "b"), (0, 0))

    def test_without_an_answer_everything_every_hour(self):
        whole = self.turn(NOW)[0]
        self.assertLess(self.turn(NOW + 900)[0], 2)
        self.assertEqual(self.turn(NOW + 3600)[0], whole)

    def test_only_what_was_lost(self):
        for seed in range(12):
            chance = random.Random(seed)
            self.setUp()
            lost = lambda i: chance.random() < .4
            sent = [self.turn(NOW, lost=lost)[0]]
            for turn in range(1, 25):
                now = NOW + 100 * turn
                _, missing = self.turn(now, "b", lost=lambda i: chance.random() < .2)
                self.later(0)
                sent.append(self.turn(now + 50, lost=lost)[0])
                for r in self.rivers:  # mai un dato sbagliato, qualunque cosa si perda
                    known = self.b[1].rivers.get(r.code)
                    self.assertTrue(known is None or (known["level"], known["ts"]) == (r.level, r.ts))
            self.same()
            self.assertLess(sum(sent), sent[0] * 3.5)

    def test_a_whole_bulletin_lost(self):
        self.turn(NOW)
        self.turn(NOW + 20, "b")
        self.later(900, change=[3, 4])
        self.turn(NOW + 900, lost=lambda i: True)  # l'altro non sa nemmeno che c'è stato
        self.assertEqual(self.turn(NOW + 920, "b")[1], 2)
        self.assertEqual(self.turn(NOW + 930)[0], 1)
        self.same()

    def test_still_radios(self):
        """Quelle dell'evento, anche abbinate a un operatore, in ogni bollettino; le altre ferme ogni mezz'ora."""
        sheet = Sheet(1, NOW, "Piena", {"N1OP": [], "DMR9001": []}, [])
        radios = [(call, 43.7, 10.9, NOW - 9000, NOW - 9000, "", "") for call in ("DMR9001", "N1OP-DMR9002", "DMR9003")]
        for turn in range(12):
            now = NOW + 900 * turn
            before = self.b[1].radios.get("DMR9003", {}).get("listed", 0)
            self.turn(now, data={"event": [sheet], "dmr": radios})
            heard = {c: r["listed"] for c, r in self.b[1].radios.items()}
            self.assertEqual((heard["DMR9001"], heard["N1OP-DMR9002"]), (int(now), int(now)))
            self.assertLessEqual(now - heard["DMR9003"], 1800)
            self.assertEqual(heard["DMR9003"] != before, turn % 2 == 0)
            self.turn(now + 400, "b")

    def test_new_archive(self):
        whole = self.turn(NOW)[0]
        self.turn(NOW + 20, "b", {"messages": [SimpleNamespace(ts=NOW, sender="N2OP-9", recipient="", text="Da qui")]})
        self.a[0].known(NOW + 30, messages=[SimpleNamespace(ts=NOW, sender="N2OP-9", recipient="", text="Da qui")])
        self.b = Bridge(B, KEY), Central(B, KEY)
        self.assertGreater(self.turn(NOW + 60, "b")[1], 0)
        self.messages.append(SimpleNamespace(ts=NOW, sender="N2OP-9", recipient="", text="Da qui"))
        self.assertGreaterEqual(self.turn(NOW + 70)[0], whole)
        self.same()  # anche ciò che aveva detto lui

    def test_back_to_an_older_copy(self):
        self.turn(NOW)
        self.turn(NOW + 20, "b")
        saved = json.dumps(self.b[1].saved())
        self.later(900, change=[3])
        self.turn(NOW + 900)
        self.turn(NOW + 920, "b")
        self.b = Bridge(B, KEY), Central(B, KEY)
        self.b[1].load(json.loads(saved))
        self.assertEqual(self.turn(NOW + 960, "b")[1], 1)
        self.assertEqual(self.turn(NOW + 970)[0], 1)
        self.same()

    def test_restart_of_who_sends(self):
        whole = self.turn(NOW)[0]
        self.turn(NOW + 20, "b")
        saved = json.loads(json.dumps(self.a[0].saved()))
        for wait, most in ((900, 2), (8 * 3600, 2)):  # anche dopo otto ore spento
            bridge = Bridge(A, KEY)
            bridge.load(saved)
            bridge.restart(NOW + wait)
            self.a = bridge, self.a[1]
            self.assertLessEqual(self.turn(NOW + wait)[0], most)
        self.assertGreaterEqual(self.turn(NOW + wait + 1100)[0], whole)  # nessuno ha risposto: tutto
        new = Bridge(A, KEY)
        new.restart(NOW)
        self.assertEqual(len(new.compose(NOW, **self.data())), whole)

    def test_silent_for_hours(self):
        """L'altro è stato spento e chi manda ha continuato: quando torna non riceve di nuovo ciò che aveva."""
        self.turn(NOW)
        self.turn(NOW + 20, "b")
        for turn in range(1, 13):
            self.later(900)
            self.turn(NOW + 900 * turn, lost=lambda i: True)
        self.assertEqual(self.turn(NOW + 10900, "b")[1], 0)
        self.assertEqual(self.turn(NOW + 10910)[0], 0)
        self.same()

    def test_rivers_are_not_what_we_think(self):
        """Se i dati di chi riceve non sono quelli, l'ora non si tocca e si rimanda tutto, una volta sola."""
        self.turn(NOW)
        self.turn(NOW + 20, "b")
        code = self.rivers[7].code
        self.b[1].rivers[code]["level"] = 9.0
        old = self.b[1].rivers[code]["ts"]
        self.later(900)
        self.turn(NOW + 900)
        self.assertEqual((self.b[1].rivers[code]["ts"], self.b[1].doubt), (old, True))
        self.assertGreater(self.turn(NOW + 920, "b")[1], 100)
        self.turn(NOW + 930)
        self.same()
        self.b[1].rivers["TOS09999999"] = dict(self.b[1].rivers[code])  # uno che di là non c'è: non si va avanti all'infinito
        self.turn(NOW + 1800)
        self.assertEqual(self.turn(NOW + 1820, "b")[1], 0)

    def test_a_late_packet_stays_old(self):
        """Un pacchetto perso e rimandato dopo molti minuti non è un orologio sbagliato: chi tace non deve sembrare presente."""
        for ahead in (0, 600, -600):  # l'orologio di chi riceve
            bridge, central = Bridge(A, KEY), Central(B, KEY)
            people = lambda ts: [("N1OP-9", 43.7, 10.9, ts)]
            first = bridge.compose(NOW, operators=people(NOW - 60), rivers=self.rivers[:3])
            lost = next(p for p in first if p.startswith(b"{{1O"))
            for p in first:
                if p is not lost:
                    central.receive(p, A, NOW + ahead + 1)
            for p in bridge.tell(NOW + 500, ("abcd/-", [])):
                central.receive(p, A, NOW + ahead + 501)
            self.assertTrue(central.receive(lost, A, NOW + ahead + 700))
            self.assertAlmostEqual(central.operators["N1OP-9"]["ts"], NOW + ahead - 60, delta=2)

    def test_noise_repeats_what_matters(self):
        sheet, people = Sheet(1, NOW, "Piena", {"N1OP": []}, []), [("N1OP-9", 43.7, 10.9, NOW - 60)]
        kinds = lambda now: "".join(p[3:4].decode() for p in self.a[0].compose(now, event=[sheet], operators=people) + self.a[0].tell(now, self.a[1].summary()))
        self.assertEqual(kinds(NOW), "EOH")
        self.a[0].noisy = NOW + 10
        self.assertEqual(kinds(NOW + 900), "OOHH")
        self.assertEqual(kinds(NOW + 3700).count("O"), 1)
        # il doppio non fa credere che vada tutto bene
        double = self.b[0].tell(NOW, self.b[1].summary()) * 2
        for info in double:
            self.a[1].receive(info, B, NOW)
            if self.a[1].answer:
                self.a[0].heard(self.a[1].answer, NOW)
                self.a[1].answer = None
        self.assertEqual(self.a[0].report["lost"], 2)

    def test_broken_or_old_summaries(self):
        c = self.b[1]
        self.turn(NOW)
        old = self.a[0].tell(NOW + 5, self.a[1].summary(), self.rivers)[0]
        self.turn(NOW + 900)
        c.answer = None
        c.receive(old, A, NOW + 910)  # registrato e ritrasmesso
        self.assertIsNone(c.answer)
        from lora_commander.bulletin import pack
        for text in ("abcd", "abcd/-??", "abcd/- =12345:1,2,3,4:AA", "abcd/- u9j91c:", "abcd/- x"):
            self.assertFalse(c.receive(pack("H", NOW + 2000, text.split(" "), A, KEY.encode())[0], A, NOW + 2000), text)
        self.assertTrue(c.receive(pack("H", NOW + 2000, ["=12345:1:////"], A, KEY.encode(), "abcd/-")[0], A, NOW + 2000))
        self.assertEqual(len(c.rivers), 190)


if __name__ == "__main__":
    unittest.main()
