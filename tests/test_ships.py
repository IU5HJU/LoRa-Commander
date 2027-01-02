import json
import time
import unittest
from unittest import mock

from lora_commander import airband
from lora_commander.hub import Hub
from lora_commander.ships import SHOWN, Fleet
from lora_commander.storage import Store


def position(mmsi=247000001, ts=1000.0, **more):
    return json.dumps({"mmsi": mmsi, "type": 1, "rxuxtime": ts, "lat": 43.5, "lon": 10.2, "speed": 10.0, "course": 90.0, "heading": 511, "status": 0, **more})


class ShipsTest(unittest.TestCase):
    def test_merges(self):
        fleet = Fleet()
        fleet.read(position())
        fleet.read(json.dumps({"mmsi": 247000001, "type": 5, "rxuxtime": 1010.0, "shipname": "NAVE PROVA@@", "callsign": "XXXX", "shiptype": 71, "destination": " ITLIV "}))
        fleet.read(position(ts=990.0, lat=40.0))  # arrivata dopo ma più vecchia
        ship, = fleet.state(1020.0, (43.5, 11.2))
        self.assertEqual((ship["name"], ship["group"], ship["kind"], ship["destination"], ship["lat"], ship["speed"], ship["heading"], ship["km"]),
                         ("NAVE PROVA", "cargo", "nave mercantile", "ITLIV", 43.5, 18.5, None, 81))
        self.assertEqual(fleet.state(1001.0 + SHOWN), [])

    def test_not_ships(self):
        fleet = Fleet()
        for line in ("", "rotto", "[]", "{}", position(mmsi=2470001), position(mmsi=992470001, type=21), position(lat=91.0, lon=181.0), position(mmsi="x")):
            fleet.read(line)
        self.assertEqual(fleet.state(1000.0), [])

    def test_unknown_values(self):
        fleet = Fleet()
        fleet.read(position(speed=102.3, course=360.0))
        ship, = fleet.state(1000.0)
        self.assertEqual((ship["speed"], ship["course"], ship["kind"], ship["km"]), (None, None, "", None))

    def test_distress(self):
        fleet = Fleet()
        fleet.read(position(mmsi=972000001, status=14))
        fleet.read(position(mmsi=970000001, status=15))  # prova del segnalatore: non è un soccorso
        sart, man = fleet.state(1000.0)
        self.assertEqual((man["sos"], man["drill"], man["kind"]), (True, False, "uomo in mare"))
        self.assertEqual((sart["sos"], sart["drill"]), (False, True))


class ListenTest(unittest.TestCase):
    def test_listen(self):
        """Dalla chiavetta alla mappa, e dopo un riavvio. I METAR e le navi ricordano ognuno il proprio ultimo ascolto."""
        hub = Hub([], Store())
        hub.airband.pause, hub.airband.resume = mock.Mock(), mock.Mock()
        lines = "\n".join((position(ts=time.time(), channel="A"), position(mmsi=2470001, channel="B"), "rotto")) + "\n"
        with mock.patch.object(airband, "plugged", return_value=1), mock.patch.object(airband, "program", return_value="x"), \
                mock.patch.object(airband, "command", lambda *_: ["sh", "-c", f"cat > \"$1\" <<'X'\n{lines}X\nsleep 60", "x", _[1]]):
            with self.assertRaisesRegex(ValueError, "separatamente"):
                hub.airband.start(["161.975", "131.725"], 5)
            hub.airband.start(["161.975", "162.025"], 5)
            limit = time.time() + 10
            while not hub.airband.ships()["ground"] and time.time() < limit:
                time.sleep(0.05)
            self.assertEqual([hub.snapshot()[k]["busy"] for k in ("airband", "ais")], [True, False])
            hub.airband.stop(10)
        state = hub.snapshot()
        self.assertEqual((state["ais"]["aircraft"], state["ais"]["ground"], state["ais"]["running"], state["airband"]["ended"]), (1, 1, False, None))
        self.assertEqual([s["mmsi"] for s in state["ships"]], ["247000001"])
        again = Hub([], hub.store)
        self.assertEqual([s["mmsi"] for s in again.snapshot()["ships"]], ["247000001"])
        self.assertIn("ships", next(x for x in again.snapshot()["sources"]["list"] if x["id"] == "ais")["layers"])
        again.change_sources(["ships ais"])
        self.assertEqual(again.snapshot()["ships"], [])


if __name__ == "__main__":
    unittest.main()
