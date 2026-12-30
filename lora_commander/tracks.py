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


COLORS = ("#1557d6", "#d81b1b", "#0b8a3e", "#f07f00", "#8a1fc4", "#00a3b4", "#e6259a", "#6b3f14", "#7f9c00", "#2b3238")  # si leggono sulla mappa chiara e fra loro
CELL = 0.005  # gradi: circa mezzo chilometro


def _lab(color: str) -> Tuple[float, float, float]:
    """Lo spazio in cui la distanza fra due colori somiglia a quella che si vede."""
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
    x, y, z = (t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116 for t in (
        (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.9505, 0.2126 * r + 0.7152 * g + 0.0722 * b, (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.089))
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


ALIKE = {(a, b): 2.0 if a == b else math.exp(-(math.dist(_lab(a), _lab(b)) / 50) ** 2) for a in COLORS for b in COLORS}  # 0 = diversissimi; uguale è peggio di due simili


def _places(points: List[Point]) -> List[set]:
    """Le caselle attraversate, a tre grandezze: circa 0,5, 2 e 8 km. La prima con quelle intorno."""
    fine, east = set(), max(0.2, math.cos(math.radians(points[0].lat)))
    for a, b in zip([points[0], *points], points):
        if _fast(a, b):
            a = b
        steps = min(400, 1 + int(max(abs(b.lat - a.lat), abs(b.lon - a.lon) * east) / CELL))
        fine |= {(math.floor((a.lat + (b.lat - a.lat) * i / steps) / CELL), math.floor((a.lon + (b.lon - a.lon) * i / steps) * east / CELL)) for i in range(steps + 1)}
    return [fine, {(x + i, y + j) for x, y in fine for i in (-1, 0, 1) for j in (-1, 0, 1)},
            {(x // 4, y // 4) for x, y in fine}, {(x // 16, y // 16) for x, y in fine}]


def _near(a: List[set], b: List[set]) -> float:
    """Da 1 a 5 se si toccano, secondo quanta strada hanno in comune; molto meno se passano solo in zona."""
    shared = len(a[0] & b[1])
    return 1 + 4 * shared / len(a[0]) if shared else 0.6 if a[2] & b[2] else 0.3 if a[3] & b[3] else 0.1


def paint(tracks: Dict[str, List[Point]], old: Dict[str, str], first: Iterable[str] = ()) -> Dict[str, str]:
    """Un colore per percorso: più due passano vicini, più i colori sono diversi. I colori sono pochi: si ripetono fra percorsi lontani.

    old: i colori già sullo schermo, che restano finché non si confondono con quelli di un vicino. first: chi sceglie per primo."""
    places, first = {s: _places(points) for s, points in tracks.items()}, set(first)
    out: Dict[str, str] = {}
    for station in sorted(tracks, key=lambda s: (s not in first, s not in old, s)):
        others = [(_near(places[station], places[s]), color) for s, color in out.items()]
        cost = {c: sum(near * ALIKE[c, color] for near, color in others) for c in COLORS}
        best, before = min(COLORS, key=cost.__getitem__), old.get(station)
        out[station] = before if before and (cost[before] < 0.5 or cost[before] < cost[best] * 1.5) else best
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
        self.roles: Dict[Tuple[str, bool], tuple] = {}  # quando è stata guardata l'ultima volta, e che cos'è
        self.colors: Dict[Tuple[float, bool], Tuple[float, Dict[str, str]]] = {}  # per ogni scelta della pagina: quando, e colori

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
                self.roles.clear()

    def path(self, station: str, internet: bool, since: float = 0) -> List[Point]:
        """Le soste di una stazione: via radio, e per la mappa Internet anche da lì."""
        series = [self.points.get((station, net), []) for net in ((False, True) if internet else (False,))]
        points: List[Point] = []
        for p in sorted((p for s in series for p in s if p.until >= since), key=lambda p: p.ts):
            add(points, p.ts, p.lat, p.lon, p.until)
        return points

    def role(self, station: str, internet: bool) -> Tuple[str, str]:
        """Mezzo, a piedi o fissa (roles.py). Si rifà il conto solo se è arrivata una posizione."""
        from .roles import role
        key = (station.upper(), internet)
        ends = [(len(s), s[0].ts, s[-1].ts, s[-1].until) for net in (False, True) if (s := self.points.get((key[0], net)))]
        if self.roles.get(key, (None,))[0] != ends:
            self.roles[key] = ends, role(key[0], self.path(*key))
        return self.roles[key][1]

    def moving(self, since: float, internet: bool) -> Dict[str, List[Point]]:
        """I percorsi da `since` in poi di chi si è mosso davvero."""
        out = {}
        for station in {s for s, net in self.points if internet or not net}:
            points = cleaned(self.path(station, internet, since))
            if mobile(points):
                out[station] = thinned(points)
        return out

    def state(self, now: float, seconds: float, internet: bool, first: Iterable[str] = ()) -> dict:
        """Per la pagina: [da, a, lat, lon, 1 se dal punto prima non c'è una linea credibile], e i colori, uguali per tutte le postazioni."""
        from .roles import handheld, moves
        moving, view = self.moving(now - seconds, internet), (seconds, internet)
        when, colors = self.colors.get(view, (0, {}))
        if now - when > 60 or not moving.keys() <= colors.keys():
            known = colors or next((c for _, c in sorted(self.colors.values(), key=lambda v: v[0], reverse=True)), {})  # cambiando durata restano, se si può
            if len(self.colors) > 20:
                self.colors.clear()
            colors = paint(moving, known, first)
            self.colors[view] = now, colors
        return {"colors": {s: colors[s] for s in moving}, "moves": {s: moves(points) for s, points in moving.items() if handheld(s)}, "tracks": {s: [[round(p.ts), round(p.until), round(p.lat, 6), round(p.lon, 6), int(i > 0 and _fast(points[i - 1], p))]
                    for i, p in enumerate(points)] for s, points in moving.items()}}
