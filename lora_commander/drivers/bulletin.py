"""Schede dei bollettini: il ponte li prepara, la centrale li riceve. Il modem è uno qualunque con KISS su TCP (Dire Wolf, un TNC...)."""
from __future__ import annotations

import logging
import random
import re
import socket
import threading
import time
from collections import deque
from typing import Callable, List, Optional

from .. import aprs
from ..bulletin import ASK, SIZE, START, Bridge, Central, Invalid, read, seconds
from .aprs import DESTINATION, FEND, kiss_decode, kiss_encode
from .base import Driver, Sink

log = logging.getLogger("lora_commander")
EVERY = 900.0  # le misure dei fiumi sono ogni 15 minuti
CHECK = 5.0  # ogni quanto si guarda se una soglia è stata superata
ASKED = 600.0  # dopo una richiesta si lascia spazio a ogni giro per tanto tempo; altrimenti solo uno spiraglio ogni tanto
SPARE = 10  # un giro su dieci
ATTEMPTS = 3
WINDOW = 600.0  # per il calcolo dell'occupazione


def silence(speed: int) -> float:
    """Dopo quanto silenzio la trasmissione del ponte è finita: un pacchetto e mezzo."""
    return max(0.7, 1.5 * seconds([b" " * SIZE], speed, 0))


def pause(speed: int) -> float:
    """Spazio perché una centrale faccia la sua richiesta: silenzio, attesa a caso, trasmissione."""
    return silence(speed) + 1.0 + seconds([b" " * 60], speed)


class BulletinDriver(Driver):
    network = "ponte via radio"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.role, self.callsign = options.get("role"), str(options.get("callsign", "")).upper()
        if self.role not in ("bridge", "central"):
            raise ValueError(f'scheda {board_id}: "role" deve essere "bridge" (ponte) o "central" (centrale)')
        aprs.build_frame(self.callsign, DESTINATION, [], b"")  # nominativo valido
        self.host, self.port = str(options.get("host", "127.0.0.1")), int(options.get("port", 8021))
        self.speed, self.burst, self.tx = int(options.get("speed", 1200)), float(options.get("burst", 30)), options.get("tx") is True
        if not 50 <= self.speed <= 1_000_000 or not 2 <= self.burst <= 300:
            raise ValueError(f'scheda {board_id}: "speed" o "burst" fuori misura')
        key = self.key = str(options.get("key", ""))
        self.bridge = Bridge(self.callsign, key) if self.role == "bridge" else None
        self.central = Central(self.callsign, key) if self.role == "central" else None
        self.firmware = "Bollettini: " + ("stazione ponte" if self.bridge else "centrale")
        self.info = "riceve e trasmette" if self.tx else "prova, non trasmette" if self.bridge else "sola ricezione"
        # Le mette il nucleo: i dati da mandare e se si è in Tempo Reale.
        self.source: Callable[[], dict] = dict
        self.live: Callable[[], bool] = lambda: False
        self.last: deque = deque(maxlen=40)  # ultimi pacchetti: [ora, testo]
        self.count, self.size, self.next, self.asked = 0, 0, None, 0.0
        self._air: deque = deque()  # (quando, secondi di trasmissione)
        self._since = time.time()

    def run(self, sink: Sink, stop: threading.Event) -> None:
        if self.bridge and not self.tx:  # prova: si prepara tutto, ma non ci si collega nemmeno al modem
            return self._bridge(sink, stop, None)
        with socket.create_connection((self.host, self.port), 5) as sock:
            sock.settimeout(0.2)
            sink.online()
            (self._bridge if self.bridge else self._listen)(sink, stop, sock)

    # ---- ponte

    def _bridge(self, sink: Sink, stop: threading.Event, sock: Optional[socket.socket]) -> None:
        self.bridge = Bridge(self.callsign, self.key)  # il modem è ripartito: forse non ha trasmesso, quindi si ricomincia da tutto
        buffer, free, checked, turn, replies, was = b"", 0.0, 0.0, 0, [], self.live()
        self.next = time.time()
        while not stop.is_set():
            if sock:
                buffer, frames = self._receive(sock, buffer)
                replies += [info for frame in frames for info in self._request(frame)]
            else:
                stop.wait(0.2)
            now, steady, live = time.time(), time.monotonic(), self.live()
            sink.online()
            if live != was:
                was, self.next = live, now
            if steady < free:  # la trasmissione precedente non è finita
                continue
            if replies:  # chi ha chiesto non aspetta il prossimo giro
                packets, replies = list(dict.fromkeys(replies))[:20], []
            elif live:
                packets = self.bridge.stream(now, **self.source(), most=max(1, int((self.burst - 0.5) / seconds([b" " * SIZE], self.speed, 0))))
                self.next = None
            elif steady - checked < CHECK and now < self.next:
                continue
            else:
                checked, data = steady, self.source()
                if now >= self.next:
                    self.next = now + EVERY
                elif not self.bridge.raised(data.get("rivers", ())):
                    continue
                packets = self.bridge.compose(now, **data, most=max(10, int(EVERY / 2 / seconds([b" " * SIZE], self.speed, 0))))  # al massimo metà del tempo
            if not packets:
                free = steady + 2
                continue
            for info in packets:
                if sock:
                    sock.sendall(kiss_encode(aprs.build_frame(self.callsign, DESTINATION, [], info)))
                self.last.append([now, info.decode("ascii")])
                self.count, self.size = self.count + 1, self.size + len(info)
            air, turn = seconds(packets, self.speed), turn + 1
            self._air.append((now, air))
            while self._air[0][0] < now - WINDOW:
                self._air.popleft()
            free = steady + air + (pause(self.speed) if not live or now - self.asked < ASKED or turn % SPARE == 0 else 0)

    def _request(self, frame) -> List[bytes]:
        if frame.source == self.callsign or not frame.info.startswith((START + ASK).encode()):
            return []
        try:
            found = self.bridge.again(frame.info, frame.source)
        except Invalid as error:
            log.warning("scheda %s: richiesta di %s non valida: %s", self.board_id, frame.source, error)
            return []
        self.asked = time.time()
        return found

    # ---- centrale

    def _listen(self, sink: Sink, stop: threading.Event, sock: socket.socket) -> None:
        buffer, last, attempts, wait, stamp, kept = b"", 0.0, 0, 0.0, self.central.heard, True
        while not stop.is_set():
            buffer, frames = self._receive(sock, buffer)
            for frame in frames:
                if frame.source == self.callsign or not self.central.receive(frame.info, frame.source):
                    continue
                last, wait, kept = time.monotonic(), silence(self.speed) + random.random(), False
                if self.central.heard != stamp:
                    stamp, attempts = self.central.heard, 0
                    sink.network_time(stamp)  # senza Internet è l'unico modo di accorgersi di un orologio sbagliato
                self.last.append([time.time(), frame.info.decode("ascii")])
                self.count, self.size = self.count + 1, self.size + len(frame.info)
                sink.online()
                sink.bulletin(self.central)
            if not kept and time.monotonic() - last > silence(self.speed):  # il bollettino è finito: si salva tutto
                kept = True
                sink.bulletin(self.central, True)
            if self.tx and last and attempts < ATTEMPTS and time.monotonic() - last > wait:
                last, attempts = time.monotonic(), attempts + 1
                wait = pause(self.speed) * 2 + random.random()
                for info in self.central.ask(time.time()):
                    sock.sendall(kiss_encode(aprs.build_frame(self.callsign, DESTINATION, [], info)))

    @staticmethod
    def _receive(sock: socket.socket, buffer: bytes) -> tuple:
        try:
            data = sock.recv(4096)
        except socket.timeout:
            return buffer, []
        if not data:
            raise OSError("il modem ha chiuso il collegamento")
        *chunks, buffer = (buffer + data).split(FEND)
        frames = []
        for chunk in chunks:
            raw = kiss_decode(chunk)
            try:
                if raw:
                    frames.append(aprs.parse_frame(raw))
            except ValueError:
                continue
        return buffer[-2048:], frames

    def state(self) -> dict:
        now, air = time.time(), list(self._air)
        span = max(1.0, min(WINDOW, now - self._since))
        out = {"id": self.board_id, "role": self.role, "callsign": self.callsign, "tx": self.tx, "speed": self.speed, "count": self.count, "size": self.size,
               "last": list(self.last)}
        if self.bridge:
            return {**out, "next": self.next, "busy": min(1.0, sum(min(s, now - t) for t, s in air if t > now - WINDOW) / span)}
        c = self.central
        return {**out, "bridge": c.bridge, "heard": c.heard, "rivers": len(c.rivers), "operators": len(c.operators), "quakes": len(c.quakes),
                **{name: len(getattr(c, name)) for name in ("points", "messages", "weather", "roads", "volcanoes", "stations", "radios")},
                "missing": sum(map(len, c.missing().values())), "refused": dict(c.refused)}
