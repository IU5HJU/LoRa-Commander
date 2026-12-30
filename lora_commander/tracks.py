"""Percorsi delle stazioni che si muovono. L'idea e i limiti vengono dalle tracce della mappa di VoLoRa (site/mappa-tracce.js);
qui i punti li tiene il programma, quindi si vedono anche aprendo la pagina dopo.

Un punto è una sosta: da `ts` a `until` la stazione è rimasta lì. Via radio e da Internet sono due percorsi separati,
perché le mappe solo radio non devono mostrare nulla di Internet."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Tuple

MOVE = 50  # metri: sotto è il GPS che balla, da ferme le stazioni si spostano anche di 30 m
MOBILE = 250  # metri: chi non si è allontanato almeno così dal primo punto non è un mezzo in movimento
SILENCE = 1800  # secondi senza posizioni: oltre, la strada fatta non si sa (nella pagina la linea è tratteggiata)
LATE = 180  # secondi: la stessa posizione di poco prima è un pacchetto ripetuto in ritardo, non un ritorno
FAST = 300  # km/h: più veloce è un errore di posizione, o due apparati con lo stesso nominativo
SAVE = 600  # secondi: di chi è fermo si riscrive l'ora al massimo ogni 10 minuti
THERE_AND_BACK = 130  # km/h in linea retta: andare lontano con un solo punto e ritrovarsi dov'era, così in fretta, è un pacchetto rovinato
KEEP = 7 * 86400  # quanto si può guardare indietro; in archivio resta tutto
MAX_POINTS = 400  # per stazione, come in VoLoRa


@dataclass
class Point:
    ts: float
    until: float
    lat: float
    lon: float


def metres(a, b) -> float:
    r = math.pi / 180
    h = math.sin((b.lat - a.lat) * r / 2) ** 2 + math.cos(a.lat * r) * math.cos(b.lat * r) * math.sin((b.lon - a.lon) * r / 2) ** 2
    return 12742000 * math.asin(min(1.0, math.sqrt(h)))


def _fast(a: Point, b: Point, limit: float = FAST) -> bool:
    away = metres(a, b)
    return away > 1000 and away / max(1.0, b.ts - a.until) * 3.6 > limit


def _wrong(a: Point, b: Point, c: Point) -> bool:
    """b è un salto isolato fra a e c?"""
    if _fast(a, b) and _fast(b, c):
        return not _fast(a, c)
    return b.until - b.ts < 60 and metres(a, c) < 4 * MOVE and (_fast(a, b, THERE_AND_BACK) or _fast(b, c, THERE_AND_BACK))


def add(points: List[Point], ts: float, lat: float, lon: float, until: Optional[float] = None) -> Optional[Point]:
    """Aggiunge una posizione appena arrivata. Dà il punto nuovo, None se la stazione è ferma o se la posizione è in ritardo."""
    new = Point(ts, max(ts, until or ts), lat, lon)
    last = points[-1] if points else None
    if last:
        if new.ts < last.ts:
            return None
        if metres(last, new) < MOVE:
            last.until = max(last.until, new.until)
            return None
        if any((p.lat, p.lon) == (lat, lon) and ts - p.until < LATE for p in points[-6:-1]):
            return None
    points.append(new)
    return new


def cleaned(points: List[Point]) -> List[Point]:
    """Senza i salti isolati: nelle radio DMR capita che passi un pacchetto con la latitudine o la longitudine sbagliata."""
    out: List[Point] = []
    for i, p in enumerate(points):
        after = points[i + 1] if i + 1 < len(points) else None
        if out and after and _wrong(out[-1], p, after):
            continue
        out.append(p)
    return out


def mobile(points: List[Point]) -> bool:
    """Si è allontanata da dov'era, senza contare i salti impossibili?"""
    start = points[0] if points else None
    for before, p in zip(points, points[1:]):
        if _fast(before, p):
            start = p
        elif metres(start, p) >= MOBILE:
            return True
    return False


def thinned(points: List[Point]) -> List[Point]:
    """Al massimo MAX_POINTS: si allarga la distanza fra i punti, senza tagliare l'inizio del percorso."""
    step = MOVE
    while len(points) > MAX_POINTS:
        step *= 2
        kept = points[:1]
        for p in points[1:-1]:
            if metres(kept[-1], p) >= step:
                kept.append(p)
        if len(kept) + 1 >= len(points) and step > 1e6:  # percorso che salta sempre lontano
            return points[-MAX_POINTS:]
        points = [*kept, points[-1]]
    return points


@dataclass
class Step:
    """Una sosta di un percorso, e come ci si è arrivati dalla precedente."""
    point: Point
    metres: float = 0.0  # in linea retta, quindi la strada vera è di più
    seconds: float = 0.0
    blind: bool = False  # dopo più di SILENCE senza posizioni
    broken: bool = False  # spostamento impossibile: non si conta


def travelled(positions: Iterable[dict]) -> Dict[str, List[Step]]:
    """I percorsi per il registro, da posizioni in ordine di tempo: tutti i punti, di chi si è mosso davvero."""
    found: Dict[str, List[Point]] = {}
    for p in positions:
        add(found.setdefault(p["station"], []), p["ts"], p["lat"], p["lon"])
    out = {}
    for station in sorted(found):
        points = cleaned(found[station])
        if mobile(points):
            out[station] = [Step(points[0])]
            for a, b in zip(points, points[1:]):
                broken, gap = _fast(a, b), b.ts - a.until
                out[station].append(Step(b, 0.0 if broken else metres(a, b), gap, gap > SILENCE, broken))
    return out


class Tracks:
    """Chi la usa tiene il lock dell'Hub."""
    def __init__(self, store, now: float):
        self.store = store
        self.points: Dict[Tuple[str, bool], List[Point]] = {}
        self.written: Dict[Tuple[str, bool], float] = {}
        for station, internet, *row in store.track_points(now - KEEP):
            self.points.setdefault((station, bool(internet)), []).append(Point(*row))
        self.pruned = now

    def add(self, station: str, internet: bool, ts: float, lat: float, lon: float, keep: bool = True) -> None:
        """keep=False: solo in memoria, come per le stazioni di Internet che non sono dell'evento."""
        key = (station.upper(), internet)
        points = self.points.setdefault(key, [])
        last = points[-1] if points else None
        new = add(points, ts, lat, lon)
        if not keep:
            return
        wait = last.until - self.written.get(key, 0) if last else 0
        if wait >= SAVE or new and wait > 0:
            self.store.save_track(key[0], internet, last)  # fino a quando è rimasta lì
            self.written[key] = last.until
        if new:
            self.store.save_track(key[0], internet, new)
            self.written[key] = new.until

    def prune(self, now: float) -> None:
        """Libera la memoria, non l'archivio."""
        if now - self.pruned < 3600:
            return
        self.pruned = now
        for key in list(self.points):
            self.points[key] = [p for p in self.points[key] if p.until >= now - KEEP]
            if not self.points[key]:
                del self.points[key]
                self.written.pop(key, None)

    def moving(self, since: float, internet: bool) -> Dict[str, List[Point]]:
        """I percorsi da `since` in poi di chi si è mosso davvero."""
        out = {}
        for station in {s for s, net in self.points if internet or not net}:
            series = [self.points.get((station, net), []) for net in ((False, True) if internet else (False,))]
            points: List[Point] = []
            for p in sorted((p for s in series for p in s if p.until >= since), key=lambda p: p.ts):
                add(points, p.ts, p.lat, p.lon, p.until)
            points = cleaned(points)
            if mobile(points):
                out[station] = thinned(points)
        return out

    def state(self, since: float, internet: bool) -> Dict[str, list]:
        """Per la pagina: [da, a, lat, lon, 1 se dal punto prima non c'è una linea credibile]."""
        return {s: [[round(p.ts), round(p.until), round(p.lat, 6), round(p.lon, 6), int(i > 0 and _fast(points[i - 1], p))]
                    for i, p in enumerate(points)] for s, points in self.moving(since, internet).items()}
