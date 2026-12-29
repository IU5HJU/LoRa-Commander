"""Posizioni confrontate con `decode_aprs` di Dire Wolf 1.7; TNC e rigctld sono finti."""
import socket
import threading
import time
import unittest
from unittest import mock

from lora_commander import aprs
from lora_commander.drivers.aprs import FEND, AprsDriver, kiss_decode, kiss_encode
from lora_commander.drivers.base import NotConnected
from lora_commander.hub import Hub
from lora_commander.rig import Rig
from lora_commander.storage import Store

from .test_hub import wait_for


def packet(info, destination="APZTST", source="N0CALL-1"):
    return aprs.parse(aprs.Frame(source, destination, [], info.encode()))


class ParserTest(unittest.TestCase):
    def test_positions(self):
        for info, destination, lat, lon in (
                ("!4346.00N/01056.00E-casa", "APZTST", 43.7667, 10.9333),
                ("@092345z4903.50N/07201.75W>088/036", "APZTST", 49.0583, -72.0292),
                ("=/5L!!<*e7>7P[", "APZTST", 49.5, -72.75),
                ("`(_fn\"Oj/", "S32U6T", 33.4273, -12.129),
                (";LEADER   *092345z4343.00N/01055.00E>", "APZTST", 43.7167, 10.9167),
                ("}N0CALL-2>APRS,TCPIP*:!4346.00N/01056.00E-", "APZTST", 43.7667, 10.9333)):
            result = packet(info, destination)
            self.assertEqual(result.kind, "position", info)
            self.assertAlmostEqual(result.lat, lat, 3, info)
            self.assertAlmostEqual(result.lon, lon, 3, info)

    def test_weather_symbol(self):
        for info in ("!4346.00N/01056.00E_220/004g005t077h50", "=/5L!!<*e7_7P[g005t077h50"):
            self.assertEqual(packet(info).symbol, "_", info)
        self.assertEqual(packet("!4346.00N/01056.00E-casa").symbol, "-")
        self.assertEqual(packet("!4346.00N/01056.00E-LoRa APRS|\"4%_|").comment, "LoRa APRS")

    def test_messages_and_garbage(self):
        message = packet(":N0CALL-9 :ciao{12")
        self.assertEqual((message.addressee, message.text, message.number), ("N0CALL-9", "ciao", "12"))
        self.assertEqual(packet(":N0CALL-9 :ciao{12\r").number, "12")  # Yaesu FT5D
        self.assertEqual((packet(":N0CALL-9 :ack739\r").kind, packet(":N0CALL-9 :ack739\r").number), ("ack", "739"))
        for info in ("", "!", "!99", "=/abc", "`abcde>/x", ":N0CALL-9 :ackabcdefg", ">solo stato", ";corto"):
            self.assertEqual(packet(info, "PPPPPP").kind, "other", info)

    def test_frame_and_kiss_round_trip(self):
        raw = aprs.build_frame("n0call-9", "APZLRC", ["WIDE1-1"], b"\xc0\xdb ciao")
        chunk = kiss_encode(raw).strip(FEND)
        frame = aprs.parse_frame(kiss_decode(chunk))
        self.assertEqual((frame.source, frame.destination, frame.path, frame.info),
                         ("N0CALL-9", "APZLRC", ["WIDE1-1"], b"\xc0\xdb ciao"))
        for bad in (b"", b"abc", raw[:10]):
            with self.assertRaises(ValueError):
                aprs.parse_frame(bad)


def serve(handler):
    """Server TCP finto per una sola prova: ritorna la porta."""
    server = socket.create_server(("127.0.0.1", 0))

    def accept():
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=handler, args=(connection,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()
    return server, server.getsockname()[1]


class DriverTest(unittest.TestCase):
    def test_receive_send_and_tune(self):
        sent, commands = [], []
        heard = kiss_encode(aprs.build_frame("N0CALL-2", "APZTST", [], b":N0CALL-9 :ciao{1"))
        position = kiss_encode(aprs.build_frame("N0CALL-3", "APZTST", [], b"!4346.00N/01056.00E-qui"))

        def tnc(connection):
            data = heard + position + heard  # la seconda copia è quella ripetuta da un digipeater
            connection.sendall(data[:5])
            connection.sendall(data[5:])
            while True:
                data = connection.recv(1024)
                if not data:
                    return
                sent.append(data)

        def rigctld(connection):
            with connection:
                command = connection.recv(64).decode().strip()
                commands.append(command)
                connection.sendall(b"144800000\n" if command == "f" else b"RPRT 0\n")

        tnc_server, tnc_port = serve(tnc)
        rig_server, rig_port = serve(rigctld)
        self.addCleanup(tnc_server.close)
        self.addCleanup(rig_server.close)
        hub = Hub([{"id": "r", "driver": "aprs", "options": {
            "port": tnc_port, "callsign": "N0CALL-9", "tx": True, "rig": {"port": rig_port}}}], Store())
        hub.start()
        self.addCleanup(hub.stop)
        wait_for(lambda: len(hub.snapshot()["nodes"]) == 2 and hub.boards["r"].driver.info)
        self.assertEqual([m.text for m in hub.store.last()], ["ciao"])
        self.assertEqual(hub.boards["r"].driver.info, "144.800 MHz")
        self.assertEqual(commands[:3], ["F 144800000", "M PKTFM 0", "f"])
        hub.send("r", "risposta", "n0call-2")
        wait_for(lambda: len(sent) == 2)
        first, second = (aprs.parse_frame(kiss_decode(data.strip(FEND))).info for data in sent)
        self.assertEqual(first, b":N0CALL-2 :ack1")  # una sola ricevuta per le due copie
        self.assertRegex(second, rb"^:N0CALL-2 :risposta\{\d{1,3}$")

    def test_repeated_then_delivered(self):
        hub = Hub([{"id": "r", "driver": "aprs", "options": {"callsign": "N0CALL-9", "tx": True}}], Store())
        board, sent = hub.boards["r"], []
        driver = board.driver
        driver._sock, driver._sink = mock.Mock(sendall=lambda data: sent.append(aprs.parse_frame(kiss_decode(data.strip(FEND))))), board

        def hear(source, path, info, used=0):
            raw = bytearray(aprs.build_frame(source, "APZTST", path, info))
            for n in range(used):  # bit «già ripetuto»
                raw[14 + 7 * n + 6] |= 0x80
            driver.handle(bytes(raw), board)
        state = lambda: next((m.status, m.status_by) for m in hub.store.last() if m.direction == "tx")
        hub.send("r", "ciao", "n0call-2")
        info = sent[0].info
        number = info.split(b"{")[1]
        wait_for(lambda: state() == ("accepted", None))
        hear("N0CALL-9", ["WIDE1-1"], info)  # la nostra trama senza ripetitori non dice niente
        self.assertEqual(state()[0], "accepted")
        hear("N0CALL-9", ["IR0AAA", "WIDE1", "IR0BBB", "WIDE2"], info, 4)
        self.assertEqual(state(), ("heard", "IR0AAA"))
        for source, text in (("N0CALL-3", b"ack" + number), ("N0CALL-2", b"ack0"), ("N0CALL-2", b"ack")):  # di un altro, o di un altro messaggio
            hear(source, [], b":N0CALL-9 :" + text)
            self.assertEqual(state()[0], "heard", text)
        hear("N0CALL-2", [], b":N0CALL-8 :ack" + number)
        self.assertEqual(state()[0], "heard")
        hear("N0CALL-2", [], b":N0CALL-9 :ack" + number + b"}")
        self.assertEqual(state(), ("delivered", "N0CALL-2"))
        self.assertEqual([m.text for m in hub.store.last() if m.direction == "rx"], ["ack"])  # le ricevute non sono messaggi
        hub.send("r", "a tutti")
        self.assertEqual(sent[-1].info, b":BLN0     :a tutti")  # un bollettino non ha numero

    def test_repeats_until_the_receipt(self):
        hub = Hub([{"id": "r", "name": "Radio", "driver": "aprs", "options": {"callsign": "N0CALL-9", "tx": True}},
                   {"id": "i", "driver": "aprs", "options": {"callsign": "N0CALL-12", "source": "internet"}}], Store())
        board, sent = hub.boards["r"], []
        driver, start = board.driver, time.time()
        driver._sock, driver._sink = mock.Mock(sendall=lambda data: sent.append(aprs.parse_frame(kiss_decode(data.strip(FEND))).info)), board
        last = lambda: next((m.status, m.times) for m in reversed(hub.store.last()) if m.direction == "tx")

        def until(seconds):
            """Quando ritrasmette, in secondi dal primo invio."""
            out = []
            for after in range(0, seconds):
                before = len(sent)
                driver._repeat(board, start + after)
                out += [after] * (len(sent) - before)
            return out
        hub.send("r", "ciao", "n0call-2")
        wait_for(lambda: last()[0] == "accepted")
        times = until(400)
        self.assertEqual((len(times), len(set(sent)), len(sent)), (3, 1, 4))  # la stessa trama, con lo stesso numero
        for when, low, high in zip(times, (32, 94, 216), (40, 110, 240)):  # mai prima di 30 secondi: i digipeater scartano i doppioni
            self.assertTrue(low <= when <= high, times)
        self.assertEqual(last(), ("failed", 4))
        self.assertEqual(until(3000), [])
        driver.handle(aprs.build_frame("N0CALL-2", "APZTST", [], b":N0CALL-9 :ack" + sent[0].split(b"{")[1]), board)
        self.assertEqual(last(), ("delivered", 4))  # una ricevuta in ritardo vale lo stesso

        hub.send("r", "due", "n0call-2")
        self.assertEqual(len(until(50)), 1)
        net = hub.boards["i"]  # la ricevuta che la radio ha perso arriva da un iGate
        net.driver.handle(aprs.build_frame("N0CALL-2", "APZTST", ["TCPIP"], b":N0CALL-9 :ack" + sent[-1].split(b"{")[1]), net)
        self.assertEqual((last(), until(400)), (("delivered", 2), []))

        hub.send("r", "a tutti")
        hub.send("r", "tre", "n0call-2")
        driver.use(False)  # trasmissione spenta: non si insiste
        self.assertEqual((until(400), last()[0]), ([], "failed"))
        driver.use(True)
        driver._sock = None
        with self.assertRaises(NotConnected):
            hub.send("r", "quattro", "n0call-2")
        self.assertFalse(any(b"quattro" in p.info for p in driver._pending.values()))  # chi ha premuto Invia sa che non è partito

    def test_automatic_receipt(self):
        driver, sent = AprsDriver("r", {"callsign": "N0CALL-9", "tx": True}), []
        driver._sock = mock.Mock(sendall=lambda data: sent.append(aprs.parse_frame(kiss_decode(data.strip(FEND))).info))
        hear = lambda info, path=(): driver.handle(aprs.build_frame("N0CALL-2", "APZTST", list(path), info), mock.Mock())
        with mock.patch("lora_commander.drivers.aprs.time.time") as clock:
            clock.return_value = 1000.0
            hear(b":N0CALL-9 :ciao{ab}")
            hear(b":N0CALL-9 :ciao{ab}")
            self.assertEqual(sent, [b":N0CALL-2 :ackab}"])
            for n in range(1, 10):  # insiste
                clock.return_value = 1000.0 + 20 * n
                hear(b":N0CALL-9 :ciao{ab}")
            self.assertEqual(len(sent), 5)
            for info, path in ((b":N0CALL-8 :altro{1", ()), (b":N0CALL-9 :senza numero", ()), (b":BLN1     :tutti{2", ()), (b":N0CALL-9 :rete{3", ("TCPIP",)), (b":N0CALL-9 :ack12", ())):
                hear(info, path)
            driver.use(False)
            hear(b":N0CALL-9 :spenta{4")
        self.assertEqual(len(sent), 5)

    def test_transmission_is_off_unless_enabled(self):
        driver = AprsDriver("r", {})
        self.assertEqual(driver.max_text_bytes, 0)
        with self.assertRaises(ValueError):
            driver.send_text("ciao")
        with self.assertRaises(ValueError):
            AprsDriver("r", {"tx": True})  # senza nominativo

    def test_unreachable_rig(self):
        with self.assertRaises(OSError):
            Rig(port=1, timeout=0.5).frequency()


if __name__ == "__main__":
    unittest.main()
