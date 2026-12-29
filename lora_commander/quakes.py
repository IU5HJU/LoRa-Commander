"""Terremoti: letti dai testi ricevuti via radio, da qualunque rete, e dall'INGV quando si usa la mappa Internet.

Ogni terremoto porta con sé le sue provenienze: lo stesso evento può arrivare da più reti e stazioni.
Dati Internet: INGV, https://terremoti.ingv.it/webservices_and_software (CC BY 4.0, citare INGV).
"""
from __future__ import annotations

import math
import logging
import re
import sqlite3
import threading
import time
import urllib.request
from http.client import HTTPException
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone, tzinfo
from typing import List, Optional

from .places import find_town

SHOWN = 3 * 86400  # si mostrano gli ultimi tre giorni
log = logging.getLogger("lora_commander")
ALARM_MAG, ALARM_KM, ALARM_AGE = 4.0, 150, 86400  # si avvisa per quelli via radio, forti, vicini e dell'ultimo giorno
INTERNET = "INGV (Internet)"
URL = ("https://webservices.ingv.it/fdsnws/event/1/query?starttime={}&minlat=35&maxlat=48&minlon=6&maxlon=19&minmag=2"
       "&format=text&limit=500")

WORDS = re.compile(r"\b(?:terremot\w*|sism[aio]\w*|scoss[ae]|earthquakes?|quakes?|erdbeben|EQ|INGV|EMSC)\b", re.I)
DRILL = re.compile(r"\b(?:esercitazion\w*|simulazion\w*|simulat\w*|exercise|drill|test|prova)\b", re.I)
MAGNITUDE = re.compile(r"(?<![a-z])(?:magnitudo|magnitude|magn|mag|m)\.?(?:\s*\(?(?:l|wp|w|b|d|s)\)?(?![a-z]))?[\s:=]*(?:di\s+)?"
                       r"(\d{1,2}(?:[.,]\d{1,2})?)(?![\d:/]|\s*(?:km|m)\b)", re.I)
DEPTH = re.compile(r"\b(?:prof(?:ondit[aà])?|depth|tiefe|ipocentro)\b\.?[\s:=]*(?:di\s+)?(\d{1,3}(?:[.,]\d+)?)\s*km"
                   r"|(\d{1,3}(?:[.,]\d+)?)\s*km\s+(?:di\s+)?(?:prof|depth)", re.I)
DEGREES = r"(-?\d{1,3}[.,]\d+)\s*°?\s*"
NAMED = re.compile(r"\blat\w*[\s:=.]*" + DEGREES + r"([NS]\b)?[\s,;/|-]*(?:lon\w*|lng)[\s:=.]*" + DEGREES + r"([EWO]\b)?", re.I)
PAIR = re.compile(r"(?<![\d.])(-?\d{1,2}\.\d{2,})\s*°?\s*([NS]\b)?[\s,;/]+(-?\d{1,3}\.\d{2,})\s*°?\s*([EWO]\b)?", re.I)
CLOCK = r"(\d{1,2}):(\d{2})(?::(\d{2}))?"
DAY_FIRST = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\D{0,8}?" + CLOCK)
YEAR_FIRST = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})[T\s]+" + CLOCK)
TIME_ONLY = re.compile(r"\b" + CLOCK)
UTC = re.compile(r"^[.\d]*\s*\(?(?:ora\s+)?(?:utc|gmt|z)\b", re.I)


def by_radio(origin: dict) -> bool:
    return origin["network"] != INTERNET and not origin.get("internet")


@dataclass
class Quake:
    ts: float
    mag: float
    depth: Optional[float] = None  # km
    place: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None
    approx: bool = False  # posizione ricavata dal nome del luogo, non trasmessa
    time_known: bool = True  # False: il testo non dice quando, ts è l'ora di ricezione
    drill: bool = False  # il testo parla di prova o esercitazione
    text: str = ""
    origins: List[dict] = field(default_factory=list)  # {"network", "station", "ts"}
    id: Optional[int] = None

    @property
    def radio(self) -> bool:
        return any(map(by_radio, self.origins))


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def when(text: str, received: float, zone: tzinfo) -> tuple:
    """Orario scritto nel testo e se c'era. Senza indicazione vale l'ora italiana."""
    for pattern, order in ((YEAR_FIRST, (0, 1, 2)), (DAY_FIRST, (2, 1, 0)), (TIME_ONLY, None)):
        match = pattern.search(text)
        if not match:
            continue
        parts = [int(g) if g else 0 for g in match.groups()]
        its_zone = timezone.utc if UTC.match(text[match.end():]) else zone
        try:
            if order:
                year = parts[order[0]] + (2000 if parts[order[0]] < 100 else 0)
                moment = datetime(year, parts[order[1]], parts[order[2]], *parts[3:], tzinfo=its_zone)
            else:
                today = datetime.fromtimestamp(received, its_zone)
                moment = today.replace(hour=parts[0], minute=parts[1], second=parts[2], microsecond=0)
                if moment.timestamp() > received + 600:
                    moment -= timedelta(days=1)
        except ValueError:
            continue
        if moment.timestamp() <= received + 86400:  # nel futuro non può essere; un giorno perché l'orologio può sbagliare
            return moment.timestamp(), True
    return received, False


def coordinates(text: str) -> Optional[tuple]:
    for pattern in (NAMED, PAIR):
        match = pattern.search(text)
        if match:
            lat, lon = _number(match[1]), _number(match[3])
            lat = -abs(lat) if (match[2] or "").upper() == "S" else lat
            lon = -abs(lon) if (match[4] or "").upper() in ("W", "O") else lon
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
    return None


def from_text(network: str, station: str, text: str, received: float, zone: tzinfo) -> Optional[Quake]:
    """Terremoto descritto da un messaggio. Serve una parola chiave, la magnitudo e almeno dove, quando o a che profondità."""
    if not WORDS.search(text):
        return None
    position, depth = coordinates(text), DEPTH.search(text)
    magnitude = MAGNITUDE.search(text)
    if not magnitude or not 0 < _number(magnitude[1]) <= 10:
        return None
    quake = Quake(received, _number(magnitude[1]), text=text[:300], drill=bool(DRILL.search(text)),
                  origins=[{"network": network, "station": station, "ts": received}])
    quake.ts, quake.time_known = when(text, received, zone)
    quake.depth = _number(depth[1] or depth[2]) if depth else None
    place = find_town(text)
    quake.place = place.text if place else ""
    if position:
        quake.lat, quake.lon = position
    elif place:  # un locatore no: potrebbe essere quello di chi scrive
        quake.lat, quake.lon, quake.approx = round(place.lat, 4), round(place.lon, 4), True
    if quake.lat is None and quake.depth is None and not quake.time_known:
        return None  # "bel terremoto ieri, magnitudo 4": una chiacchiera
    return quake


def distance(a: Quake, b: Quake) -> float:
    """Chilometri, con l'approssimazione che basta qui."""
    x = (a.lon - b.lon) * math.cos(math.radians((a.lat + b.lat) / 2))
    return 111.2 * math.hypot(x, a.lat - b.lat)


def alarms(radio: List[Quake], stations: List[tuple], now: float) -> List[dict]:
    """Terremoti per cui avvisare, con i chilometri dalla nostra stazione più vicina. Anche le esercitazioni, marcate:
    se una parola come "prova" finisce in un messaggio vero, tacere sarebbe peggio."""
    out = []
    for quake in radio:
        if quake.lat is None or quake.mag < ALARM_MAG or now - quake.ts > ALARM_AGE:
            continue
        near = min((distance(quake, Quake(0, 0, lat=lat, lon=lon)) for lat, lon in stations), default=None)
        if near is not None and near <= ALARM_KM:
            out.append({**asdict(quake), "radio": True, "km": round(near), "received": min(o["ts"] for o in quake.origins)})
    return sorted(out, key=lambda q: -q["ts"])


def same(a: Quake, b: Quake) -> bool:
    """Due segnalazioni dello stesso terremoto? Nel dubbio restano separate."""
    if a.drill != b.drill or abs(a.mag - b.mag) > 0.6:
        return False
    located = a.lat is not None and b.lat is not None
    if located and distance(a, b) > 40:
        return False
    if a.time_known and b.time_known:
        return abs(a.ts - b.ts) <= 90 and (located or abs(a.mag - b.mag) <= 0.3)
    return located and abs(a.ts - b.ts) <= 3 * 3600


def joined(a: Quake, b: Quake) -> Quake:
    """Un solo terremoto con i dati migliori e tutte le provenienze."""
    def value(q: Quake) -> tuple:
        return any(o["network"] == INTERNET for o in q.origins), q.lat is not None and not q.approx, q.time_known, q.lat is not None

    best, other = (a, b) if value(a) >= value(b) else (b, a)
    out = replace(best, origins=list(a.origins), id=a.id if a.id is not None else b.id)
    known = {(o["network"], o["station"]) for o in out.origins}
    out.origins += [o for o in b.origins if (o["network"], o["station"]) not in known]
    if out.lat is None and other.lat is not None:
        out.lat, out.lon, out.approx = other.lat, other.lon, other.approx
    if not out.time_known and other.time_known:
        out.ts, out.time_known = other.ts, True
    out.place, out.text = out.place or other.place, out.text or other.text
    out.depth = other.depth if out.depth is None else out.depth
    return out


def merged(radio: List[Quake], internet: List[Quake]) -> List[Quake]:
    def official(q: Quake) -> bool:  # l'INGV non ripete lo stesso terremoto: due suoi vicini sono due scosse
        return all(o["network"] == INTERNET for o in q.origins)

    out = list(radio)
    for quake in internet:
        for i, known in enumerate(out):
            if not (official(known) and official(quake)) and same(known, quake):
                out[i] = joined(known, quake)
                break
        else:
            out.append(quake)
    return sorted(out, key=lambda q: -q.ts)


def read_ingv(data: str) -> List[Quake]:
    """Formato testo FDSN: campi separati da |, orari UTC."""
    out = []
    for line in data.splitlines():
        f = line.split("|")
        if line.startswith("#") or len(f) < 13:
            continue
        try:
            ts = datetime.fromisoformat(f[1][:19]).replace(tzinfo=timezone.utc).timestamp()
            out.append(Quake(ts, float(f[10]), float(f[4]) if f[4] else None, f[12], float(f[2]), float(f[3]),
                             origins=[{"network": INTERNET, "station": "", "ts": ts}]))
        except ValueError:
            continue
    return out


def download() -> List[Quake]:
    start = datetime.fromtimestamp(time.time() - SHOWN, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    request = urllib.request.Request(URL.format(start), headers={"User-Agent": "LoRa-Commander"})
    with urllib.request.urlopen(request, timeout=20) as reply:  # senza terremoti risponde 204, vuoto
        return read_ingv(reply.read(2_000_000).decode("utf-8", "replace"))


class Feed:
    """Ultimi dati INGV. Si scaricano solo se qualcuno guarda la mappa Internet, al massimo ogni `every` secondi."""

    def __init__(self, read=download, every: float = 120.0, keep=None):
        """keep(dati, ora) li salva: si chiama quando cambiano, e comunque ogni ora."""
        self._keep, self._kept = keep, 0.0
        self.every = every
        self._read, self._lock, self._next, self._busy = read, threading.Lock(), 0.0, False
        self.items: list = []
        self.time: Optional[float] = None
        self.failed = False
        self.thread: Optional[threading.Thread] = None

    def get(self) -> list:
        """Risponde subito con quello che ha; l'aggiornamento avviene a parte."""
        with self._lock:
            if not self._busy and time.monotonic() >= self._next:
                self._busy = True
                self.thread = threading.Thread(target=self._update, name="feed", daemon=True)
                self.thread.start()
            return self.items

    def state(self) -> dict:
        return {"time": self.time, "failed": self.failed}

    def _update(self) -> None:
        try:
            items, failed = self._read(), False
        except (OSError, ValueError, HTTPException):
            items, failed = None, True
        now = time.time()
        if items is not None and self._keep and (items != self.items or now - self._kept > 3600):
            self._kept = now
            try:
                self._keep(items, now)
            except (sqlite3.Error, TypeError) as error:  # non salvati: quelli appena arrivati valgono lo stesso
                log.warning("ultimi dati da Internet non salvati: %s", error)
        with self._lock:
            if items is not None:
                self.items, self.time = items, now
            self.failed, self._busy, self._next = failed, False, time.monotonic() + (min(self.every, 60) if failed else self.every)
