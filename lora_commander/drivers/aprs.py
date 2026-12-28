"""APRS su radio: un TNC in KISS su TCP (Dire Wolf con la scheda audio) e, se indicata, la radio via rigctld.

La trasmissione è spenta finché in options non c'è "tx": true con il proprio nominativo.
"""
from __future__ import annotations

import logging
import re
import socket
import threading
import time
from typing import Optional

from .. import aprs
from ..model import Message, Node
from ..weather import from_aprs
from ..rig import Rig
from .base import Driver, NotConnected, Sink

log = logging.getLogger("lora_commander")

FEND, FESC, TFEND, TFESC = b"\xc0", b"\xdb", b"\xdc", b"\xdd"
DESTINATION = "APZLRC"  # APZ = programma sperimentale
RIG_SECONDS = 15.0
REPEAT_SECONDS = 30.0


def kiss_encode(frame: bytes) -> bytes:
    return FEND + b"\x00" + frame.replace(FESC, FESC + TFESC).replace(FEND, FESC + TFEND) + FEND


def kiss_decode(chunk: bytes) -> Optional[bytes]:
    """Il contenuto fra due FEND: ritorna la trama AX.25, o None se non è una trama di dati."""
    if len(chunk) < 2 or chunk[0] & 0x0F:
        return None
    return chunk[1:].replace(FESC + TFEND, FEND).replace(FESC + TFESC, FESC)


class AprsDriver(Driver):
    firmware = "APRS"
    network = "APRS / packet AX.25"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.host, self.port = str(options.get("host", "127.0.0.1")), int(options.get("port", 8001))
        self.callsign = str(options.get("callsign", "")).upper()
        self.path = [str(p) for p in options.get("path", ["WIDE1-1", "WIDE2-1"])]
        self.tx = options.get("tx") is True
        if self.tx:
            aprs.build_frame(self.callsign, DESTINATION, self.path, b"")  # nominativo e percorso validi
        self.max_text_bytes = 67 if self.tx else 0
        rig = options.get("rig")
        self.rig = Rig(str(rig.get("host", "127.0.0.1")), int(rig.get("port", 4532))) if rig is not None else None
        self.frequency = int(rig.get("frequency", 144_800_000)) if rig is not None else 0
        self.mode = str(rig.get("mode", "PKTFM")) if rig is not None else ""
        if not re.fullmatch(r"[A-Z-]{2,8}", self.mode or "FM"):
            raise ValueError(f"scheda {board_id}: modo radio non valido")
        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._seen: dict = {}  # messaggi recenti: i digipeater li ripetono

    def run(self, sink: Sink, stop: threading.Event) -> None:
        with socket.create_connection((self.host, self.port), 5) as sock:
            sock.settimeout(0.2)
            tuned, next_rig, buffer = False, 0.0, b""
            self._sock = sock
            try:
                sink.online()
                while not stop.is_set():
                    if self.rig and time.monotonic() >= next_rig:
                        next_rig = time.monotonic() + RIG_SECONDS
                        tuned = self._check_rig(tuned)
                    try:
                        data = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        raise OSError("il TNC ha chiuso il collegamento")
                    *chunks, buffer = (buffer + data).split(FEND)
                    buffer = buffer[-2048:]
                    for chunk in chunks:
                        frame = kiss_decode(chunk)
                        if frame:
                            sink.online()
                            self.handle(frame, sink)
            finally:
                self._sock = None

    def _check_rig(self, tuned: bool) -> bool:
        """Sintonizza la radio una volta, poi legge solo la frequenza. Un guasto non ferma la ricezione."""
        try:
            if not tuned:
                self.rig.tune(self.frequency, self.mode)
            self.info = f"{self.rig.frequency() / 1e6:.3f} MHz"
            return True
        except (OSError, ValueError) as exc:
            self.info = "radio non raggiungibile"
            log.warning("scheda %s: %s", self.board_id, exc)
            return False

    def handle(self, raw: bytes, sink: Sink) -> None:
        try:
            frame = aprs.parse_frame(raw)
            packet = aprs.parse(frame)
        except ValueError:
            return
        now = time.time()
        own = packet.sender == self.callsign
        sink.node(Node(self.board_id, packet.sender, name=packet.sender, last_seen=now, lat=packet.lat,
                       lon=packet.lon, comment=packet.comment or None, own=own))
        if packet.symbol == "_":
            reading = from_aprs(self.board_id, packet.sender, packet.comment, now)
            if reading:
                sink.weather(reading)
        if packet.kind != "message" or own:
            return
        key = (packet.sender, packet.addressee, packet.text, packet.number)
        self._seen = {k: t for k, t in self._seen.items() if now - t < REPEAT_SECONDS}
        if key in self._seen:
            return
        self._seen[key] = now
        recipient = None if packet.addressee.startswith("BLN") else packet.addressee
        sink.message(Message(self.board_id, "rx", packet.sender, packet.text, recipient=recipient, ts=now))

    def send_text(self, text: str, to: Optional[str] = None, ref: str = "") -> str:
        if not self.tx:
            raise ValueError("trasmissione disattivata")
        addressee = (to or "BLN0").upper()  # senza destinatario: bollettino a tutti
        if not re.fullmatch(r"[A-Z0-9-]{1,9}", addressee):
            raise ValueError("destinatario non valido")
        if any(c in "{|~" or not c.isprintable() for c in text):
            raise ValueError("il testo APRS non può contenere { | ~ o caratteri di controllo")
        frame = aprs.build_frame(self.callsign, DESTINATION, self.path, aprs.message_info(addressee, text))
        with self._lock:
            sock = self._sock
            if sock is None:
                raise NotConnected("TNC non collegato")
            try:
                sock.sendall(kiss_encode(frame))
            except OSError as exc:
                raise NotConnected(f"invio non riuscito: {exc}") from exc
        return self.callsign
