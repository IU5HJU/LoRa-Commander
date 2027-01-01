import unittest
from unittest import mock

from lora_commander import correction, hub, metar, weathermap
from lora_commander.model import Weather
from lora_commander.storage import Store

NOW = 1798800000.0


def airport(code, pressure, ts=NOW):
    return Weather(correction.BOARD, code, "metar", ts, pressure=pressure)


def row(pressure, ts=NOW, lat=43.75, lon=10.8, station="N0CALL-13"):
    return {"station": station, "lat": lat, "lon": lon, "source": "sensor", "ts": ts, "pressure": pressure}


def taught(values, errors=None):
    errors = errors or correction.Errors()
    for i, wrong in enumerate(values):  # il tempo cambia, l'errore della stazione no
        ts, real = NOW + i * 1800, 1000 + i
        errors.learn([row(real + .5 + wrong, ts)], [airport("LIRQ", real, ts), airport("LIRP", real, ts)])
    return errors


class ErrorsTest(unittest.TestCase):
    def test_learns_and_corrects(self):
        self.assertIsNone(taught([-24] * 5).of("N0CALL-13", 43.75, 10.8))
        errors = taught([-24, -24.2, -23.8, -24, -10, -24])  # un confronto sbagliato non conta
        self.assertEqual(errors.of("N0CALL-13", 43.75, 10.8), -24)
        self.assertIsNone(errors.of("N0CALL-13", 43.9, 10.8))  # si è spostata
        self.assertIsNone(errors.of("N1CALL", 43.75, 10.8))
        again = correction.Errors(errors.stations)
        self.assertEqual(again.state(), errors.state())
        item = weathermap.build([row(990.0)], NOW, errors.of)["fields"]["pressure"]["used"][0]
        self.assertEqual((item["value"], item["error"]), (1014, -24))

    def test_unsteady(self):
        errors = taught([0, 4, -4, 5, -5, 3, -3])
        self.assertIsNone(errors.of("N0CALL-13", 43.75, 10.8))
        self.assertEqual((errors.state()[0]["error"], errors.state()[0]["count"]), (None, 7))

    def test_when_not_to_compare(self):
        errors, near = correction.Errors(), [airport("LIRQ", 1010), airport("LIRP", 1010)]
        for rows, metars in (([row(1000, NOW - 3600)], near), ([row(1000, lat=38.0, lon=13.0)], near), ([{**row(1000), "bridge": True}], near), ([row(1000, station="LIRQ")], near), ([row(1000, lat=46.5, lon=9.9)], [airport("LSZS", 1030)])):
            self.assertEqual(errors.learn(rows, metars), 0)
        self.assertEqual([errors.learn([row(1000)], near), errors.learn([row(1000, NOW + 600)], near)], [1, 0])  # una ogni mezz'ora

    def test_kept_short(self):
        self.assertEqual(taught([1] * 60).state()[0]["count"], correction.KEPT)

    def test_download(self):
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.return_value = b"METAR LIRQ 011220Z 25012KT 220V280 9999 SCT035 14/07 Q1010\nSPECI LIRP 011215Z 26018KT 9999 FEW030 13/04 Q1011 NOSIG\n"
        with mock.patch("urllib.request.urlopen", return_value=reply), mock.patch("time.time", return_value=1798807000.0):
            self.assertEqual([(w.station, w.pressure, w.temp) for w in correction.download()], [("LIRQ", 1010, 14), ("LIRP", 1011, 13)])
            reply.__enter__.return_value.read.return_value = b"<html>manutenzione</html>"
            self.assertRaises(ValueError, correction.download)


class FieldTest(unittest.TestCase):
    def test_mountain_airport(self):
        high = {"station": "LSZS", "lat": 46.5341, "lon": 9.8841, "source": "metar", "ts": NOW, "pressure": 1030.0, "temp": -5.0}
        fields = weathermap.build([high], NOW)["fields"]
        self.assertEqual((fields["pressure"]["used"], fields["temp"]["used"]), ([], []))

    def test_only_metars_nearby(self):
        a = metar.airports()
        rows = [{"station": c, "lat": a[c].lat, "lon": a[c].lon} for c in ("LIRQ", "LICJ")]
        self.assertEqual([m["station"] for m in weathermap.around(rows, [row(1000)])], ["LIRQ"])

    def test_hub(self):
        store = Store()
        h = hub.Hub([], store)
        h.located["N0CALL-13"] = (43.75, 10.8)
        with mock.patch("time.time", return_value=NOW), mock.patch.object(h, "_readings", return_value=[row(990.0)]), mock.patch.object(h.metars, "get", lambda: h.metars.items):
            h.metars.items, h.metars.time = [airport("LIRQ", 1010), airport("LIRP", 1010)], NOW
            h._learn()
            h._learn()
            self.assertEqual(store.last_known("errori")["N0CALL-13"]["seen"], [[NOW, -20.5]])
            self.assertEqual(hub.Hub([], store).errors.state(), h.errors.state())  # dopo un riavvio si ricorda
            metars = lambda internet: [s["station"] for s in h.weather_map(internet)["fields"]["pressure"]["used"] if s["metar"]]
            self.assertEqual((sorted(metars(True)), metars(False)), (["LIRP", "LIRQ"], []))  # sulle mappe solo radio niente da Internet
            h.sources_off = ["field " + correction.BOARD]
            self.assertEqual(metars(True), [])

    def test_labels(self):
        h = hub.Hub([], Store())
        h.metars.items = [Weather(correction.BOARD, code, "metar", NOW, temp=-9.0, wind=90.0, gust=120.0) for code in ("LIRQ", "LICJ")]
        with mock.patch("time.time", return_value=NOW), mock.patch.object(h, "_readings", return_value=[{**row(990.0), "internet": False, "board_id": "x"}]), mock.patch.object(h.metars, "get", lambda: h.metars.items), \
                mock.patch.object(h.feed, "get", return_value=[]), mock.patch.object(h.vona, "get", return_value=[]), mock.patch.object(h.rivers, "get", return_value=[]):
            airports = lambda internet: [w for w in h.snapshot(internet=internet)["weather"] if w["source"] == "metar"]
            self.assertEqual(airports(False), [])  # solo sulla mappa Internet
            florence, = airports(True)  # Palermo è lontana da ogni stazione
            self.assertEqual((florence["station"], florence["lat"], florence["internet"], florence["off"], florence["alert"]["level"]), ("LIRQ", 43.8086, True, False, 0))
            h.sources_off = ["weather " + correction.BOARD]
            self.assertTrue(airports(True)[0]["off"])


if __name__ == "__main__":
    unittest.main()
