import time
import unittest
from datetime import datetime, timezone

from lora_commander import metar, weathermap

NOW = datetime(2027, 1, 1, 9, 0, tzinfo=timezone.utc).timestamp()


def row(station, lat, lon, source="sensor", ago=0, **values):
    return {"station": station, "lat": lat, "lon": lon, "source": source, "ts": NOW - ago, **values}


class MetarTest(unittest.TestCase):
    def test_reads(self):
        text = "WX REQ\r\nMETAR LIRQ 010850Z 12004G15KT\r\n090V150 9999 FEW030 08/M01 Q1018 NOSIG=\r\nLIRP 010855Z AUTO VRB02KT CAVOK 09/05 Q1019="
        florence, pisa = metar.read("vdl", text, NOW)
        self.assertEqual((florence.station, florence.place, florence.temp, florence.pressure, florence.wind, florence.gust, florence.wind_dir), ("LIRQ", "Firenze", 8, 1018, 7.4, 27.8, 120))
        self.assertEqual((florence.ts, florence.humidity), (NOW - 600, 53))
        self.assertEqual((pisa.station, pisa.wind_dir, pisa.temp, pisa.pressure), ("LIRP", None, 9, 1019))

    def test_discards(self):
        for text in ("METAR LIRQ 302350Z 12004KT 08/01 Q1018", "METAR QQQQ 010850Z 12004KT 08/01 Q1018", "TAF LIRQ 010500Z 0106/0206 12004KT 9999", "LIRQ 010850Z ///// // ////// ///// Q////"):
            self.assertEqual(metar.read("vdl", text, NOW), [], text)
        late = datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc).timestamp()
        self.assertEqual(metar.read("vdl", "LIRQ 312350Z 12004KT 08/01 Q1018", late)[0].ts, late - 900)  # a cavallo del mese


class MapTest(unittest.TestCase):
    def test_indoor_sensor(self):
        rows = [row(f"N{i}CALL", 43.7 + i / 50, 11.0, temp=9.0 + i / 10) for i in range(4)] + [row("N9CALL", 43.75, 11.05, temp=20.4), row("N8CALL", 43.7, 11.0, ago=7200, temp=9.0)]
        out = weathermap.build(rows, NOW)["fields"]["temp"]
        self.assertEqual([s["station"] for s in out["discarded"]], ["N9CALL"])
        self.assertEqual(len(out["used"]), 4)  # non quella di due ore fa
        self.assertTrue(all(9 <= v <= 9.3 for *_, v in out["grid"]["cells"]))

    def test_metar_wins(self):
        rows = [row(f"N{i}CALL", 43.7 + i / 50, 11.0, pressure=1006.0) for i in range(3)] + [row("LIRQ", 43.8, 11.2, "metar", 4000, pressure=1018.0)]
        out = weathermap.build(rows, NOW)["fields"]["pressure"]
        self.assertIn("LIRQ", [s["station"] for s in out["used"]])
        self.assertTrue(out["discarded"])

    def test_empty_far_away(self):
        self.assertIsNone(weathermap.build([row("N0CALL", 43.7, 11.0, temp=9.0)], NOW)["fields"]["temp"]["grid"])
        rows = [row(f"N{i}CALL", 43.7, 11.0 + i, temp=9.0) for i in range(3)]
        for j, i, _ in weathermap.build(rows, NOW)["fields"]["temp"]["grid"]["cells"]:
            self.assertTrue(any(weathermap.km(r, j * weathermap.STEP, i * weathermap.STEP) <= 25 for r in rows))


if __name__ == "__main__":
    unittest.main()
