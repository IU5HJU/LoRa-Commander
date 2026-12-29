"""Senza Internet: chi si sentiva solo da lì non è in allarme, e gli ultimi dati restano anche dopo un riavvio."""
import socket
import time
import unittest
from unittest import mock

from lora_commander import quakes, rivers
from lora_commander.events import Event
from lora_commander.hub import Hub
from lora_commander.internet import Link, Probe
from lora_commander.storage import Store

BOARDS = [{"id": "v", "driver": "aprs", "options": {"callsign": "N0ME-8"}}, {"id": "i", "driver": "aprs", "options": {"callsign": "N0ME-7", "source": "internet"}}]
M = 60


class LevelsTest(unittest.TestCase):
    def level(self, radio, net, now, lost=1000 * M, back=None):
        """Minuti: Internet manca dal minuto 1000."""
        event = Event(id=1, name="X", opened=0, members=["N1OP"])
        event.added = event.joined = {"N1OP": 0}
        when = lambda x: None if x is None else x * M
        return event.levels({"N1OP": when(radio)}, ["N0ME-8"], now * M, 45, 75, {"N1OP": when(net)} if net else {}, lost, when(back))["N1OP"]

    def test_only_from_internet(self):
        for now in (1001, 1050, 1100, 9000):  # non passa mai ad allarme da solo
            self.assertEqual(self.level(None, 995, now), "unknown")
            self.assertEqual(self.level(700, 995, now), "unknown")
        self.assertEqual(self.level(1020, 995, 1030), "ok")  # risentito via radio
        self.assertEqual(self.level(1020, 995, 1110), "alarm")  # e poi tace via radio

    def test_heard_by_radio_keeps_the_rules(self):
        self.assertEqual([self.level(990, 995, now) for now in (1010, 1045, 1080)], ["ok", "warn", "alarm"])

    def test_already_silent(self):
        self.assertEqual(self.level(700, 900, 1001), "alarm")  # taceva già prima che Internet mancasse
        self.assertEqual(self.level(None, 995, 1100, lost=None), "alarm")  # Internet non è mai mancata

    def test_back(self):
        self.assertEqual([self.level(None, 995, now, back=2000) for now in (2010, 2044, 2050, 2080)], ["unknown", "unknown", "warn", "alarm"])
        self.assertEqual(self.level(None, 2005, 2010, back=2000), "ok")


class LinkTest(unittest.TestCase):
    def test_lost_and_back(self):
        link = Link()
        self.assertFalse(link.update("internet", 50) or link.ok)  # uno solo può essere un caso
        self.assertTrue(link.update("", 100))
        self.assertFalse(link.update("internet", 160))
        self.assertTrue(link.update("internet", 175))
        self.assertEqual(link.state(), {"ok": False, "kind": "internet", "lost": 100, "back": None})
        again = Link(link.saved())  # riavvio senza Internet: si sa subito
        self.assertEqual((again.ok, again.lost), (False, 100))
        self.assertTrue(again.update("", 500))
        self.assertEqual((again.ok, again.back), (True, 500))
        again.update("internet", 600), again.update("internet", 615)  # ricade poco dopo: stesso guasto
        self.assertEqual((again.lost, again.back), (100, None))

    def test_probe(self):
        with socket.create_server(("127.0.0.1", 0)) as good:
            port = good.getsockname()[1]
            self.assertTrue(Probe([("127.0.0.1", 1), ("127.0.0.1", port)])())
        self.assertFalse(Probe([("127.0.0.1", 1)])())
        with mock.patch("socket.getaddrinfo", side_effect=socket.gaierror):
            self.assertFalse(Probe()())


class HubTest(unittest.TestCase):
    def test_last_data_after_restart(self):
        store, now = Store(), time.time()
        hub = Hub(BOARDS, store)
        for feed, item in ((hub.rivers, rivers.River("C1", "Arno", "Ponte", now, 5.1, 3.0, 5.0, None, 0.1, None, None)), (hub.feed, quakes.Quake(now - 60, 3.1, lat=43.0, lon=11.0))):
            feed._read = lambda item=item: [item]
            feed._update()
        with mock.patch.object(quakes.Feed, "_update"):
            s = Hub(BOARDS, store).snapshot(internet=True, watch_rivers=True)
        self.assertEqual([(r["code"], r["level"], r["state"]) for r in s["rivers"]], [("C1", 5.1, "second")])
        self.assertEqual([a["number"] for a in s["river_alarms"]], [2])  # la soglia superata resta segnalata
        self.assertEqual(len(s["quakes"]), 1)
        self.assertAlmostEqual(s["river_feed"]["time"], now, delta=5)

    def test_unreadable_saved_data(self):
        store = Store()
        store.keep_known("fiumi", {"time": 1, "items": [{"altro": 1}]})
        self.assertEqual(Hub(BOARDS, store).rivers.items, [])

    def test_what_is_missing(self):
        hub = Hub(BOARDS, Store(), probe=lambda: True)
        self.assertEqual(hub._missing(), "")  # appena avviato: APRS-IS si sta collegando
        hub.boards["i"].status, hub.boards["i"].error = "offline", "nessun dato"
        self.assertEqual(hub._missing(), "aprs")
        hub.probe = lambda: False
        self.assertEqual(hub._missing(), "internet")
        self.assertIsNone(hub.snapshot()["net"]["ok"])


if __name__ == "__main__":
    unittest.main()
