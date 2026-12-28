"""Terremoti: testi radio, luoghi senza Internet, provenienze, dati INGV (formato vero, scaricato il 28/12/2026)."""
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.places import find_town, locator
from lora_commander.quakes import INTERNET, Feed, Quake, alarms, from_text, read_ingv, same
from lora_commander.storage import Store

from .test_hub import wait_for

ROME = ZoneInfo("Europe/Rome")
NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc).timestamp()
INGV = ("#EventID|Time|Latitude|Longitude|Depth/Km|Author|Catalog|Contributor|ContributorID|MagType|Magnitude|MagAuthor|EventLocationName|EventType\n"
        "48422682|2026-12-28T00:35:37.080000|42.7643|13.4498|17.7|SURVEY-INGV||||ML|2.2|--|3 km E Acquasanta Terme (AP)|earthquake\n"
        "48421862|2026-12-27T18:11:22.300000|38.5067|14.1828||SURVEY-INGV||||ML|2.7|--|Tirreno Meridionale [Mare]|earthquake\n"
        "rotta|x\n")
BOARDS = [{"id": "a", "driver": "simulator", "options": {}, "network": "MeshCom"},
          {"id": "b", "driver": "simulator", "options": {}, "network": "LoRa APRS"}]


def read(text):
    return from_text("MeshCom", "N0CALL-1", text, NOW, ROME)


class TextTest(unittest.TestCase):
    def test_many_ways_to_write_it(self):
        at = datetime(2026, 12, 28, 0, 35, tzinfo=timezone.utc).timestamp()
        for text, mag, depth, ts, lat, approx in (
                ("TERREMOTO: M 2.2 - 3 km E Acquasanta Terme (AP) - 28/12/2026 01:35 ora ITA - Prof. 17.7 km - INGV", 2.2, 17.7, at, 42.77, True),
                ("TERREMOTI: ACQUASANTA TERME (AP) [ML 2.2] 28/12/2026 01:35 ora ITA - Profondità 18km", 2.2, 18, at, 42.77, True),
                ("Sisma Magnitudo ML 2,2 ore 01:35 lat 42.7643 lon 13.4498", 2.2, None, at, 42.7643, False),
                ("INGV Mag:2.2 2026-12-28 00:35:00 UTC 42.76N 13.45E 17.7 km di profondità", 2.2, 17.7, at, 42.76, False),
                ("Earthquake Mw 6.1 depth 10km 2026-12-28T00:35Z 38.50, 142.10", 6.1, 10, at, 38.5, False),
                ("scossa di magnitudo 3.5 a Norcia", 3.5, None, NOW, 42.791, True)):
            q = read(text)
            self.assertEqual((q.mag, q.depth, q.ts, round(q.lat, 4) if not approx else round(q.lat, 2), q.approx, q.time_known),
                             (mag, depth, ts, lat if not approx else round(lat, 2), approx, ts != NOW), text)
        self.assertEqual(read("TERREMOTO M 3.0 Santiago lat 33.45 S lon 70.66 W").lat, -33.45)

    def test_not_earthquakes(self):
        for text in ("VULCANI: STROMBOLI [ARANCIONE] 21/12/2026 20:22 ora ITA - Allerta Arancione - Attività vulcanica in aumento o cenere - INGV VONA",
                     "avete sentito il terremoto?", "bel terremoto ieri, magnitudo 4", "METEO X - Temp: 7°C", "M 3.2 a Norcia",
                     "terremoto M 99 a Norcia", "terremoto alle 20:22, sono a 5 km", "Terremoto sentito a 30 m di quota ore 10:00"):
            self.assertIsNone(read(text), text)

    def test_drill(self):
        self.assertTrue(read("ESERCITAZIONE: terremoto M 5.8 a Norcia ore 08:10").drill)

    def test_places(self):
        self.assertEqual(find_town("2 km SO di Norcia").text, "2 km SO di Norcia (PG)")
        self.assertAlmostEqual(find_town("3 km E Acquasanta Terme (AP)").lon, 13.4510, 3)
        for text in ("Tirreno Meridionale [Mare]", "Adriatico Centrale [Mare]", "Isole Eolie (Messina)", "INGV Roma", "Nessuno"):
            self.assertIsNone(find_town(text), text)  # meglio nessun punto che uno sbagliato
        self.assertEqual(tuple(round(v, 2) for v in locator("FIRENZE JN53os")[:2]), (43.77, 11.21))


class AlarmTest(unittest.TestCase):
    HOME = [(43.8, 10.88)]

    def quake(self, **values):
        origins = [{"network": "MeshCom", "station": "N0CALL-1", "ts": NOW - 60}]
        return Quake(**{"ts": NOW - 600, "mag": 4.0, "lat": 44.4, "lon": 11.0, "origins": origins, **values})

    def test_thresholds(self):
        [found] = alarms([self.quake()], self.HOME, NOW)
        self.assertEqual((found["km"], found["received"]), (67, NOW - 60))
        self.assertEqual(len(alarms([self.quake(lat=45.14, lon=10.88), self.quake(drill=True)], self.HOME, NOW)), 2)  # 149 km
        for quake in (self.quake(mag=3.9), self.quake(lat=45.16, lon=10.88), self.quake(lat=None, lon=None), self.quake(ts=NOW - 90000)):
            self.assertEqual(alarms([quake], self.HOME, NOW), [], quake)
        self.assertEqual(alarms([self.quake()], [], NOW), [])  # senza la nostra posizione non si può dire
        self.assertEqual(alarms([self.quake()], [(38, 15), *self.HOME], NOW)[0]["km"], 67)  # vale la scheda più vicina

    def test_hub_only_radio(self):
        now = time.time()
        hub = Hub([{**BOARDS[0], "callsign": "SIM-A"}], Store(), positions={"SIM-A": [43.8, 10.88]})
        hub.vona = Feed(lambda: [])
        hub.feed = Feed(lambda: read_ingv(f"1|{datetime.fromtimestamp(now - 60, timezone.utc):%Y-%m-%dT%H:%M:%S}|44.1|11|9|S||||ML|5|--|X|earthquake"))
        hub.boards["a"].driver.callsign = "SIM-A"
        hub.snapshot(internet=True)
        wait_for(lambda: hub.feed.time)
        found = hub.snapshot(internet=True)
        self.assertEqual((len(found["quakes"]), found["quake_alarms"], found["own_position"]), (1, [], True))  # solo INGV: niente avviso
        hub.boards["a"].message(Message("a", "rx", "N0CALL-1", "TERREMOTO M 4.5 a Firenze", ts=now))
        for internet in (True, False):
            self.assertEqual([q["mag"] for q in hub.snapshot(internet=internet)["quake_alarms"]], [4.5])


class HubQuakeTest(unittest.TestCase):
    def say(self, hub, board, station, text, ts):
        hub.boards[board].message(Message(board, "rx", station, text, ts=ts))

    def test_origins_restart_and_internet(self):
        now = time.time()
        when = datetime.fromtimestamp(now - 600, timezone.utc)
        text = f"TERREMOTO M 3.1 - 3 km E Acquasanta Terme (AP) - {when:%d/%m/%Y %H:%M} UTC"
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "q.db")
            store = Store(path)
            hub = Hub(BOARDS, store)
            self.say(hub, "a", "N0CALL-1", text, now)
            self.say(hub, "a", "N0CALL-1", text, now + 1)  # ripetuto: non conta due volte
            self.say(hub, "b", "N1CALL", text.replace("3.1", "3.3") + " 42.7643N 13.4498E", now + 2)
            self.say(hub, "a", "N0CALL-1", "Esercitazione " + text, now + 3)
            store.close()
            store = Store(path)
            hub = Hub(BOARDS, store)
            hub.feed = Feed(lambda: read_ingv(f"1|{when:%Y-%m-%dT%H:%M:%S}|42.7643|13.4498|17.7|S||||ML|3.2|--|3 km E Acquasanta Terme (AP)|earthquake\n"
                                              f"2|{when:%Y-%m-%dT%H:%M:%S}|38.5|14.18|9|S||||ML|2.7|--|Tirreno Meridionale [Mare]|earthquake"))
            hub.vona = Feed(lambda: [])  # nelle prove niente Internet
            found = hub.snapshot()
            self.assertIsNone(found["quake_feed"])
            real, drill = sorted(found["quakes"], key=lambda q: q["drill"])
            self.assertEqual([(o["network"], o["station"]) for o in real["origins"]], [("MeshCom", "N0CALL-1"), ("LoRa APRS", "N1CALL")])
            self.assertEqual((real["lat"], real["approx"], drill["drill"]), (42.7643, False, True))

            hub.snapshot(internet=True)
            wait_for(lambda: hub.feed.time)
            found = hub.snapshot(internet=True)["quakes"]
            self.assertEqual(sorted((q["mag"], q["radio"], len(q["origins"])) for q in found), [(2.7, False, 1), (3.1, True, 1), (3.2, True, 3)])
            self.assertEqual(len(hub.snapshot()["quakes"]), 2)  # senza Internet solo quelli via radio
            store.close()

    def test_ingv(self):
        quakes = read_ingv(INGV)
        self.assertEqual([(q.mag, q.depth, q.ts, q.origins[0]["network"], q.radio) for q in quakes],
                         [(2.2, 17.7, datetime(2026, 12, 28, 0, 35, 37, tzinfo=timezone.utc).timestamp(), INTERNET, False),
                          (2.7, None, datetime(2026, 12, 27, 18, 11, 22, tzinfo=timezone.utc).timestamp(), INTERNET, False)])
        self.assertFalse(same(*quakes))
        self.assertEqual(read_ingv(""), [])

    def test_feed_failure_keeps_old_data(self):
        def fail():
            raise OSError("rete assente")
        feed = Feed(lambda: read_ingv(INGV))
        feed.get()
        wait_for(lambda: feed.time)
        feed._read, feed._next = fail, 0
        feed.get()
        wait_for(lambda: feed.failed)
        self.assertEqual(len(feed.get()), 2)


if __name__ == "__main__":
    unittest.main()
