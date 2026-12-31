"""Beacon di posizione con la frequenza per il tasto QSY. Non si apre nessuna radio."""
import time
import unittest
from unittest import mock

from lora_commander import aprs, beacon
from lora_commander.drivers.aprs import FEND, kiss_decode
from lora_commander.hub import Hub
from lora_commander.model import Node
from lora_commander.storage import Store

BOARDS = [{"id": "vhf", "name": "VHF", "driver": "aprs", "options": {"callsign": "N0ME-8", "audio": "CODEC", "port": 1}},
          {"id": "net", "driver": "aprs", "options": {"callsign": "N0ME-12", "source": "internet"}},
          {"id": "mesh", "driver": "meshcom", "options": {"host": "127.0.0.1", "callsign": "N0ME-11"}}]
PLACE = {"lat": 43.711, "lon": 10.9}


def comment(**chosen):
    return beacon.comment(beacon.checked(chosen))


class FormatTest(unittest.TestCase):
    def test_same_as_a_yaesu(self):
        self.assertEqual(comment(frequency="430,2375", shift="+1,6"), "430.237MHz Toff +160")  # come lo manda un FTM-400
        self.assertEqual(comment(frequency="145.6625", tone="T", code="77", shift="-0.6", text="R2a"), "145.662MHz T077 -060 R2a")
        self.assertEqual(comment(frequency="433.5"), "433.500MHz Toff -000")  # simplex
        self.assertEqual(comment(frequency="29.6", tone="C", code="88,5", shift="-0,1"), "029.600MHz C088 -010")
        self.assertEqual(comment(frequency="431.35", tone="D", code="23", shift="5"), "431.350MHz D023 +500")
        self.assertEqual(comment(text="Centrale"), "Centrale")

    def test_wrong_values(self):
        for bad in ({"frequency": "abc"}, {"frequency": "NaN"}, {"frequency": "Infinity"}, {"frequency": "1"}, {"frequency": "1000"}, {"frequency": 433.5},
                    {"frequency": "433", "tone": "T"}, {"frequency": "433", "tone": "T", "code": "60"}, {"frequency": "433", "tone": "T", "code": "77.5"},
                    {"frequency": "433", "tone": "T", "code": "77.x"}, {"frequency": "433", "tone": "D", "code": "999"}, {"frequency": "433", "shift": "0,605"}, {"frequency": "433", "shift": "12"},
                    {"text": "è"}, {"text": "a{1"}, {"text": "a\nb"}, {"text": "x" * 44}, {"frequency": "433", "text": "x" * 23}, {"on": True}, {"on": 1}, {"lat": 43.0},
                    {"lat": 91, "lon": 0}, {"lat": float("nan"), "lon": 0}, {"every": 1}, {"every": True}, {"path": 3}, {"path": True}, {"symbol": "/_"}, {"source": "x"}, {"tone": "x"}):
            with self.assertRaises(ValueError, msg=bad):
                beacon.checked(bad)
        self.assertEqual(beacon.load({"every": 1}), beacon.DEFAULT)

    def test_packet_is_read_back(self):
        for lat, lon in ((43.711, 10.9), (-0.00001, -179.99999), (59.99999, 9.99999)):
            sent = beacon.info(beacon.checked({"frequency": "433.5", "symbol": "\\o"}), (lat, lon))
            got = aprs.parse(aprs.parse_frame(aprs.build_frame("N0ME-8", "APZLRC", [], sent)))
            self.assertAlmostEqual(got.lat, lat, 3)
            self.assertAlmostEqual(got.lon, lon, 3)
            self.assertEqual((got.symbol, got.comment), ("o", "433.500MHz Toff -000"))
        self.assertEqual(beacon.info(beacon.checked({"frequency": "433.5"}), (43.711, 10.9)), b"=4342.66N/01054.00E-433.500MHz Toff -000")


class SendingTest(unittest.TestCase):
    def setUp(self):
        self.store, self.sent = Store(), []
        self.hub = self.restart()

    def restart(self):
        hub = Hub(BOARDS, self.store)
        hub.boards["vhf"].driver._sock = mock.Mock(sendall=lambda data: self.sent.append(aprs.parse_frame(kiss_decode(data.strip(FEND)))))
        return hub

    def minutes(self, start, count):
        """In quali minuti trasmette."""
        out = []
        for m in range(count):
            before = len(self.sent)
            self.hub.boards["vhf"].driver.beacon(start + m * 60)
            out += [m] * (len(self.sent) - before)
        return out

    def test_only_when_allowed(self):
        now, driver = time.time(), self.hub.boards["vhf"].driver
        driver.use(True)
        self.assertEqual(self.minutes(now, 90), [])  # spento finché non lo si accende
        driver.use(False)
        self.hub.change_beacon({"on": True, **PLACE})
        self.assertEqual(self.minutes(now, 90), [])  # radio in sola ricezione
        with self.assertRaisesRegex(ValueError, "trasmissione"):
            self.hub.beacon_now()
        driver.use(True)
        self.hub.change_beacon({"on": True, **PLACE, "frequency": "433.5", "path": 1})
        start = time.time() + 1
        self.assertEqual(self.minutes(start, 90), [0, 30, 60])
        self.assertEqual((self.sent[0].source, self.sent[0].path, self.sent[0].info), ("N0ME-8", ["WIDE1-1"], b"=4342.66N/01054.00E-433.500MHz Toff -000"))

    def test_restart_and_change(self):
        self.hub.boards["vhf"].driver.use(True)
        self.hub.change_beacon({"on": True, **PLACE})
        now = time.time() + 1
        self.assertEqual(self.minutes(now, 5), [0])
        self.hub = self.restart()
        self.hub.boards["vhf"].driver.use(True)
        self.assertEqual(self.minutes(now, 32), [30])  # un riavvio non ne aggiunge
        self.hub.beacon_last = time.time()
        with self.assertRaisesRegex(ValueError, "mezzo minuto"):
            self.hub.beacon_now()
        self.hub.change_beacon({"on": True, **PLACE, "frequency": "433.5"})
        self.assertEqual(self.minutes(time.time(), 3), [1])  # frequenza nuova: subito, ma non attaccato al precedente

    def test_clock_back_and_failure(self):
        driver = self.hub.boards["vhf"].driver
        driver.use(True)
        self.hub.change_beacon({"on": True, **PLACE})
        now = time.time() + 1
        self.minutes(now, 1)
        self.assertEqual(self.minutes(now - 86400, 5), [0])
        driver._sock, kept = None, driver._sock
        self.hub.change_beacon({"on": True, **PLACE})
        with self.assertLogs("lora_commander", "WARNING"):
            driver.beacon(time.time() + 40)
        self.assertIn("TNC", self.hub.beacon_state()["error"])
        driver._sock = kept
        self.assertEqual(self.minutes(time.time() + 40, 3), [1])
        self.assertEqual(self.hub.beacon_state()["error"], "")

    def test_position_of_meshcom(self):
        self.hub.boards["vhf"].driver.use(True)
        self.hub.change_beacon({"on": True, "source": "meshcom"})
        self.assertIn("MeshCom", self.hub.beacon_state()["missing"])
        with self.assertRaises(ValueError):
            self.hub.beacon_now()
        self.hub.boards["mesh"].node(Node("mesh", "N0ME-11", name="N0ME-11", last_seen=time.time(), lat=43.5, lon=11.0, own=True))
        self.hub.beacon_now()
        self.assertEqual(self.sent[-1].info, b"=4330.00N/01100.00E-")

    def test_repeated_and_not_a_contact(self):
        """Il beacon parte da solo: non deve far sembrare presente l'operatore."""
        board = self.hub.boards["vhf"]
        board.driver.use(True)
        self.hub.change_event("open", None, "Prova", "N0ME")
        event = self.hub.event
        self.assertTrue(self.hub.counts(event, "vhf", "N0ME-8"))
        self.hub.change_beacon({"on": True, **PLACE})
        self.hub.beacon_now()
        raw = bytearray(aprs.build_frame("N0ME-8", "APZLRC", ["N0DIG-1"], self.sent[-1].info))
        raw[20] |= 0x80  # già ripetuto
        board.driver.handle(bytes(raw), board)
        self.assertEqual(self.hub.beacon_state()["by"], ["N0DIG-1"])
        self.assertFalse(self.hub.counts(event, "vhf", "N0ME-8"))
        self.assertFalse(self.hub.counts(event, "net", "N0ME-8"))
        self.assertTrue(self.hub.counts(event, "vhf", "N0ME-9"))


if __name__ == "__main__":
    unittest.main()
