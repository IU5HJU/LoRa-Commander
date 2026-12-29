"""Bollettini via radio per una centrale senza Internet: li prepara una stazione ponte che Internet ce l'ha. Formato in docs/bollettini.md.

Qui c'è solo il formato: nessuna trasmissione. Ogni pacchetto è testo leggibile, sta in un pacchetto AX.25 e vale da solo: chi ne perde uno perde
solo le voci scritte lì, e quelle che ha restano, con la loro ora. La firma dice chi l'ha scritto, non nasconde nulla."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .events import DMR, RADIO

START = "{{1"  # APRS: "{{" è il formato libero sperimentale, che gli altri programmi ignorano; 1 = versione di questo formato
SIZE = 200  # byte per pacchetto: più lunghi si perdono di più
SIGN = 11  # caratteri della firma: 64 bit
PARTS = 35
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
RIVERS, LIMITS, OPERATORS, QUAKES, ASK = "F", "S", "O", "T", "R"
STATES = {"": "=", "below": ".", "first": "!", "second": "#"}
NAMES = {mark: state for state, mark in STATES.items()}
HEAD = re.compile(r"\{\{1([A-Z])([0-9a-z]{6})([1-9a-z])([1-9a-z]) ")
RIVER = re.compile(r"([0-9a-z]+|~[^ =.!#]+)([=.!#])(-?\d+)([+-]\d+)?(?:@(\d+))?")
LIMIT = re.compile(r"([0-9a-z]+|~[^ :]+):(-?\d*):(-?\d*)")
OPERATOR = re.compile(r"([A-Z0-9]{3,7}(?:-[A-Z0-9]{1,2})?)/([!-{]{8})(\d+)")
QUAKE = re.compile(r"([0-9a-z]{6})/([!-{]{8})(\d+\.\d)(?:p(\d+))?(?:_(\S*))?")


class Invalid(ValueError):
    """Pacchetto da scartare: firma sbagliata o contenuto che non si capisce."""


@dataclass
class Packet:
    kind: str
    stamp: int  # secondi dal 1970: insieme al tipo identifica il bollettino, e le età partono da qui
    part: int
    total: int
    records: List[str]


def base36(number: int, width: int = 1) -> str:
    out = ""
    while number:
        number, digit = divmod(number, 36)
        out = DIGITS[digit] + out
    return out.rjust(width, "0")


def _base91(value: float) -> str:
    number, out = round(value), ""
    for _ in range(4):
        number, digit = divmod(number, 91)
        out = chr(33 + digit) + out
    return out


def _place(lat: float, lon: float) -> str:
    """Come nelle posizioni compresse dell'APRS: 8 caratteri, precisione migliore di un metro."""
    return _base91(380926 * (90 - lat)) + _base91(190463 * (180 + lon))


def _unplace(text: str) -> Tuple[float, float]:
    y, x = (sum((ord(c) - 33) * 91 ** (3 - i) for i, c in enumerate(part)) for part in (text[:4], text[4:]))
    lat, lon = 90 - y / 380926, x / 190463 - 180
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise Invalid("posizione impossibile")
    return round(lat, 5), round(lon, 5)


def _code(code: str) -> str:
    """TOS01004005 -> lipp: i codici della Toscana sono TOS0 e sette cifre."""
    return base36(int(code[4:])) if re.fullmatch(r"TOS0\d{7}", code) else "~" + code


def _uncode(text: str) -> str:
    return text[1:] if text[0] == "~" else f"TOS0{int(text, 36):07d}"


def check_key(key: str) -> bytes:
    if len(key.strip()) < 16:
        raise ValueError("la chiave dei bollettini deve avere almeno 16 caratteri")
    return key.strip().encode()


def _sign(text: str, sender: str, key: bytes) -> str:
    return base64.b64encode(hmac.new(key, f"{sender.upper()}>{text}".encode("ascii"), hashlib.sha256).digest()[:8]).decode()[:SIGN]


def pack(kind: str, now: float, records: Iterable[str], sender: str, key: bytes, first: str = "", size: int = SIZE) -> List[bytes]:
    """Divide le voci in pacchetti che valgono ognuno da solo; first si ripete in tutti."""
    parts: List[List[str]] = []
    room = size - 13 - 1 - SIGN - (len(first) + 1 if first else 0)
    for record in records:
        if len(record) > room:
            raise ValueError(f"voce troppo lunga: {record[:30]}")
        if not parts or sum(len(r) + 1 for r in parts[-1]) + len(record) > room:
            parts.append([])
        parts[-1].append(record)
    if len(parts) > PARTS:
        raise ValueError("bollettino troppo lungo")
    out = []
    for number, part in enumerate(parts, 1):
        text = f"{START}{kind}{base36(int(now), 6)}{base36(number)}{base36(len(parts))} " + " ".join([first] * bool(first) + part)
        out.append(f"{text} {_sign(text, sender, key)}".encode("ascii"))
    return out


def read(info: bytes, sender: str, key: bytes) -> Packet:
    info = info.rstrip(b"\r\n")  # certi modem aggiungono un a capo
    try:
        text, _, sign = info.decode("ascii").rpartition(" ")
    except UnicodeDecodeError as error:
        raise Invalid("non è testo") from error
    head = HEAD.match(text)
    if not head:
        raise Invalid("non è un bollettino")
    if not hmac.compare_digest(sign, _sign(text, sender, key)):
        raise Invalid("firma sbagliata")
    part, total = int(head[3], 36), int(head[4], 36)
    if part > total:
        raise Invalid("numerazione sbagliata")
    return Packet(head[1], int(head[2], 36), part, total, text[head.end():].split(" "))


# ---- voci

def river_records(rivers: Iterable, now: float) -> Tuple[str, List[str]]:
    """Voci dei fiumi e l'intestazione con l'età, in minuti, della misura più comune. Livelli in centimetri."""
    minutes = {r.code: max(0, int((now - r.ts) // 60)) for r in rivers}
    common = Counter(minutes.values()).most_common(1)[0][0] if minutes else 0
    out = []
    for r in rivers:
        if r.level is None:
            continue
        change = "" if r.change1 is None else f"{round(r.change1 * 100):+d}"
        out.append(f"{_code(r.code)}{STATES[r.state]}{round(r.level * 100)}{change}" + ("" if minutes[r.code] == common else f"@{minutes[r.code]}"))
    return f"*{common}", out


def limit_records(rivers: Iterable) -> List[str]:
    cm = lambda x: "" if x is None else str(round(x * 100))
    return [f"{_code(r.code)}:{cm(r.first)}:{cm(r.second)}" for r in rivers if r.first is not None or r.second is not None]


def operator_records(stations: Iterable[Tuple[str, float, float, float]], now: float) -> List[str]:
    """(nominativo, lat, lon, ora). Le radio DMR del gruppo non partono mai: qui chiunque può leggere."""
    return [f"{call.upper()}/{_place(lat, lon)}{max(0, round(now - ts))}" for call, lat, lon, ts in stations
            if not DMR.fullmatch(call.upper().split("-")[0]) and not RADIO.fullmatch(call.upper()) and OPERATOR.fullmatch(f"{call.upper()}/{'!' * 8}0")]


def quake_records(quakes: Iterable, now: float) -> List[str]:
    out = []
    for q in quakes:
        if q.lat is not None:
            place = re.sub(r"[^A-Za-z0-9().'-]+", "_", unicodedata.normalize("NFKD", q.place).encode("ascii", "ignore").decode())[:28].strip("_")
            out.append(f"{base36(round(q.ts), 6)}/{_place(q.lat, q.lon)}{q.mag:.1f}" + ("" if q.depth is None else f"p{round(q.depth)}") + (f"_{place}" if place else ""))
    return out


# ---- le due parti

GRAVE = {"first": 1, "second": 2}


def _value(kind: str, item):
    """Che cosa deve cambiare perché una voce sia una novità."""
    return (item.ts, item.level, item.state) if kind == RIVERS else item[3] if kind == OPERATORS else (item.first, item.second) if kind == LIMITS else True


class Bridge:
    """Stazione ponte: decide che cosa mandare e in che ordine."""

    def __init__(self, sender: str, key: str, size: int = SIZE, full_every: float = 3600.0):
        self.sender, self.key, self.size, self.full_every = sender.upper(), check_key(key), size, full_every
        self._sent: Dict[tuple, tuple] = {}  # (tipo, nome) -> (quando, valore)
        self._full, self._stamp = 0.0, 0
        self._recent: Dict[Tuple[str, int, int], bytes] = {}

    def raised(self, rivers: Iterable) -> bool:
        """Un fiume ha superato una soglia e non lo si è ancora detto."""
        return any(GRAVE.get(r.state, 0) > GRAVE.get(self._sent.get((RIVERS, r.code), (0, (0, 0, "")))[1][2], 0) for r in rivers if r.level is not None)

    def compose(self, now: float, rivers=(), operators=(), quakes=()) -> List[bytes]:
        """Un bollettino: prima le soglie superate, poi operatori, fiumi cambiati e terremoti. Ogni ora tutto, con le soglie. Le superate si ripetono in fondo."""
        rivers = [r for r in rivers if r.level is not None]
        full = now - self._full >= self.full_every
        urgent = sorted((r for r in rivers if r.state in GRAVE), key=lambda r: -GRAVE[r.state])
        old = lambda r: self._sent.get((RIVERS, r.code), (0, (0, None, None)))[1][1:]
        rest = [r for r in rivers if r.state not in GRAVE and (full or old(r) != (r.level, r.state))]
        if full:
            self._full = now
        packets = self._emit(now, {RIVERS: urgent + rest, OPERATORS: list(operators), QUAKES: list(quakes), LIMITS: rivers if full else []})
        return packets + packets[:1] if urgent else packets

    def stream(self, now: float, rivers=(), operators=(), quakes=(), most: int = 20) -> List[bytes]:
        """Tempo reale: al massimo `most` pacchetti pieni. Prima le novità, poi a rotazione ciò che non si manda da più tempo: chi si collega
        adesso, o ha perso qualcosa, riceve tutto in pochi giri senza chiederlo."""
        turn = []
        rivers = [r for r in rivers if r.level is not None]
        for kind, items in ((RIVERS, rivers), (OPERATORS, operators), (QUAKES, quakes), (LIMITS, [r for r in rivers if r.first is not None or r.second is not None])):
            for item in items:
                when, value = self._sent.get((kind, _name(kind, item)), (0.0, None))
                new = value != _value(kind, item)
                if kind == RIVERS and item.state in GRAVE:  # le superate tornano almeno ogni minuto
                    rank = 0 if value is None or value[1:] != (item.level, item.state) else 1 if now - when >= 60 else 5
                else:
                    rank = {OPERATORS: 2, RIVERS: 3, QUAKES: 3, LIMITS: 4}[kind] if new else 5
                turn.append((rank, when + 600 * (kind == LIMITS and not new), len(turn), kind, item))  # le soglie non cambiano quasi mai: più di rado
        turn.sort(key=lambda t: t[:3])
        take = min(len(turn), most * self.size // 9)
        while take:
            chosen: Dict[str, list] = {}
            for _, _, _, kind, item in turn[:take]:
                chosen.setdefault(kind, []).append(item)
            packets = self._emit(now, chosen, most)
            if packets is not None:
                return packets
            take = take * 19 // 20
        return []

    def _emit(self, now: float, chosen: Dict[str, list], most: Optional[int] = None) -> Optional[List[bytes]]:
        """None se servono più di `most` pacchetti: allora non si segna niente come mandato."""
        stamp = max(int(now), self._stamp + 1)
        head, floods = river_records(chosen.get(RIVERS, []), stamp)
        records = {RIVERS: floods, OPERATORS: operator_records(chosen.get(OPERATORS, []), stamp), QUAKES: quake_records(chosen.get(QUAKES, []), stamp), LIMITS: limit_records(chosen.get(LIMITS, []))}
        done = {kind: pack(kind, stamp, found, self.sender, self.key, head if kind == RIVERS else "", self.size) for kind, found in records.items()}
        if most is not None and sum(map(len, done.values())) > most:
            return None
        self._stamp = stamp
        for kind, items in chosen.items():
            self._sent.update({(kind, _name(kind, item)): (now, _value(kind, item)) for item in items})
        self._recent = {k: v for k, v in self._recent.items() if k[1] > stamp - 3600}
        self._recent.update({(kind, stamp, n): info for kind, packets in done.items() for n, info in enumerate(packets, 1)})
        return [*done[RIVERS][:1], *done[OPERATORS], *done[RIVERS][1:], *done[QUAKES], *done[LIMITS]]

    def again(self, info: bytes, sender: str) -> List[bytes]:
        """I pacchetti chiesti da una centrale, se sono dell'ultima ora."""
        packet = read(info, sender, self.key)
        if packet.kind != ASK:
            return []
        asked = [re.fullmatch(r"([A-Z])([0-9a-z]{6})([1-9a-z]+)", r) for r in packet.records]
        wanted = [(m[1], int(m[2], 36), int(n, 36)) for m in asked if m for n in m[3]]
        return [self._recent[k] for k in dict.fromkeys(wanted) if k in self._recent]


def _name(kind: str, item):
    return item[0] if kind == OPERATORS else (round(item.ts), item.lat) if kind == QUAKES else item.code


class Central:
    """Centrale: unisce ciò che arriva. Vale sempre il dato più recente, quindi un vecchio pacchetto ritrasmesso da altri non cambia nulla."""

    def __init__(self, sender: str, key: str):
        self.sender, self.key = sender.upper(), check_key(key)
        self.rivers: Dict[str, dict] = {}
        self.limits: Dict[str, dict] = {}
        self.operators: Dict[str, dict] = {}  # "listed": l'ultimo bollettino che ne parla
        self.quakes: Dict[tuple, dict] = {}
        self.heard: Optional[int] = None  # ora dell'ultimo bollettino, secondo il ponte
        self.bridge = ""  # chi l'ha mandato
        self.refused: Counter = Counter()
        self._parts: Dict[Tuple[str, int], Tuple[int, set]] = {}

    def receive(self, info: bytes, sender: str) -> bool:
        if not info.startswith(START.encode()):
            return False
        try:
            packet = read(info, sender, self.key)
            changes = self._read(packet)  # tutto o niente
        except (Invalid, ValueError) as error:
            self.refused[str(error) if isinstance(error, Invalid) else "contenuto sbagliato"] += 1
            return False
        if packet.kind == ASK:  # un'altra centrale: non è per noi
            return False
        for known, name, data in changes:
            if name not in known or known[name]["ts"] < data["ts"]:
                known[name] = {**known.get(name, {}), **data}
            if known is self.operators:
                known[name]["listed"] = max(known[name].get("listed", 0), packet.stamp)
        if packet.stamp >= (self.heard or 0):
            self.heard, self.bridge = packet.stamp, sender.upper()
        self._parts.setdefault((packet.kind, packet.stamp), (packet.total, set()))[1].add(packet.part)
        self._parts = {k: v for k, v in self._parts.items() if k[1] > self.heard - 3600}
        return True

    def _read(self, packet: Packet) -> list:
        def match(pattern, text):
            found = pattern.fullmatch(text)
            if not found:
                raise Invalid("voce che non si capisce")
            return found
        stamp, records, out = packet.stamp, packet.records, []
        if packet.kind == RIVERS:
            common = int(match(re.compile(r"\*(\d+)"), records[0])[1])
            for m in (match(RIVER, r) for r in records[1:]):
                taken = (stamp - (common if m[5] is None else int(m[5])) * 60) // 60 * 60  # le misure sono al minuto
                out.append((self.rivers, _uncode(m[1]), {"ts": taken, "level": int(m[3]) / 100, "state": NAMES[m[2]], "change1": None if m[4] is None else int(m[4]) / 100}))
        elif packet.kind == LIMITS:
            for m in (match(LIMIT, r) for r in records):
                out.append((self.limits, _uncode(m[1]), {"ts": stamp, "first": int(m[2]) / 100 if m[2] else None, "second": int(m[3]) / 100 if m[3] else None}))
        elif packet.kind == OPERATORS:
            for m in (match(OPERATOR, r) for r in records):
                lat, lon = _unplace(m[2])
                out.append((self.operators, m[1], {"ts": stamp - int(m[3]), "lat": lat, "lon": lon}))
        elif packet.kind == QUAKES:
            for m in (match(QUAKE, r) for r in records):
                lat, lon = _unplace(m[2])
                when = int(m[1], 36)
                out.append((self.quakes, (when, round(lat, 1), round(lon, 1)), {"ts": when, "lat": lat, "lon": lon, "mag": float(m[3]), "depth": int(m[4]) if m[4] else None, "place": (m[5] or "").replace("_", " ")}))
        return out  # un tipo che non si conosce, di una versione futura, si ignora

    def missing(self) -> Dict[Tuple[str, int], List[int]]:
        """Pacchetti persi dell'ultimo bollettino di ogni tipo. Uno perso per intero non si può sapere: arriva il prossimo."""
        parts = dict(self._parts)  # la pagina lo chiede mentre arrivano altri pacchetti
        last = {kind: max(m for k, m in parts if k == kind) for kind, _ in parts}
        lost = {(k, m): sorted(set(range(1, parts[k, m][0] + 1)) - parts[k, m][1]) for k, m in last.items()}
        return {k: v for k, v in lost.items() if v}

    def ask(self, now: float) -> List[bytes]:
        """La richiesta dei pacchetti persi, da trasmettere al ponte."""
        records = [f"{kind}{base36(stamp, 6)}" + "".join(map(base36, parts)) for (kind, stamp), parts in self.missing().items()]
        return pack(ASK, now, records, self.sender, self.key)

    def saved(self) -> dict:
        return {"rivers": self.rivers, "limits": self.limits, "heard": self.heard, "bridge": self.bridge}

    def load(self, saved: Optional[dict]) -> None:
        if saved:
            self.rivers, self.limits, self.heard, self.bridge = (saved[k] for k in ("rivers", "limits", "heard", "bridge"))


def seconds(packets: List[bytes], speed: int, delay: float = 0.5) -> float:
    """Durata in aria, stimata: una sola trasmissione, con indirizzi, controllo e circa il 3% di bit aggiunti dall'AX.25."""
    return delay + sum((len(p) + 16 + 2 + 2 + 2) * 8 * 1.03 / speed for p in packets) if packets else 0.0
