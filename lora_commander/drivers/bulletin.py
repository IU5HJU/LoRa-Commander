"""Scheda dei bollettini: centrale operativa e comando avanzato mandano e ricevono allo stesso modo, a turno, perché la frequenza è una sola. Il modem è uno qualunque con KISS su TCP (Dire Wolf, un TNC...)."""
from __future__ import annotations

import logging
import random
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
RETRY = 30.0  # in prova il modem può non esserci: ogni quanto lo si cerca
# Le due configurazioni: come si chiama l'altra postazione, e da dove diciamo che arrivano i suoi dati. Cambia solo chi comincia a parlare.
ROLES = {"bridge": ("Centrale operativa", "Comando avanzato", "dal comando avanzato"), "central": ("Comando avanzato", "Centrale operativa", "dalla centrale operativa")}
WINDOW = 600.0  # per il calcolo dell'occupazione


def silence(speed: int) -> float:
    """Dopo quanto silenzio la trasmissione dell'altro è finita: un pacchetto e mezzo."""
    return max(0.7, 1.5 * seconds([b" " * SIZE], speed, 0))


def pause(speed: int) -> float:
    """Spazio perché l'altro cominci a parlare: silenzio, attesa a caso, e il suo primo pacchetto, che si sente solo quando è finito."""
    return silence(speed) + 1.0 + seconds([b" " * SIZE], speed)


class BulletinDriver(Driver):
    network = "bollettini"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.role, self.callsign = options.get("role"), str(options.get("callsign", "")).upper()
        if self.role not in ROLES:
            raise ValueError(f'scheda {board_id}: "role" deve essere "bridge" (centrale operativa) o "central" (comando avanzato)')
        aprs.build_frame(self.callsign, DESTINATION, [], b"")  # nominativo valido
        self.host, self.port = str(options.get("host", "127.0.0.1")), int(options.get("port", 8021))
        self.speed, self.burst, self.tx = int(options.get("speed", 1200)), float(options.get("burst", 30)), options.get("tx") is True
        if not 50 <= self.speed <= 1_000_000 or not 2 <= self.burst <= 300:
            raise ValueError(f'scheda {board_id}: "speed" o "burst" fuori misura')
        key = self.key = str(options.get("key", ""))
        self.title, self.other, origin = ROLES[self.role]
        self.bridge, self.central = Bridge(self.callsign, key), Central(self.callsign, key)
        self.central.origin, self.central.slack = origin, min(EVERY / 2, seconds([b" " * SIZE] * 60, self.speed))
        self.firmware = "Bollettini: " + self.title.lower()
        self.info = "riceve e trasmette" if self.tx else "riceve, non trasmette"
        # Le mette il nucleo: i dati da mandare e se si è in Tempo Reale.
        self.source: Callable[[], dict] = dict
        self.told: Callable[[dict], dict] = lambda data: {}  # di quei dati, ciò che l'altro sa già
        self.live: Callable[[], bool] = lambda: False
        self.last: deque = deque(maxlen=40)  # ultimi pacchetti: [ora, testo, True = ricevuto]
        self.count, self.size, self.got, self.next, self.asked, self.modem = 0, 0, 0, None, 0.0, False
        self._air: deque = deque()  # (quando, secondi di trasmissione)
        self._since = time.time()

    def _connect(self) -> Optional[socket.socket]:
        """In prova la centrale operativa funziona anche senza modem: prepara i pacchetti e basta."""
        try:
            sock = socket.create_connection((self.host, self.port), 5)
        except OSError:
            self.modem = False
            if self.tx or self.role == "central":
                raise
            return None
        sock.settimeout(0.2)
        self.modem = True
        return sock

    def run(self, sink: Sink, stop: threading.Event) -> None:
        self.bridge = Bridge(self.callsign, self.key)  # il modem è ripartito: forse non ha trasmesso, quindi si ricomincia da tutto
        self.next, sock = None, self._connect()
        while not sock:  # si riprova senza ricominciare
            again = time.monotonic() + RETRY
            self._talk(sink, stop, None, again)
            if stop.is_set():
                return
            sock = self._connect()
        with sock:
            self._talk(sink, stop, sock)

    def _talk(self, sink: Sink, stop: threading.Event, sock: Optional[socket.socket], until: float = float("inf")) -> None:
        full = seconds([b" " * SIZE], self.speed, 0)
        buffer, replies, was, turn = b"", [], self.live(), 0
        free = checked = 0.0  # fine della nostra trasmissione; ultimo sguardo alle soglie
        heard, gap, kept = 0.0, 0.0, True  # ultimo pacchetto dell'altro, e quanto silenzio aspettare
        owed, sent = False, -EVERY  # l'altro ha parlato e tocca a noi; ultimo nostro bollettino
        ask, attempts = 0.0, 0  # quando chiedere i pacchetti persi
        if self.next is None or self.next < time.time():
            self.next = time.time() + (0 if self.role == "bridge" else pause(self.speed) * 1.5)  # comincia la centrale operativa: l'altro ascolta, e risponde
        while not stop.is_set() and time.monotonic() < until:
            if sock:
                buffer, frames = self._receive(sock, buffer)
            else:
                frames = []
                stop.wait(0.2)
            steady = time.monotonic()
            for frame in frames:
                if frame.source == self.callsign:
                    continue
                if frame.info.startswith((START + ASK).encode()):
                    replies += self._request(frame)
                    heard, gap = steady, silence(self.speed) + random.random()
                    continue
                before = self.central.stamp
                if not self.central.receive(frame.info, frame.source, time.time()):
                    continue
                heard, gap, kept, owed = steady, silence(self.speed) + random.random(), False, True
                ask = steady + gap
                if self.central.stamp != before:
                    attempts = 0
                    sink.network_time(self.central.stamp)  # senza Internet è l'unico modo di accorgersi di un orologio sbagliato
                self.last.append([time.time(), frame.info.decode("ascii"), True])
                self.got += 1
                sink.bulletin(self.central)
            sink.online()
            now, steady, live = time.time(), time.monotonic(), self.live()
            if not kept and steady - heard > silence(self.speed):  # il bollettino è finito: si salva tutto
                kept = True
                sink.bulletin(self.central, True)
            if live != was:
                was, self.next = live, now
            if steady < free or heard and steady - heard < gap:  # stiamo parlando noi, o l'altro
                continue
            packets, asking = [], []
            if self.tx and ask and steady >= ask and attempts < ATTEMPTS:
                asking = self.central.ask(now)
                attempts, ask = attempts + 1, steady + pause(self.speed) * 2 + random.random() if asking else 0.0
            if replies:  # chi ha chiesto non aspetta il prossimo giro
                packets, replies = list(dict.fromkeys(replies))[:20], []
            elif live:
                packets = self.bridge.stream(now, **self._data(now), most=max(1, int((self.burst - 0.5) / full)))
                self.next = None
            elif steady - checked >= CHECK or now >= self.next or owed:
                checked, data = steady, self._data(now)
                # dopo che l'altro ha parlato tocca a noi, se non abbiamo parlato da poco: così non ci si risponde all'infinito
                if now >= self.next or owed and steady - sent > EVERY / 2:
                    self.next, sent = now + EVERY, steady
                    packets = self.bridge.compose(now, **data, most=max(10, int(EVERY / 2 / full)))  # al massimo metà del tempo
                elif sent >= 0 and self.bridge.raised(data.get("rivers", ()), data.get("points", ())):
                    packets = self.bridge.compose(now, **data, most=max(10, int(EVERY / 2 / full)))
            owed = False
            packets = asking + packets
            if not packets:
                if live:
                    free = steady + 2
                continue
            for info in packets:
                if sock and self.tx:
                    sock.sendall(kiss_encode(aprs.build_frame(self.callsign, DESTINATION, [], info)))
                self.last.append([now, info.decode("ascii"), False])
                self.count, self.size = self.count + 1, self.size + len(info)
            air, turn = seconds(packets, self.speed), turn + 1
            self._air.append((now, air))
            while self._air[0][0] < now - WINDOW:
                self._air.popleft()
            # in Tempo Reale si lascia sempre il turno a chi si è sentito da poco; se l'altro tace, solo uno spiraglio ogni tanto
            other = heard and steady - heard < ASKED or now - self.asked < ASKED
            free = steady + air + (pause(self.speed) if not live or other or turn % SPARE == 0 else 0)

    def _data(self, now: float) -> dict:
        data = self.source()
        self.bridge.known(now, **self.told(data))
        return data

    def _request(self, frame) -> List[bytes]:
        try:
            found = self.bridge.again(frame.info, frame.source)
        except Invalid as error:
            log.warning("scheda %s: richiesta di %s non valida: %s", self.board_id, frame.source, error)
            return []
        self.asked = time.time()
        return found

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
        now, air, c = time.time(), list(self._air), self.central
        span = max(1.0, min(WINDOW, now - self._since))
        return {"id": self.board_id, "role": self.role, "title": self.title, "other": self.other, "callsign": self.callsign, "tx": self.tx, "speed": self.speed, "modem": self.modem,
                "count": self.count, "size": self.size, "got": self.got, "last": list(self.last), "next": self.next,
                "busy": min(1.0, sum(min(s, now - t) for t, s in air if t > now - WINDOW) / span),
                "bridge": c.bridge, "heard": c.heard, "late": c.late if c.skewed else None,
                **{name: len(getattr(c, name)) for name in ("rivers", "operators", "quakes", "points", "messages", "weather", "roads", "volcanoes", "stations", "radios")},
                "missing": sum(map(len, c.missing().values())), "refused": dict(c.refused)}
