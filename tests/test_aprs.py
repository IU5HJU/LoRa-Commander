"""Posizioni confrontate con `decode_aprs` di Dire Wolf 1.7; TNC e rigctld sono finti."""
import socket
import threading
import unittest

from lora_commander import aprs
from lora_commander.drivers.aprs import FEND, AprsDriver, kiss_decode, kiss_encode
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
        for info in ("", "!", "!99", "=/abc", "`abcde>/x", ":N0CALL-9 :ack12", ">solo stato", ";corto"):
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
            sent.append(connection.recv(1024))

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
        wait_for(lambda: sent)
        frame = aprs.parse_frame(kiss_decode(sent[0].strip(FEND)))
        self.assertEqual(frame.info, b":N0CALL-2 :risposta")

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
