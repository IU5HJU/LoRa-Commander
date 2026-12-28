"""Meteo ricevuto via radio: testi METEO, telemetria MeshCom, archivio e posizioni."""
import tempfile
import time
import unittest
from pathlib import Path

from lora_commander.aprs import Frame, parse
from lora_commander.hub import Hub
from lora_commander.model import Message, Node, Weather
from lora_commander.radar import HALF, LayerTimes, random_tile
from lora_commander.storage import Store
from lora_commander.weather import alert, from_aprs, from_meshcom, from_text

# Testo vero, ricevuto il 27/12/2026 sul gruppo 22299.
REAL = ("METEO Bientina(Pi) - Temp: 7°C Umid: 91% Pioggia: 0.0mm Da mezzanotte: 0.0mm Vento: 0Km/h "
        "Pressione: 1008.13mb")
SIM = [{"id": "a", "driver": "simulator", "options": {}}]


class ParseTest(unittest.TestCase):
    def test_real_text(self):
        self.assertEqual(from_text("a", "N0CALL-1", REAL, 5.0), Weather(
            "a", "N0CALL-1", "text", 5.0, place="Bientina(Pi)", temp=7, humidity=91, rain=0, rain_day=0, wind=0,
            pressure=1008.13))

    def test_real_text_with_english_abbreviations(self):
        text = "METEO FIRENZE JN53os  - TEMP: 10°C RH: 68% PCPN : 0.0mm WSPD: 2Km/h WDIR: 112° QNH: 1015.92hPa"
        self.assertEqual(from_text("a", "N0CALL-1", text, 5.0), Weather(
            "a", "N0CALL-1", "text", 5.0, place="FIRENZE JN53os", temp=10, humidity=68, rain=0, wind=2,
            wind_dir=112, pressure=1015.92))

    def test_real_wx_text(self):
        w = from_text("a", "N0CALL-10", "WX N0CALL-10 Montecarelli (FI) JN53pb TEMP: 4.6C HUM: 87% PRESS: 937.6hPa VENTO: 15.6km/h 29deg PIOGGIA: 0.00mm METEO: Nuvoloso", 5.0)
        self.assertEqual(w, Weather("a", "N0CALL-10", "text", 5.0, place="Montecarelli (FI) JN53pb", temp=4.6, humidity=87, rain=0,
                                    wind=15.6, wind_dir=29, pressure_local=937.6))
        w = from_text("a", "X", "WX N0CALL-10 Livorno (LI) JN53dn - Temp: 4.0C Umid: 86% Press: 1020.0hPa Vento: 6.0km/h 52deg", 5.0)
        self.assertEqual((w.place, w.humidity, w.pressure, w.wind_dir), ("Livorno (LI) JN53dn", 86, 1020, 52))

    def test_aprs_weather(self):
        w = from_aprs("a", "X", "220/010g020t077r010p000P050h50b09900 stazione", 5.0)
        self.assertEqual(w, Weather("a", "X", "sensor", 5.0, temp=25, humidity=50, rain=2.5, rain_day=12.7, wind=16.1, gust=32.2, wind_dir=220, pressure=990))
        self.assertEqual(from_aprs("a", "X", ".../...g...t023h00", 5.0).humidity, 100)
        for comment in ("", "casa", "088/036", ".../...g...t..."):
            self.assertIsNone(from_aprs("a", "X", comment, 5.0), comment)

    def test_wind_direction(self):
        for comment, expected in (("360/010g020t077", 0), ("000/010g020t077", 0), ("000/000g000t077", None), ("180/000g000t077", None),
                                  (".../010g020t077", None), ("400/010g020t077", None), ("c090s010g020t077", 90)):
            self.assertEqual(from_aprs("a", "X", comment, 5.0).wind_dir, expected, comment)
        for wind, expected in (("Vento: 8Km/h", None), ("Vento: 0Km/h 90deg", None), ("Vento: 8 km/h 270°", 270), ("WSPD: 8km/h WDIR: 999°", None)):
            self.assertEqual(from_text("a", "X", "METEO X - Temp: 7C Umid: 91% " + wind + " Press: 1020hPa", 5.0).wind_dir, expected, wind)

    def test_compressed_aprs_wind(self):  # esempio della specifica APRS 1.0.1: rotta 88 gradi, 36,2 nodi
        text = b"=/5L!!<*e7_7P[g005t077r000p000P000h50b09900"
        packet = parse(Frame("X", "APRS", [], text))
        w = from_aprs("a", "X", packet.comment, 5.0)
        self.assertEqual((w.wind_dir, w.wind, w.gust, w.temp), (88, 67.6, 8, 25))
        self.assertEqual(from_aprs("a", "X", parse(Frame("X", "APRS", [], text.replace(b"_7P", b"_  "))).comment, 5.0).wind, None)

    def test_direction_survives_a_restart(self):
        store = Store()
        store.add_weather(Weather("a", "X", "text", 5.0, wind=10, wind_dir=90))
        self.assertEqual(store.weather_since(0)[0].wind_dir, 90)

    def test_negative_comma_and_gust(self):
        w = from_text("a", "X", "Meteo Abetone: Temp -3,5°C Vento 40 km/h Raffica: 72 Km/h", 5.0)
        self.assertEqual((w.place, w.temp, w.wind, w.gust), ("Abetone", -3.5, 40, 72))

    def test_other_texts_and_absurd_values(self):
        for text in ("Che meteo! Temp: 7 Umid: 91%", "METEO brutto domani", "METEO X - Temp: 7°C", "",
                     "METEO X - Temp: 900°C Umid: 91%"):
            self.assertIsNone(from_text("a", "X", text, 5.0), text)

    def test_node_without_sensors(self):  # dato vero: il nodo manda gli zeri
        self.assertIsNone(from_meshcom("a", "X", {"batt": 89, "temp1": 0, "temp2": 0, "hum": 0, "qfe": 0,
                                                  "pressure_alt": 0, "gas": 0, "co2": 0}, 5.0))

    def test_sensor_values(self):
        w = from_meshcom("a", "X", {"temp1": 0, "temp2": 0, "hum": 60.5, "qfe": 900.2, "qnh": 1010.1}, 5.0)
        self.assertEqual((w.temp, w.humidity, w.pressure, w.pressure_local, w.rain), (0, 60.5, 1010.1, 900.2, None))
        self.assertEqual(from_meshcom("a", "X", {"temp1": 21, "temp2": 4.5}, 5.0).temp, 4.5)  # quello esterno


class AlertTest(unittest.TestCase):
    def test_thresholds(self):
        for values, level in (({}, 0), ({"rain": 9.9, "rain_day": 49, "wind": 39, "gust": 59, "temp": 0.1}, 0),
                              ({"rain": 10}, 1), ({"rain": 30}, 2), ({"rain_day": 50}, 1), ({"rain_day": 100}, 2),
                              ({"wind": 40}, 1), ({"wind": 62}, 2), ({"gust": 60}, 1), ({"gust": 90}, 2),
                              ({"temp": 0}, 1), ({"temp": -4.9}, 1), ({"temp": -5}, 2), ({"temp": None}, 0)):
            self.assertEqual(alert(values)["level"], level, values)

    def test_worst_wins_and_reasons(self):
        self.assertEqual(alert({"temp": -1.5, "wind": 70, "rain": 1}),
                         {"level": 2, "reasons": ["vento 70 km/h", "gelo -1,5 °C"], "fields": ["wind", "temp"], "red": ["wind"]})


class HubWeatherTest(unittest.TestCase):
    def test_text_message_becomes_weather_and_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path, now = str(Path(folder) / "s.db"), time.time()
            store = Store(path)
            hub = Hub(SIM, store)
            hub.boards["a"].message(Message("a", "rx", "N0CALL-1", REAL, ts=now))
            self.assertIsNone(hub.snapshot()["weather"][0]["lat"])
            hub.boards["a"].node(Node("a", "N0CALL-1", name="N0CALL-1", last_seen=now, lat=43.7, lon=10.6))
            hub.boards["a"].node(Node("a", "N0CALL-1", name="N0CALL-1", last_seen=now + 1))  # senza posizione
            hub.boards["a"].weather(Weather("a", "N0CALL-2", "sensor", now - 90000, temp=3))  # troppo vecchia
            store.close()

            store = Store(path)
            snapshot = Hub(SIM, store).snapshot()
            store.close()
        self.assertEqual([(w["station"], w["temp"], w["lat"]) for w in snapshot["weather"]], [("N0CALL-1", 7, 43.7)])
        self.assertEqual([(n["node_id"], n["lat"], n["own"]) for n in snapshot["nodes"]], [("N0CALL-1", 43.7, False)])

    def test_reading_waits_for_a_position(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "s.db")
            store = Store(path)
            hub = Hub([*SIM, {"id": "b", "driver": "simulator", "options": {}}], store)
            hub.boards["a"].message(Message("a", "rx", "N0CALL-1", REAL, ts=now - 3000))
            self.assertIsNone(hub.snapshot()["weather"][0]["lat"])
            # la posizione arriva dopo, da un'altra scheda, ed è di 20 giorni fa quando si riavvia
            hub.boards["b"].node(Node("b", "N0CALL-1", last_seen=now - 20 * 86400, lat=43.7, lon=10.6))
            self.assertEqual(hub.snapshot()["weather"][0]["lat"], 43.7)
            self.assertEqual(hub.snapshot()["weather"][0]["alert"]["level"], 0)
            store.close()
            store = Store(path)
            snapshot = Hub(SIM, store).snapshot()
            store.close()
        self.assertEqual((snapshot["weather"][0]["lat"], snapshot["nodes"]), (43.7, []))

    def test_old_readings_are_deleted(self):
        now, store = time.time(), Store()
        store.add_weather(Weather("a", "X", "text", now - 40 * 86400, temp=1))
        store.add_weather(Weather("a", "X", "text", now - 20 * 86400, temp=2))
        Hub(SIM, store).boards["a"].weather(Weather("a", "X", "text", now, temp=3))
        self.assertEqual([w.temp for w in store.weather_since(0)], [2, 3])

    def test_manual_position(self):
        hub = Hub(SIM, Store(), positions={"n0call-1": [43.7, 10.6]})
        hub.boards["a"].message(Message("a", "rx", "N0CALL-1", REAL))
        self.assertEqual(hub.snapshot()["weather"][0]["lon"], 10.6)
        with self.assertRaises(ValueError):
            Hub(SIM, Store(), positions={"X": [143, 10]})

    def test_still_station_is_not_rewritten_every_time(self):
        store = Store()
        hub, saved = Hub(SIM, store), []
        store.save_station = saved.append
        for ts, lat in ((1000, 43.7), (1100, 43.7), (1200, 43.8), (1900, 43.8)):
            hub.boards["a"].node(Node("a", "X", last_seen=ts, lat=lat, lon=10.6))
        self.assertEqual([n.last_seen for n in saved], [1000, 1200, 1900])


class LayerTimesTest(unittest.TestCase):
    def test_keeps_answer_and_reports_failure(self):
        asked = []

        def read(layer):
            asked.append(layer)
            if layer == "sri":
                raise OSError("senza rete")
            return 1000.0

        times = LayerTimes(read)
        self.assertEqual([times.get(name) for name in ("srt1", "srt1", "sri", "sri")], [1000.0, 1000.0, None, None])
        self.assertEqual(asked, ["srt1", "sri"])

    def test_random_tile_is_on_the_grid(self):
        west, south, east, north = map(float, random_tile().split(","))
        size = 2 * HALF / 2 ** 17
        self.assertAlmostEqual((west + HALF) / size, round((west + HALF) / size), 3)
        self.assertAlmostEqual(east - west, north - south, 3)


if __name__ == "__main__":
    unittest.main()
