"""Percorribilità delle strade: dai messaggi ricevuti, come «A1 Roma-Napoli: code causa incidente dalle 23:49 tra Ceprano e Pontecorvo dir. Napoli.»

I messaggi non portano coordinate: la posizione si ricava dai comuni nominati ed è solo indicativa. Non arriva nemmeno un messaggio di
fine: sulla mappa un avviso resta per ON_MAP dopo l'ultimo aggiornamento, poi soltanto nell'elenco della pagina Motore.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, tzinfo
from typing import List, Optional, Tuple

from .places import NOT_PLACES, plain, towns
from .quakes import DRILL, by_radio

KEEP = 86400  # nell'elenco
ON_MAP = 3 * 3600  # negli avvisi ricevuti lo stesso incidente è stato ripetuto per due ore, a distanza di quasi un'ora
LONG = 110.0  # km: due luoghi più lontani non sono lo stesso tratto, almeno uno è un omonimo

ROAD = r"(?:A|SS|SR|SP|SC|S\.S\.|S\.R\.|S\.P\.|SGC|RA|T|NSA|E)\s?\d{1,4}(?!\d)|(?:SGC\s+)?FI-?\s?PI-?\s?LI\b|GRA\b|(?:Tangenziale|Raccordo|Autostrada|Superstrada)\s+[A-Z]"
HEAD = re.compile(rf"^\W*(?:(?:info\s*)?(?:traffico|viabilit[aà]'?|strad[ae]|ANAS|autostrade|CCISS|esercitazione)\W+)*((?:{ROAD}).*)$", re.I | re.S)
CLOSED = r"chius[aoie]\b|chiusur|interrott|bloccat|interdett|non\s+percorribil|impraticabil"
BLOCKED = r"\bcod[ae]\b|incident|fran[ae]\b|smottament|allag|esondat|\bneve\b|nevica|ghiacci|gelo\b|valang|mezz[oi]\s+pesant|veicol[oi]\s+(?:in\s+(?:fiamme|avaria)|ferm)|incendio|alber[oi]\b|crollo|ostacol|detriti"
SLOW = r"rallentat|rallentament|intenso|lavori|cantier|senso\s+unico|restringiment|nebbia|vento\s+forte|deviazion|catene|percorribil"
OPEN = r"riapert|ripristinat|regolare|risolt|\blibera\b|terminat"
LEVELS = ((0, re.compile(OPEN, re.I)), (3, re.compile(CLOSED, re.I)), (2, re.compile(BLOCKED, re.I)), (1, re.compile(SLOW, re.I)))
EVENT = re.compile("|".join((OPEN, CLOSED, BLOCKED, SLOW)), re.I)
SINCE = re.compile(r"\bdalle(?:\s+ore)?\s+(\d{1,2})[:.](\d{2})\b", re.I)
END = r"(?=\s+dir\.|\s+direzione\b|\s*[;,(]|\.?\s*$)"
BETWEEN = re.compile(rf"\b(?:tra|fra)\s+(.+?)\s+ed?\s+(.+?){END}", re.I)
AT = re.compile(rf"\b(?:a|ad|presso|altezza(?:\s+di)?|vicino\s+a)\s+(?=[A-Z])(.+?){END}")
TOWARDS = re.compile(r"\b(?:dir\.|direzione)\s*(.+?)\.?\s*$", re.I)
ROAD_NAME = re.compile(rf"^(?:{ROAD}|raccordo|diramazione|tangenziale|strada|via|viale)\b", re.I)
KIND = re.compile(r"^(?:incrocio|allacciamento|svincolo|casello|uscita|barriera|bivio|innesto|galleria|area\s+(?:di\s+)?servizio|staz(?:ione|\.)?\s+di)\s+", re.I)
SIDE = re.compile(r"^(.+?)\s+(?:nord|sud|est|ovest|centro|interporto|aeroporto|zona\s+industriale)\b", re.I)
CITIES = {"roma", "milano", "napoli", "torino", "genova", "bologna", "firenze", "bari", "palermo", "catania", "venezia", "verona", "padova", "brescia", "pisa"}  # «Bologna Borgo Panigale»
SAINT = re.compile(r"^[Ss]\.\s*")


@dataclass
class Road:
    ts: float  # ultimo aggiornamento
    road: str  # "A1 Roma-Napoli"
    event: str  # "code causa incidente"
    level: int  # 3 chiusa, 2 incidente o code, 1 rallentamenti o lavori, 0 riaperta
    stretch: str = ""  # "tra Ceprano e Pontecorvo"
    names: List[str] = field(default_factory=list)  # gli estremi, per riconoscere gli aggiornamenti
    direction: str = ""
    since: Optional[float] = None  # "dalle 23:49"
    first: float = 0.0  # primo avviso ricevuto
    lat: Optional[float] = None
    lon: Optional[float] = None
    near: str = ""  # i comuni da cui viene la posizione
    drill: bool = False
    text: str = ""
    origins: List[dict] = field(default_factory=list)
    id: Optional[int] = None

    @property
    def radio(self) -> bool:
        return any(map(by_radio, self.origins))


def _towns(name: str) -> List[tuple]:
    """I comuni possibili per un estremo del tratto, «Rovigo Sud - Villa Marzana» o «S.Elia A Pianisi»: (lat, lon, nome). Più d'uno se ci sono omonimi."""
    parts = [p for p in (KIND.sub("", p.strip()) for p in re.split(r"\s+-\s+|/", name)) if p and not ROAD_NAME.match(p)]
    parts += [q.strip() for p in parts if "-" in p for q in p.split("-") if q.strip() and not ROAD_NAME.match(q.strip())]
    of = [m[1] for m in (re.search(r"\s(?:di|del|della)\s+(.+)$", p, re.I) for p in parts) if m]
    shorter = [m[1] for m in map(SIDE.match, parts) if m] + [p.split()[0] for p in parts if p.split()[0].lower() in CITIES]
    for spelling in [*parts, *of, *shorter]:  # non si accorcia altro: «Ponte S.Luigi» non è Ponte, «Sesto San Giovanni» non è Sesto
        for written in [SAINT.sub(s, spelling, count=1) for s in ("san ", "santa ", "santo ", "sant'")] if SAINT.match(spelling) else [spelling]:
            key = plain(written)
            if len(key) >= 4 and key not in NOT_PLACES and key in towns():
                return list(towns()[key].values())
    return []


def _km(a: tuple, b: tuple) -> float:
    return 111.2 * math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0])))


def locate(names: List[str]) -> Optional[Tuple[float, float, str]]:
    found = [t for t in map(_towns, names) if t]
    if len(found) == 2:
        a, b = min(((x, y) for x in found[0] for y in found[1]), key=lambda p: _km(*p))
        if _km(a, b) > LONG:
            return None
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, a[2] if a[2] == b[2] else f"{a[2]} e {b[2]}")
    if len(found) == 1 and len(found[0]) == 1:  # un omonimo da solo non dice dove
        return found[0][0]
    return None


def from_text(network: str, station: str, text: str, received: float, zone: tzinfo) -> Optional[Road]:
    head = HEAD.match(text.strip())
    if not head or "?" in text:
        return None
    body = " ".join(head[1].split())
    road, colon, rest = body.partition(": ")
    if not colon or not EVENT.search(rest) or len(road) > 90:  # «SP12 chiusa per frana a Vernio»
        word = EVENT.search(body)
        if not word or word.start() > 60:
            return None
        road, rest = body[:word.start()].strip(" :-,"), body[word.start():]
    towards = TOWARDS.search(rest)
    stretch = BETWEEN.search(rest) or AT.search(SINCE.sub("", rest))
    since = SINCE.search(rest)
    started = None
    if since and int(since[1]) < 24 and int(since[2]) < 60:
        local = datetime.fromtimestamp(received, zone).replace(hour=int(since[1]), minute=int(since[2]), second=0, microsecond=0)
        if local.timestamp() > received + 900:  # «dalle 23:50» letto dopo mezzanotte
            local -= timedelta(days=1)
        started = local.timestamp()
    cut = min(m.start() for m in (since, BETWEEN.search(rest), AT.search(rest), re.search(r"\s+dir\.", rest), re.search(r"\.?$", rest)) if m)
    event = rest[:cut].strip(" .,;-")
    level = next((n for n, words in LEVELS if words.search(event.split(" causa ")[0])), None)
    if level is None:
        level = next(n for n, words in LEVELS if words.search(rest))
    names = [n.strip() for n in stretch.groups()] if stretch else []
    place = locate(names)
    return Road(received, road, event or EVENT.search(rest)[0], level, stretch[0].strip() if stretch else "", names, towards[1].strip() if towards else "",
                started, received, *((place[0], place[1], place[2]) if place else (None, None, "")), bool(DRILL.search(text)), text[:300],
                [{"network": network, "station": station, "ts": received}])


def same(a: Road, b: Road) -> bool:
    """Un aggiornamento dello stesso avviso? Stessa strada, e stesso tratto o un estremo in comune a poca distanza di tempo."""
    if plain(a.road) != plain(b.road) or a.drill != b.drill or abs(a.ts - b.ts) > ON_MAP:
        return False
    if a.direction and b.direction and plain(a.direction)[:12] != plain(b.direction)[:12] and not {"da"} & {a.direction.split()[0], b.direction.split()[0]}:
        return False
    x, y = {plain(n) for n in a.names}, {plain(n) for n in b.names}
    return x == y or bool(x & y) and abs((a.since or a.ts) - (b.since or b.ts)) <= 1800


def joined(a: Road, b: Road) -> Road:
    """Vale il messaggio più recente; `a` è l'avviso già noto."""
    old, new = (a, b) if a.ts <= b.ts else (b, a)
    fresh = {(o["network"], o["station"]) for o in new.origins}
    out = replace(new, id=a.id, first=min(a.first, b.first), origins=[o for o in old.origins if (o["network"], o["station"]) not in fresh] + new.origins)
    if out.lat is None:
        out.lat, out.lon, out.near = old.lat, old.lon, old.near
    return out


def merged(roads: List[Road], told: List[Road]) -> List[Road]:
    """Agli avvisi sentiti qui si uniscono quelli arrivati con i bollettini: lo stesso avviso è uno solo."""
    out = list(roads)
    for road in told:
        for i, known in enumerate(out):
            if same(known, road):
                out[i] = joined(known, road)
                break
        else:
            out.append(road)
    return out
