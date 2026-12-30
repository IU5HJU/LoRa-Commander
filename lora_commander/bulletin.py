"""Bollettini via radio fra centrale operativa e comando avanzato: ognuno manda ciò che sa (Bridge) e unisce ciò che riceve (Central). Formato in docs/bollettini.md.

Qui c'è solo il formato: nessuna trasmissione. Ogni pacchetto è testo leggibile, sta in un pacchetto AX.25 e vale da solo: chi ne perde uno perde
solo le voci scritte lì, e quelle che ha restano, con la loro ora. La firma dice chi l'ha scritto, non nasconde nulla."""
from __future__ import annotations

import base64
import hashlib
import hmac
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

from .clock import TOLERANCE
from .events import DMR, RADIO, base
from .points import KINDS as POINT_KINDS, point_time

START = "{{1"  # APRS: "{{" è il formato libero sperimentale, che gli altri programmi ignorano; 1 = versione di questo formato
SIZE = 200  # byte per pacchetto: più lunghi si perdono di più
SIGN = 11  # caratteri della firma: 64 bit
PARTS = 35
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
RIVERS, LIMITS, OPERATORS, QUAKES, ASK = "F", "S", "O", "T", "R"
SUMMARY = "H"  # che cosa si è ricevuto dall'altro, in un pacchetto solo in fondo a ogni bollettino
EVENT, POINTS, MESSAGES, WEATHER, ROADS, VOLCANOES, STATIONS, RADIOS = "E", "P", "M", "W", "A", "V", "N", "D"
# Che cosa si può mandare, con il nome usato nei dati e nella pagina Motore. Le soglie partono con i fiumi.
KINDS = {"event": EVENT, "operators": OPERATORS, "dmr": RADIOS, "messages": MESSAGES, "points": POINTS, "roads": ROADS, "rivers": RIVERS, "weather": WEATHER,
         "volcanoes": VOLCANOES, "quakes": QUAKES, "limits": LIMITS, "stations": STATIONS}
STATES = {"": "=", "below": ".", "first": "!", "second": "#"}
NAMES = {mark: state for state, mark in STATES.items()}
HEAD = re.compile(r"\{\{1([A-Z])([0-9a-z]{6})([1-9a-z])([1-9a-z]) ")
RIVER = re.compile(r"([0-9a-z]+|~[^ =.!#]+)([=.!#])(-?\d+)([+-]\d+)?(?:@(\d+))?")
LIMIT = re.compile(r"([0-9a-z]+|~[^ :]+):(-?\d*):(-?\d*)")
CALL = r"[A-Z0-9]{3,10}(?:-[A-Z0-9]{1,2})?"
DMR_ID = r"(?:[A-Z0-9]{3,10}-)?DMR\d{1,8}(?:G\d{1,2})?"
RADIO_DMR = re.compile(rf"({DMR_ID})/([!-{{]{{8}})(?:(\d+)(?:-(\d+))?|\?)_([^|]*)\|(\S*)")
OPERATOR = re.compile(rf"({CALL})/([!-{{]{{8}})(\d+)(?:-(\d+))?")
QUAKE = re.compile(r"([0-9a-z]{6})/([!-{]{8})(\d+\.\d)(?:p(\d+))?(x)?(\?)?(?:_(\S*))?")
SHEET = re.compile(r"([0-9a-z]+)/([0-9a-z]{6})([+-])_(\S+)")
MEMBER = re.compile(rf"=({CALL}|{DMR_ID})(?::({CALL}(?:,{CALL})*))?|\+([0-9a-z]+|~\S+)|\*")
POINT = re.compile(r"([0-9a-z]+)\.([0-9a-z]+)/([!-{]{8})([a-z])([0-9a-z]{6})(?:(-)|_([^|]+)\|(\S*))")
MESSAGE = re.compile(r"([0-9a-z]{6})/([A-Z0-9-]{1,12})>([A-Z0-9*-]{0,12})\|(\S+)")
MEASURE = re.compile(rf"({CALL})/([!-{{]{{8}})(\d+)((?:[a-zA-Z]-?\d+)+)(?:_(\S*))?")
ROAD = re.compile(r"([0-9a-z]{6})_(\S+)")
NOTICE = re.compile(r"([0-9a-z]{6})/([!-{]{8})([gyor])([acn])(x?)(\??)_(\S+)")
MEMORY = re.compile(r"([0-9a-z]{4})/([0-9a-z]{6}|-)(\?)?")
HELD = re.compile(r"([0-9a-z]{6}):((?:[A-Z][1-9a-z]*)+)")
SAME = re.compile(r"=([A-Za-z0-9+/]{5}):(\d+(?:,\d+){0,2}):([A-Za-z0-9+/]+)")
SIX = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
FIELDS = {"t": "temp", "h": "humidity", "r": "rain", "R": "rain_day", "w": "wind", "g": "gust", "d": "wind_dir", "p": "pressure", "q": "pressure_local"}  # in decimi
MARKS = dict(zip(POINT_KINDS, "bcaxfkdo"))
COLORS, SAYS = {"green": "g", "yellow": "y", "orange": "o", "red": "r"}, {"aviation": "a", "civil": "c", "": "n"}
NOWHERE = "!" * 8  # posizione sconosciuta
ROOM = 170  # caratteri di una voce con un testo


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


def _place(lat: Optional[float], lon: Optional[float]) -> str:
    """Come nelle posizioni compresse dell'APRS: 8 caratteri, precisione migliore di un metro."""
    return NOWHERE if lat is None or lon is None else _base91(380926 * (90 - lat)) + _base91(190463 * (180 + lon))


def _unplace(text: str) -> Tuple[Optional[float], Optional[float]]:
    if text == NOWHERE:
        return None, None
    y, x = (sum((ord(c) - 33) * 91 ** (3 - i) for i, c in enumerate(part)) for part in (text[:4], text[4:]))
    lat, lon = 90 - y / 380926, x / 190463 - 180
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise Invalid("posizione impossibile")
    return round(lat, 5), round(lon, 5)


def _word(text: Optional[str]) -> str:
    """Un testo in una voce: senza accenti, con _ al posto degli spazi."""
    plain = unicodedata.normalize("NFKD", (text or "").replace("’", "'").replace("€", "EUR")).encode("ascii", "ignore").decode()
    return re.sub(r"[^!-~]+", "", "_".join(plain.replace("_", "-").replace("|", "/").split()))


def _say(start: str, *texts: Optional[str]) -> str:
    """start e i testi, divisi da |. Se non ci stanno si accorcia il più lungo: finisce con tre puntini."""
    words = [_word(t) for t in texts]
    over = len(start) + sum(map(len, words)) + len(words) - 1 - ROOM
    if over > 0:
        longest = max(range(len(words)), key=lambda i: len(words[i]))
        words[longest] = words[longest][:-over - 3] + "..."
    return start + "|".join(words)


def _text(word: str) -> str:
    return word.replace("_", " ")


def is_dmr(call: str) -> bool:
    """Le radio DMR hanno voci loro, con il nome e il gruppo (radio_records)."""
    return bool(DMR.fullmatch(call.upper().split("-")[0]) or RADIO.fullmatch(call.upper()))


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


def paginate(records: Iterable[str], first: str = "", size: int = SIZE) -> List[List[str]]:
    parts: List[List[str]] = []
    room, used = size - 13 - 1 - SIGN - (len(first) + 1 if first else 0), 0
    for record in records:
        if len(record) > room:
            raise ValueError(f"voce troppo lunga: {record[:30]}")
        if not parts or used + len(record) > room:
            parts.append([])
            used = 0
        parts[-1].append(record)
        used += len(record) + 1
    return parts


def pack(kind: str, now: float, records: Iterable[str], sender: str, key: bytes, first: str = "", size: int = SIZE) -> List[bytes]:
    """Divide le voci in pacchetti che valgono ognuno da solo; first si ripete in tutti."""
    parts = paginate(records, first, size)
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


def operator_records(stations: Iterable[tuple], now: float) -> List[str]:
    """(nominativo, lat, lon, ora) e, se diversa, l'ora della posizione. Senza posizione si sa almeno che si è sentito."""
    out = []
    for call, lat, lon, ts, *located in stations:
        older = round(ts - located[0]) if located and located[0] and lat is not None else 0
        record = f"{call.upper()}/{_place(lat, lon)}{max(0, round(now - ts))}" + (f"-{older}" if older > 0 else "")
        if not is_dmr(call) and OPERATOR.fullmatch(record):
            out.append(record)
    return out


def radio_records(radios: Iterable[tuple], now: float) -> List[str]:
    """(come si chiama nell'evento, lat, lon, ora o 0 se non si è sentita, ora della posizione, nome, gruppo). La frequenza non parte mai: non serve."""
    out = []
    for call, lat, lon, ts, located, name, group in radios:
        older = round(ts - located) if ts and located and lat is not None else 0
        age = f"{max(0, round(now - ts))}" + (f"-{older}" if older > 0 else "") if ts else "?"
        out.append(f"{call.upper()}/{_place(lat, lon)}{age}_{_word(name)[:20]}|{_word(group)[:20]}")
    return [r for r in out if RADIO_DMR.fullmatch(r)]


def _measure(code: str, level: float, state: str, change: Optional[float]) -> str:
    return f"{code}{STATES[state]}{round(level * 100)}" + ("" if change is None else f"{round(change * 100):+d}")


def _digest(lines: Iterable[str]) -> str:
    return base64.b64encode(hashlib.sha256(" ".join(lines).encode()).digest()[:6]).decode()[:5]


def same_record(marks: Dict[str, tuple], now: float) -> str:
    """«Questi fiumi non sono cambiati, la misura è di N minuti fa»: marks è codice -> (ora della misura, com'è scritta) o None se non si può dire.
    Due bit per idrometro, in ordine di codice: 0 = non si dice, 1-3 = una delle tre età più comuni. L'impronta serve a chi riceve
    per essere sicuro che i suoi dati siano proprio questi: se non lo sono non tocca niente."""
    codes = sorted(marks)
    ages = {c: max(0, int((now - marks[c][0]) // 60)) for c in codes if marks[c]}
    common = [age for age, _ in Counter(ages.values()).most_common(3)]
    if not common:
        return ""
    classes = [common.index(ages[c]) + 1 if ages.get(c) in common else 0 for c in codes]
    padded = classes + [0] * (-len(classes) % 3)
    text = "".join(SIX[a * 16 + b * 4 + c] for a, b, c in zip(*[iter(padded)] * 3))
    return f"={_digest(marks[c][1] if k else c for c, k in zip(codes, classes))}:{','.join(map(str, common))}:{text}"


@dataclass
class Sheet:
    """L'evento aperto da chi manda: chi ne fa parte, con gli apparati seguiti, e gli idrometri scelti. id e opened sono quelli con cui lo conosce anche l'altro."""
    id: int
    opened: float
    name: str
    members: Dict[str, List[str]]
    rivers: List[str]
    closed: bool = False


def event_records(sheets: Iterable[Sheet]) -> Tuple[str, List[str]]:
    for e in sheets:  # uno solo
        out = [f"={c.upper()}" + (":" + ",".join(d) if d else "") for c, d in e.members.items()] + ["+" + _code(c) for c in e.rivers]
        return f"{base36(e.id)}/{base36(int(e.opened), 6)}{'-' if e.closed else '+'}_{_word(e.name)[:50] or '-'}", out or ["*"]
    return "", []


def point_records(points: Iterable) -> List[str]:
    """Anche quelli tolti, senza il testo: l'altro deve saperlo. id: il numero uguale dappertutto (storage.shared_points)."""
    out = []
    for p in points:
        start = f"{base36(p.event_id)}.{base36(p.id)}/{_place(p.lat, p.lon)}{MARKS[p.kind]}{base36(int(point_time(p)), 6)}"
        out.append(start + "-" if p.removed else _say(start + "_", p.name or "-", p.note))
    return out


def message_records(messages: Iterable) -> List[str]:
    out = [_say(f"{base36(int(m.ts), 6)}/{m.sender.upper()}>{(m.recipient or '').upper()}|", m.text) for m in messages]
    return [r for r in out if MESSAGE.fullmatch(r)]


def weather_records(readings: Iterable[tuple], now: float) -> List[str]:
    """(misura, lat, lon)."""
    out = []
    for w, lat, lon in readings:
        values = "".join(f"{letter}{round(getattr(w, name) * 10)}" for letter, name in FIELDS.items() if getattr(w, name) is not None)
        record = f"{w.station.upper()}/{_place(lat, lon)}{max(0, round(now - w.ts))}{values}" + (f"_{_word(w.place)[:30]}" if w.place else "")
        if values and MEASURE.fullmatch(record):
            out.append(record)
    return out


def road_records(roads: Iterable) -> List[str]:
    """Il testo del messaggio com'era: la centrale lo legge con le stesse regole."""
    return [_say(f"{base36(int(r.ts), 6)}_", r.text) for r in roads if _word(r.text)]


def volcano_records(notices: Iterable) -> List[str]:
    return [f"{base36(int(n.ts), 6)}/{_place(n.lat, n.lon)}{COLORS[n.color]}{SAYS[n.kind]}{'x' * n.drill}{'' if n.time_known else '?'}_{_word(n.volcano)[:40]}" for n in notices]


def quake_records(quakes: Iterable, now: float) -> List[str]:
    out = []
    for q in quakes:
        if q.lat is not None:
            place = re.sub(r"[^A-Za-z0-9().'-]+", "_", unicodedata.normalize("NFKD", q.place).encode("ascii", "ignore").decode())[:28].strip("_")
            out.append(f"{base36(round(q.ts), 6)}/{_place(q.lat, q.lon)}{q.mag:.1f}" + ("" if q.depth is None else f"p{round(q.depth)}") + "x" * q.drill + "?" * (not q.time_known) + (f"_{place}" if place else ""))
    return out


def records(kind: str, items: list, now: float) -> Tuple[str, List[str]]:
    """L'intestazione da ripetere in ogni pacchetto, se c'è, e le voci."""
    if kind == RIVERS:
        return river_records(items, now)
    if kind == EVENT:
        return event_records(items)
    make = {LIMITS: limit_records, POINTS: point_records, MESSAGES: message_records, ROADS: road_records, VOLCANOES: volcano_records}
    return "", make[kind](items) if kind in make else {OPERATORS: operator_records, STATIONS: operator_records, RADIOS: radio_records, QUAKES: quake_records, WEATHER: weather_records}[kind](items, now)


# ---- le due parti

PATIENCE = 2400.0  # senza un riassunto dell'altro da tanto, non si sa più che cosa ha: ogni ora tutto
RADIOS_EVERY = 1700.0  # una radio ferma che non è dell'evento: può esserlo dall'altra parte, dove dopo 40 minuti non sarebbe più verificabile
KNOWN_AGE = 12 * 3600.0
GRAVE = {"first": 1, "second": 2}
NEW = {EVENT: 1, OPERATORS: 2, RADIOS: 2, MESSAGES: 2, POINTS: 3, ROADS: 3, RIVERS: 3, QUAKES: 3, VOLCANOES: 3, WEATHER: 4, LIMITS: 4, STATIONS: 4}  # Tempo Reale: precedenza delle novità
RARE = {LIMITS: 600, QUAKES: 300, VOLCANOES: 300, STATIONS: 300}  # secondi: ciò che non cambia quasi mai, o conta meno, si ripete più di rado


def _value(kind: str, item):
    """Che cosa deve cambiare perché una voce sia una novità."""
    if kind == RIVERS:
        return item.ts, item.level, item.state, None if item.change1 is None else round(item.change1 * 100)
    if kind in (OPERATORS, STATIONS):
        return item[3]
    if kind == RADIOS:
        return item[3], *item[5:]
    if kind == LIMITS:
        return item.first, item.second
    if kind == EVENT:
        head, found = event_records([item])
        return head, tuple(found)
    if kind == POINTS:
        return point_time(item)
    if kind == WEATHER:  # le stazioni ripetono spesso la stessa misura: basta ogni mezz'ora
        return item[0].ts // 1800, *(getattr(item[0], f) for f in FIELDS.values())
    return item.ts if kind == ROADS else item.color if kind == VOLCANOES else True


def _frozen(value):
    """Come prima di passare dal JSON, che al posto delle tuple mette elenchi."""
    return tuple(map(_frozen, value)) if isinstance(value, list) else value


def _lists(data: dict) -> Dict[str, list]:
    """I dati per tipo, nell'ordine in cui contano."""
    unknown = set(data) - set(KINDS)
    if unknown:
        raise TypeError(f"dati sconosciuti: {unknown}")
    lists = {kind: list(data.get(name, ())) for name, kind in KINDS.items()}
    lists[RIVERS] = [r for r in lists[RIVERS] if r.level is not None]
    lists[LIMITS] = [r for r in lists[RIVERS] if r.first is not None or r.second is not None]
    return lists


class Bridge:
    """Chi manda: decide che cosa e in che ordine."""

    def __init__(self, sender: str, key: str, size: int = SIZE, full_every: float = 3600.0):
        self.sender, self.key, self.size, self.full_every = sender.upper(), check_key(key), size, full_every
        self._sent: Dict[tuple, tuple] = {}  # (tipo, nome) -> (quando, valore)
        self._full, self._stamp = 0.0, 0
        # Dal riassunto dell'altro (heard): ciò che si è mandato e non si sa se è arrivato, e ciò che è arrivato di sicuro.
        self._wait: Dict[tuple, tuple] = {}  # (tipo, nome) -> (tipo, bollettino, pacchetti)
        self._held: Dict[tuple, tuple] = {}  # (tipo, nome) -> (bollettino, valore)
        self._memory: Optional[str] = None  # quale archivio ha l'altro: se cambia, il suo è vuoto
        self._event = None
        self._doubt = 0.0
        self.answered = 0.0  # ora dell'ultimo riassunto dell'altro
        self.report: Optional[dict] = None  # com'era: per la pagina
        self.noisy = 0.0  # l'ultima volta che si è perso qualcosa, da una parte o dall'altra: per un'ora si ripete ciò che conta di più
        self._recent: Dict[Tuple[str, int, int], bytes] = {}

    def raised(self, rivers: Iterable, points: Iterable = ()) -> bool:
        """Un fiume ha superato una soglia, o un punto è stato messo, cambiato o tolto a mano, e non lo si è ancora detto."""
        if any(self._sent.get((POINTS, p.id), (0, None))[1] != _value(POINTS, p) for p in points):
            return True
        return any(GRAVE.get(r.state, 0) > GRAVE.get(self._sent.get((RIVERS, r.code), (0, (0, 0, "")))[1][2], 0) for r in rivers if r.level is not None)

    def known(self, now: float, **data) -> None:
        """Voci che l'altro ci ha detto, uguali: non sono novità, ma tornano nell'invio completo. Se ha perso l'archivio le ritrova."""
        for kind, items in _lists(data).items():
            for item in items:
                key, value = (kind, _name(kind, item)), _value(kind, item)
                if self._sent.get(key, (0, None))[1] != value:
                    self._sent[key] = (now, value)

    def compose(self, now: float, rivers=(), operators=(), quakes=(), most: int = 10_000, **more) -> List[bytes]:
        """Un bollettino: prima le soglie superate, che si ripetono in fondo, poi nell'ordine di KINDS ciò che è cambiato. Ogni ora tutto.
        Al massimo `most` pacchetti: ciò che non ci sta parte con il prossimo."""
        lists = _lists({"rivers": rivers, "operators": operators, "quakes": quakes, **more})
        self._refresh(now, lists)
        full = now - self._full >= self.full_every and now - self.answered >= PATIENCE  # chi risponde dice da sé che cosa gli manca
        if full:
            self._full = now
        followed = {call for sheet in lists[EVENT] for call in sheet.members}
        def due(kind, item):
            when, value = self._sent.get((kind, _name(kind, item)), (0.0, None))
            if kind == RADIOS and (not lists[EVENT] or base(item[0]) in followed or now - when >= RADIOS_EVERY):
                return True  # chi legge deve sapere che la si cerca ancora: vedi hub._lost
            if kind == OPERATORS or kind == RIVERS and item.state in GRAVE or full or value is None or when < self._full:
                return True
            new = _value(kind, item)
            if kind == RIVERS and now - when >= self.full_every:  # né rimandato né confermato (tell)
                return True
            return value[1:] != new[1:] if kind == RIVERS else value != new  # una misura uguale a prima non è una novità
        chosen, stamp = {}, max(int(now), self._stamp + 1)
        urgent = sorted((r for r in lists[RIVERS] if r.state in GRAVE), key=lambda r: -GRAVE[r.state])
        most -= 2 * bool(urgent)  # la prima, e la sua ripetizione
        for kind, items in lists.items():
            items = [i for i in items if due(kind, i) and not (kind == RIVERS and i.state in GRAVE)]
            items.sort(key=lambda i: self._sent.get((kind, _name(kind, i)), (0.0,))[0])  # prima chi aspetta da più tempo
            items = urgent + items if kind == RIVERS else items
            pages = self._pages(kind, items, stamp)
            while pages > min(most, PARTS) and items:
                items = items[:len(items) * 9 // 10]
                pages = self._pages(kind, items, stamp)
            most, chosen[kind] = most - pages, items
        packets = self._emit(now, chosen)
        people = [p for p in packets if p[3:4].decode() in (OPERATORS, RADIOS)] if now - self.noisy < 3600 else []
        return packets + people * (len(people) <= 3) + packets[:1] * bool(urgent)

    def stream(self, now: float, rivers=(), operators=(), quakes=(), most: int = 20, **more) -> List[bytes]:
        """Tempo reale: al massimo `most` pacchetti pieni. Prima le novità, poi a rotazione ciò che non si manda da più tempo: chi si collega
        adesso, o ha perso qualcosa, riceve tutto in pochi giri senza chiederlo."""
        turn = []
        for kind, items in _lists({"rivers": rivers, "operators": operators, "quakes": quakes, **more}).items():
            for item in items:
                when, value = self._sent.get((kind, _name(kind, item)), (0.0, None))
                new = value != _value(kind, item)
                if kind == RIVERS and item.state in GRAVE:  # le superate tornano almeno ogni minuto
                    rank = 0 if value is None or value[1:3] != (item.level, item.state) else 1 if now - when >= 60 else 5
                else:
                    rank = NEW[kind] if new else 5
                turn.append((rank, when + (0 if new else RARE.get(kind, 0)), len(turn), kind, item))
        turn.sort(key=lambda t: t[:3])
        take = min(len(turn), most * self.size // 9)
        while take:
            chosen: Dict[str, list] = {}
            for _, _, _, kind, item in turn[:take]:
                chosen.setdefault(kind, []).append(item)
            if sum(pages := [self._pages(kind, items, now) for kind, items in chosen.items()]) <= most and max(pages) <= PARTS:
                return self._emit(now, chosen)
            take = take * 19 // 20
        return []

    def sizes(self, now: float, **data) -> Dict[str, dict]:
        """Quante voci, pacchetti e byte servono per mandare tutto, tipo per tipo."""
        out = {}
        for kind, items in _lists(data).items():
            head, found = records(kind, items, now)
            pages = self._pages(kind, items, now)
            out[kind] = {"items": len(items), "packets": pages, "size": sum(len(r) + 1 for r in found) + pages * (25 + len(head))}
        return out

    def _pages(self, kind: str, items: list, now: float) -> int:
        head, found = records(kind, items, now)
        return len(paginate(found, head, self.size))

    def _emit(self, now: float, chosen: Dict[str, list]) -> List[bytes]:
        stamp, done = max(int(now), self._stamp + 1), {}
        for kind in KINDS.values():
            head, found = records(kind, chosen.get(kind, []), stamp)
            done[kind] = pack(kind, stamp, found, self.sender, self.key, head, self.size)
        self._stamp = stamp
        for kind, items in chosen.items():
            parts, done_parts = self._parts(kind, items, stamp), len(done[kind])
            for item, part in zip(items, parts):
                key = kind, _name(kind, item)
                self._sent[key] = (now, _value(kind, item))
                if part:
                    self._wait[key] = (kind, stamp, tuple(range(1, done_parts + 1)) if kind == EVENT else (part,))
        self._recent = {k: v for k, v in self._recent.items() if k[1] > stamp - 3600}
        self._recent.update({(kind, stamp, n): info for kind, packets in done.items() for n, info in enumerate(packets, 1)})
        return [*done[RIVERS][:1], *(p for kind, packets in done.items() for p in (packets[1:] if kind == RIVERS else packets))]

    def _parts(self, kind: str, items: list, now: float) -> List[int]:
        """In quale pacchetto sta ogni voce; 0 se non si può scrivere."""
        head, found = records(kind, items, now)
        if kind == EVENT:
            return [1] * len(items)
        pages = iter([number for number, page in enumerate(paginate(found, head, self.size), 1) for _ in page])
        if len(found) == len(items):
            return list(pages)
        return [next(pages) if records(kind, [item], now)[1] else 0 for item in items]

    # ---- il riassunto dell'altro: che cosa ha ricevuto

    def heard(self, answer: dict, now: float) -> int:
        """L'altro ha detto che cosa ha ricevuto da noi (Central.summary). Ciò che gli manca torna fra le novità. Quante voci sono."""
        got = {(kind, stamp): parts for stamp, kinds in answer["held"].items() for kind, parts in kinds.items()}
        new, last, lost = self._memory not in (None, answer["memory"]), answer["last"], 0
        self._memory, self.answered = answer["memory"], now
        if new:  # un altro archivio: ciò che aveva non c'è più, e nemmeno ciò che ci aveva detto lui
            self._held, self._full = {}, now
            self._sent = {k: (0.0, v[1]) for k, v in self._sent.items()}
        for key, (kind, stamp, parts) in self._wait.items():
            have, value = got.get((kind, stamp)), self._sent.get(key, (0, None))[1]
            if have is not None and (not have or have.issuperset(parts)):
                self._held[key] = (stamp, value)
                self._sent[key] = (self._sent.get(key, (0.0,))[0] or now, value)  # l'ora dell'invio, non della conferma
                continue
            old = self._held.get(key)
            if old and old[0] <= last and value is not None and (old[1][1:] == value[1:] if kind == RIVERS else old[1] == value):
                continue  # questo l'aveva già, dalla volta prima
            self._sent.pop(key, None)
            lost += 1
        self._wait = {}
        for key in [k for k, (stamp, _) in self._held.items() if stamp > last]:  # è tornato a una copia più vecchia
            del self._held[key]
            lost += self._sent.pop(key, None) is not None
        if answer["doubt"] and now - self._doubt >= self.full_every:  # i suoi fiumi non sono quelli che crediamo
            self._doubt = now
            for key in [k for k in self._sent if k[0] == RIVERS]:
                del self._sent[key]
                lost += 1
        if lost:
            self.noisy = now
        self.report = {"ts": now, "last": last, "lost": lost, "new": new}
        return lost + new

    def restart(self, now: float) -> None:
        """Il modem o il programma sono ripartiti. Ciò che non è stato confermato forse non è partito. Il resto l'altro ce l'ha: si aspetta un
        giro che risponda, e se tace si ricomincia da tutto."""
        for key in self._wait:
            self._sent.pop(key, None)
        self._wait, self._recent = {}, {}
        if self._held:
            self.answered = max(self.answered, now - PATIENCE + 1000)
            self._sent.update({k: (now, v[1]) for k, v in self._sent.items() if k[0] == RIVERS})
        else:
            self._sent, self._full, self.answered = {}, 0.0, 0.0

    def _refresh(self, now: float, lists: Dict[str, list]) -> None:
        """Due volte al giorno ogni cosa si ridice comunque. I fiumi hanno il loro controllo (tell)."""
        for key in [k for k, (when, _) in self._sent.items() if k[0] != RIVERS and when < now - KNOWN_AGE]:
            for known in (self._sent, self._held, self._wait):
                known.pop(key, None)
        event = next((i.id for i in lists[EVENT]), self._event)
        if self._event is not None and event != self._event:  # chi riceve tiene i punti di un evento solo
            for key in [k for k in self._sent if k[0] == POINTS]:
                del self._sent[key]
        self._event = event

    def tell(self, now: float, summary: Tuple[str, List[str]], rivers: Iterable = ()) -> List[bytes]:
        """In fondo a ogni bollettino, un pacchetto solo: che cosa si è ricevuto dall'altro, e quali fiumi non sono cambiati."""
        stamp, now_known, marks = max(int(now), self._stamp), {r.code: r for r in rivers if r.level is not None}, {}
        for (kind, code), (_, value) in self._sent.items():
            if kind == RIVERS:
                r = now_known.get(code)
                marks[code] = (r.ts, _measure(code, r.level, r.state, r.change1)) if r and value[1:] == _value(RIVERS, r)[1:] else None
        same, (head, held) = same_record(marks, stamp), summary
        if same and len(paginate([same], head, self.size)) == 1:
            for code, mark in marks.items():
                if mark:
                    self._sent[RIVERS, code] = (now, self._sent[RIVERS, code][1])
        else:
            same = ""
        out = [same] * bool(same)
        for record in held:  # dal più recente, finché ci stanno
            if len(paginate(out + [record], head, self.size)) > 1:
                break
            out.append(record)
        self._stamp = stamp
        return pack(SUMMARY, stamp, out or ["-"], self.sender, self.key, head, self.size) * (2 if now - self.noisy < 3600 else 1)

    def saved(self) -> dict:
        """Dopo un riavvio si riprende da qui, senza rimandare tutto."""
        return {"sent": [[k, *v] for k, v in list(self._sent.items())], "held": [[k, *v] for k, v in list(self._held.items())], "wait": list(self._wait), "full": self._full, "memory": self._memory, "event": self._event, "answered": self.answered, "stamp": self._stamp}

    def load(self, saved: Optional[dict]) -> None:
        if not saved:
            return
        sent, held = ({_frozen(k): (when, _frozen(v)) for k, when, v in saved[name]} for name in ("sent", "held"))
        wait = {_frozen(k): ("", 0, ()) for k in saved["wait"]}
        self._full, self._memory, self._event, self.answered, self._stamp = (saved[x] for x in ("full", "memory", "event", "answered", "stamp"))
        self._sent, self._held, self._wait = sent, held, wait

    def again(self, info: bytes, sender: str) -> List[bytes]:
        """I pacchetti chiesti dall'altro, se sono nostri e dell'ultima ora."""
        packet = read(info, sender, self.key)
        if packet.kind != ASK:
            return []
        asked = [re.fullmatch(r"([A-Z])([0-9a-z]{6})([1-9a-z]+)", r) for r in packet.records]
        wanted = [(m[1], int(m[2], 36), int(n, 36)) for m in asked if m for n in m[3]]
        return [self._recent[k] for k in dict.fromkeys(wanted) if k in self._recent]


def _name(kind: str, item):
    """Che cosa distingue una voce dalle altre dello stesso tipo."""
    if kind in (OPERATORS, STATIONS, RADIOS):
        return item[0]
    if kind in (EVENT, POINTS):
        return item.id
    if kind == QUAKES:
        return round(item.ts), item.lat
    if kind == WEATHER:
        return item[0].station, item[0].source, item[0].place
    if kind == MESSAGES:
        return int(item.ts), item.sender, item.recipient
    if kind == VOLCANOES:
        return item.volcano, item.kind, item.drill, int(item.ts)
    return (item.road, item.first) if kind == ROADS else item.code


class Central:
    """Chi riceve: unisce ciò che arriva. Vale sempre il dato più recente, quindi un vecchio pacchetto ritrasmesso da altri non cambia nulla."""

    def __init__(self, sender: str, key: str):
        self.sender, self.key = sender.upper(), check_key(key)
        self.rivers: Dict[str, dict] = {}
        self.limits: Dict[str, dict] = {}
        self.operators: Dict[str, dict] = {}  # "listed": l'ultimo bollettino che ne parla
        self.quakes: Dict[tuple, dict] = {}
        self.event: Optional[dict] = None  # l'evento aperto da chi manda; "gone" e "gone_rivers": chi ne ha tolto, e quando
        self.points: Dict[tuple, dict] = {}  # (evento, numero), anche quelli tolti; "by": chi l'ha detto
        self.messages: Dict[tuple, dict] = {}
        self.weather: Dict[tuple, dict] = {}
        self.roads: Dict[tuple, dict] = {}
        self.volcanoes: Dict[tuple, dict] = {}
        self.radios: Dict[str, dict] = {}  # radio DMR del gruppo: come gli operatori, più "name" e "group"
        self.stations: Dict[str, dict] = {}  # le altre stazioni
        self.fresh: list = []  # (tipo, nome) appena arrivati: li prende il nucleo (hub.Board.bulletin)
        self.heard: Optional[int] = None  # ora dell'ultimo bollettino
        self.stamp = 0  # la stessa, com'è scritta nel bollettino: l'orologio di chi l'ha mandato può essere sbagliato
        self.late: Optional[float] = None  # secondi fra quell'ora e la nostra
        self.slack = 0.0  # quanto può durare un bollettino: i pacchetti in fondo arrivano dopo. Lo mette la scheda
        self.origin = "dal ponte"  # da mostrare: lo mette la scheda, secondo la configurazione
        self.bridge = ""  # chi l'ha mandato
        self.refused: Counter = Counter()
        self._parts: Dict[Tuple[str, int], Tuple[int, set]] = {}
        self.memory = base36(random.randrange(36 ** 4), 4)  # a caso: un archivio nuovo si riconosce perché ne ha un altro
        self.answer: Optional[dict] = None  # che cosa ha ricevuto l'altro da noi: la scheda lo passa a chi manda (Bridge.heard)
        self._summary = b""
        self.doubt = False  # l'ultimo riassunto parlava di fiumi diversi dai nostri
        self._same: Optional[tuple] = None  # (bollettino, da che ora si contano le età, impronta, età, classi): in attesa dei pacchetti persi

    @property
    def skewed(self) -> bool:
        """I due orologi sono troppo diversi: «vale il più recente» non funziona più, quindi niente cambia da solo nell'evento."""
        return self.late is not None and self._skewed(self.late)

    def _skewed(self, late: float) -> bool:
        return not -TOLERANCE <= late <= TOLERANCE + self.slack

    def receive(self, info: bytes, sender: str, now: Optional[float] = None) -> bool:
        """now: la nostra ora. Se gli orologi sono diversi le età («sentito 5 minuti fa») si contano da qui, così un operatore che tace non sembra presente."""
        if not info.startswith(START.encode()):
            return False
        try:
            packet = read(info, sender, self.key)
            if now is not None and packet.kind != ASK and packet.stamp >= self.stamp:
                self.late = now - packet.stamp if packet.stamp > self.stamp or self.late is None else min(self.late, now - packet.stamp)
            # conta l'orologio dell'altro, non il ritardo di questo pacchetto: uno vecchio, rimandato perché si era perso, resta vecchio
            here = int(packet.stamp + self.late) if now is not None and self.skewed else packet.stamp
            changes = self._read(packet, here)  # tutto o niente
        except (Invalid, ValueError) as error:
            self.refused[str(error) if isinstance(error, Invalid) else "contenuto sbagliato"] += 1
            return False
        if packet.kind == ASK:  # riguarda chi manda (Bridge.again)
            return False
        self._parts.setdefault((packet.kind, packet.stamp), (packet.total, set()))[1].add(packet.part)
        if packet.kind == EVENT:
            self._sheet(packet, changes)
            changes = []
        if packet.kind == SUMMARY:
            if packet.stamp >= self.stamp:  # non uno vecchio, ritrasmesso
                (memory, last, doubt), held, same = changes
                if info != self._summary:  # se c'è disturbo arriva due volte
                    self.answer, self._summary = {"memory": memory, "last": last, "doubt": doubt, "held": held}, info
                self._same, self.doubt = same and (packet.stamp, here, *same), False
            changes = []
        for known, name, data in changes:
            if packet.kind == POINTS:
                data["by"] = sender.upper()
            if name not in known or known[name]["ts"] < data["ts"] or not known[name]["ts"]:
                known[name] = {**known.get(name, {}), **data}
                self.fresh.append((packet.kind, name))
            if known is self.operators or known is self.radios:
                known[name]["listed"] = max(known[name].get("listed", 0), here)
        if packet.stamp > self.stamp:
            self._forget(here)
        if packet.stamp >= self.stamp:
            self.stamp, self.heard, self.bridge = packet.stamp, here, sender.upper()
        self._parts = {k: v for k, v in self._parts.items() if k[1] > self.stamp - 3600}
        if self._same and packet.kind in (RIVERS, SUMMARY):
            self._unchanged()
        return True

    def _unchanged(self) -> None:
        """I fiumi che l'altro dice uguali prendono l'ora della misura nuova, ma solo se i nostri dati sono proprio quelli di cui parla."""
        stamp, here, digest, ages, text = self._same
        if stamp < self.stamp:
            self._same = None
            return
        codes, classes = sorted(self.rivers), [n >> shift & 3 for n in map(SIX.index, text) for shift in (4, 2, 0)]
        fits = -(-len(codes) // 3) == len(text) and max(classes) <= len(ages)
        chosen = list(zip(codes, classes)) if fits else []
        lines = [_measure(c, *(self.rivers[c][x] for x in ("level", "state", "change1"))) if k else c for c, k in chosen]
        self.doubt = not chosen or _digest(lines) != digest
        if not self.doubt:
            for code, k in chosen:
                if k:
                    self.rivers[code]["ts"] = max(self.rivers[code]["ts"], (here - ages[k - 1] * 60) // 60 * 60)
            self._same = None

    def summary(self) -> Tuple[str, List[str]]:
        """Che cosa abbiamo ricevuto dall'altro: quale archivio è questo, l'ora dell'ultimo bollettino, «?» se i fiumi non tornano; poi, dal più
        recente, i bollettini dell'ultima ora con i tipi arrivati interi, o i numeri dei pacchetti arrivati."""
        found: Dict[int, str] = {}
        for (kind, stamp), (total, parts) in sorted(dict(self._parts).items()):
            if kind not in (ASK, SUMMARY):
                found[stamp] = found.get(stamp, "") + kind + ("" if len(parts) == total else "".join(map(base36, sorted(parts))))
        return f"{self.memory}/{base36(self.stamp, 6) if self.stamp else '-'}" + "?" * (self.doubt and not any(kind == RIVERS for kind, _ in self.missing())), [f"{base36(stamp, 6)}:{text}" for stamp, text in sorted(found.items(), reverse=True)]

    def _sheet(self, packet: Packet, changes: list) -> None:
        """Vale l'elenco più recente. Chi non c'è più si toglie solo quando sono arrivati tutti i pacchetti."""
        head, members, rivers = changes
        now, old = packet.stamp, self.event
        if old and old["ts"] > now:
            return
        if not old or old["key"] != head["key"]:
            old = {"seen": {}, "rivers": {}}
        gone, gone_rivers = old.get("gone", {}), old.get("gone_rivers", {})
        seen = {**old["seen"], **{call: [now, devices] for call, devices in members.items()}}
        codes = {**old["rivers"], **{code: now for code in rivers}}
        if len(self._parts[EVENT, now][1]) == packet.total:
            gone = {**gone, **{c: now for c, d in seen.items() if d[0] != now}}
            gone_rivers = {**gone_rivers, **{c: now for c, ts in codes.items() if ts != now}}
            seen, codes = {c: d for c, d in seen.items() if d[0] == now}, {c: ts for c, ts in codes.items() if ts == now}
        self.event = {**head, "ts": now, "seen": seen, "rivers": codes, "gone": {c: ts for c, ts in gone.items() if c not in seen}, "gone_rivers": {c: ts for c, ts in gone_rivers.items() if c not in codes}}

    def _forget(self, now: float) -> None:
        for known, age in ((self.messages, 86400), (self.weather, 86400), (self.roads, 86400), (self.stations, 3 * 3600), (self.radios, 2 * 86400), (self.quakes, 4 * 86400), (self.volcanoes, 30 * 86400)):
            for name in [n for n, data in known.items() if 0 < data["ts"] < now - age]:  # 0: radio DMR dell'evento mai sentita
                del known[name]
        for name in [n for n in self.points if self.event and n[0] != self.event["key"][0]]:
            del self.points[name]

    def _read(self, packet: Packet, stamp: int) -> list:
        """stamp: da che ora si contano le età."""
        def match(pattern, text):
            found = pattern.fullmatch(text)
            if not found:
                raise Invalid("voce che non si capisce")
            return found
        records, out = packet.records, []
        if packet.kind == RIVERS:
            common = int(match(re.compile(r"\*(\d+)"), records[0])[1])
            for m in (match(RIVER, r) for r in records[1:]):
                taken = (stamp - (common if m[5] is None else int(m[5])) * 60) // 60 * 60  # le misure sono al minuto
                out.append((self.rivers, _uncode(m[1]), {"ts": taken, "level": int(m[3]) / 100, "state": NAMES[m[2]], "change1": None if m[4] is None else int(m[4]) / 100}))
        elif packet.kind == LIMITS:
            for m in (match(LIMIT, r) for r in records):
                out.append((self.limits, _uncode(m[1]), {"ts": stamp, "first": int(m[2]) / 100 if m[2] else None, "second": int(m[3]) / 100 if m[3] else None}))
        elif packet.kind in (OPERATORS, STATIONS):
            for m in (match(OPERATOR, r) for r in records):
                lat, lon = _unplace(m[2])
                ts = stamp - int(m[3])
                out.append((self.operators if packet.kind == OPERATORS else self.stations, m[1], {"ts": ts, "lat": lat, "lon": lon, "located": None if lat is None else ts - int(m[4] or 0)}))
        elif packet.kind == RADIOS:
            for m in (match(RADIO_DMR, r) for r in records):
                lat, lon = _unplace(m[2])
                ts = stamp - int(m[3]) if m[3] else 0
                out.append((self.radios, m[1], {"ts": ts, "lat": lat, "lon": lon, "located": None if lat is None or not ts else ts - int(m[4] or 0), "name": _text(m[5]), "group": _text(m[6])}))
        elif packet.kind == QUAKES:
            for m in (match(QUAKE, r) for r in records):
                lat, lon = _unplace(m[2])
                when = int(m[1], 36)
                out.append((self.quakes, (when, round(lat, 1), round(lon, 1)), {"ts": when, "lat": lat, "lon": lon, "mag": float(m[3]), "depth": int(m[4]) if m[4] else None, "drill": bool(m[5]), "time_known": not m[6], "place": _text(m[7] or "")}))
        elif packet.kind == EVENT:
            m, rest = match(SHEET, records[0]), [match(MEMBER, r) for r in records[1:]]
            return [{"key": [int(m[1], 36), int(m[2], 36)], "closed": m[3] == "-", "name": _text(m[4])},
                    {r[1]: r[2].split(",") if r[2] else [] for r in rest if r[1]}, [_uncode(r[3]) for r in rest if r[3]]]
        elif packet.kind == SUMMARY:
            m, held, same = match(MEMORY, records[0]), {}, None
            for text in records[1:]:
                if text[0] == "=":
                    found = match(SAME, text)
                    same = found[1], [int(n) for n in found[2].split(",")], found[3]
                elif text != "-":
                    found = match(HELD, text)
                    held[int(found[1], 36)] = {kind: {int(n, 36) for n in parts} for kind, parts in re.findall(r"([A-Z])([1-9a-z]*)", found[2])}
            return [(m[1], 0 if m[2] == "-" else int(m[2], 36), bool(m[3])), held, same]
        elif packet.kind == POINTS:
            kinds = {mark: kind for kind, mark in MARKS.items()}
            for m in (match(POINT, r) for r in records):
                lat, lon = _unplace(m[3])
                out.append((self.points, (int(m[1], 36), int(m[2], 36)), {"ts": int(m[5], 36), "lat": lat, "lon": lon, "kind": kinds.get(m[4], "other"), "removed": bool(m[6]), "name": _text(m[7] or ""), "note": _text(m[8] or "")}))
        elif packet.kind == MESSAGES:
            for m in (match(MESSAGE, r) for r in records):
                out.append((self.messages, (int(m[1], 36), m[2], m[3]), {"ts": int(m[1], 36), "sender": m[2], "recipient": m[3] or None, "text": _text(m[4])}))
        elif packet.kind == WEATHER:
            for m in (match(MEASURE, r) for r in records):
                lat, lon = _unplace(m[2])
                values = {FIELDS[letter]: int(n) / 10 for letter, n in re.findall(r"([a-zA-Z])(-?\d+)", m[4]) if letter in FIELDS}
                out.append((self.weather, (m[1], _text(m[5] or "")), {"ts": stamp - int(m[3]), "lat": lat, "lon": lon, "station": m[1], "place": _text(m[5] or ""), "values": values}))
        elif packet.kind == ROADS:
            for m in (match(ROAD, r) for r in records):
                out.append((self.roads, (int(m[1], 36), m[2]), {"ts": int(m[1], 36), "text": _text(m[2])}))
        elif packet.kind == VOLCANOES:
            colors, says = ({mark: name for name, mark in x.items()} for x in (COLORS, SAYS))
            for m in (match(NOTICE, r) for r in records):
                lat, lon = _unplace(m[2])
                ts, name = int(m[1], 36), _text(m[7])
                out.append((self.volcanoes, (name, m[4], m[5], ts), {"ts": ts, "volcano": name, "color": colors[m[3]], "kind": says[m[4]], "lat": lat, "lon": lon, "drill": bool(m[5]), "time_known": not m[6]}))
        return out  # un tipo che non si conosce, di una versione futura, si ignora

    def missing(self) -> Dict[Tuple[str, int], List[int]]:
        """Pacchetti persi dell'ultimo bollettino di ogni tipo. Uno perso per intero non si può sapere: arriva il prossimo."""
        parts = dict(self._parts)  # la pagina lo chiede mentre arrivano altri pacchetti
        last = {kind: max(m for k, m in parts if k == kind) for kind, _ in parts if kind != SUMMARY}
        lost = {(k, m): sorted(set(range(1, parts[k, m][0] + 1)) - parts[k, m][1]) for k, m in last.items()}
        return {k: v for k, v in lost.items() if v}

    def ask(self, now: float) -> List[bytes]:
        """La richiesta dei pacchetti persi, da trasmettere."""
        records = [f"{kind}{base36(stamp, 6)}" + "".join(map(base36, parts)) for (kind, stamp), parts in self.missing().items()]
        return pack(ASK, now, records, self.sender, self.key)

    KEPT = ("rivers", "limits", "operators", "quakes", "points", "messages", "weather", "roads", "volcanoes", "stations", "radios")

    def saved(self) -> dict:
        """Tutto: dopo un riavvio, in una centrale isolata, non c'è altro."""
        return {**{name: [[k, v] for k, v in list(getattr(self, name).items())] for name in self.KEPT}, "event": self.event, "heard": self.heard, "stamp": self.stamp, "late": self.late, "bridge": self.bridge, "memory": self.memory}

    def load(self, saved: Optional[dict]) -> None:
        if not saved:
            return
        found = {name: {tuple(k) if isinstance(k, list) else k: v for k, v in (x.items() if isinstance(x, dict) else x)} for name in self.KEPT for x in [saved.get(name, ())]}
        heard, bridge = saved["heard"], saved["bridge"]
        for name, data in found.items():
            setattr(self, name, data)
        self.event, self.heard, self.bridge = saved.get("event"), heard, bridge
        self.stamp, self.late, self.memory = saved.get("stamp", heard or 0), saved.get("late"), saved.get("memory", self.memory)

    def same_as(self, old: "Central") -> None:
        """Cambia la radio, ciò che si è già ricevuto resta."""
        for name in (*self.KEPT, "event", "heard", "stamp", "late", "bridge", "memory", "_parts"):
            setattr(self, name, getattr(old, name))


def seconds(packets: List[bytes], speed: int, delay: float = 0.5) -> float:
    """Durata in aria, stimata: una sola trasmissione, con indirizzi, controllo e circa il 3% di bit aggiunti dall'AX.25."""
    return delay + sum((len(p) + 16 + 2 + 2 + 2) * 8 * 1.03 / speed for p in packets) if packets else 0.0
