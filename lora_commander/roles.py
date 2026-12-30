"""Che cos'è una stazione: un mezzo, qualcuno a piedi o una postazione fissa. Lo dice come si muove; finché non basta, l'SSID.
Una radio DMR è una portatile: chi la usa gira in auto, poi scende e fa i controlli a piedi. Di quelle si dice come si muovono adesso.

Degli SSID si usano solo -7 (portatile), -8 (barca o secondo mezzo) e -9 (mezzo) della tabella APRS (aprs.org, SSID Recommendations).
Quelli da -10 in su le reti LoRa li usano per altro, e gli altri non dicono se una stazione si muove."""
from __future__ import annotations

import re
from typing import List, Tuple

from .events import DMR, RADIO
from .tracks import SILENCE, THERE_AND_BACK, Point, _fast, cleaned, metres

WALK = 6  # km/h: oltre non è più uno a piedi
NOISE = 100  # metri che possono essere solo il GPS, 50 per posizione: si tolgono prima di fare la velocità
HOP = 200  # metri: quanto si deve spostare, in un tratto o in due di fila, perché la velocità sia credibile
STILL = 150  # metri: chi resta qui dentro non si è spostato, anche con un GPS che balla molto
FIXED = 3600  # secondi nello stesso posto per dirla fissa
ON_FOOT = 900  # secondi a passo d'uomo prima di dirlo a piedi
LEFT, WALKED = 1800, 300  # se era su un mezzo: mezz'ora e 300 metri a passo d'uomo dopo l'ultimo tratto veloce
SHORT, TOP = 20, 200  # secondi e km/h: due posizioni troppo ravvicinate, o una velocità così, sono un orario o una posizione sbagliati
PAUSE = 600  # secondi, solo radio DMR: a piedi dopo dieci minuti a passo d'uomo, ferma dopo dieci minuti nello stesso posto
SSID = re.compile(r"[A-Z0-9]{3,}-([789])")

Role = Tuple[str, str]  # "vehicle", "foot", "fixed", "still" (radio DMR ferma) o "" se non si sa ancora; e il perché


def _hours(seconds: float) -> str:
    return f"{round(seconds / 60)} minuti" if seconds < 5400 else f"{round(seconds / 3600)} ore"


def handheld(station: str) -> bool:
    return bool(DMR.fullmatch(station) or RADIO.fullmatch(station))


def _speed(a: Point, b: Point) -> float:
    """km/h in linea retta, tolto l'errore del GPS; 0 se non è credibile."""
    away, took = metres(a, b), b.ts - a.until
    speed = (away - NOISE) / max(1.0, took) * 3.6
    return speed if away >= HOP and took >= SHORT and speed <= TOP else 0.0


def moves(points: List[Point]) -> List[str]:
    """Come è arrivata a ogni punto dal precedente: "vehicle", "foot" o "" se non si sa."""
    out = [""] * len(points)
    pace = [0.0] + [metres(a, b) / max(1.0, b.ts - a.until) * 3.6 for a, b in zip(points, points[1:])]
    for i, a in enumerate(points):
        for j in (i + 1, i + 2):
            if j < len(points) and _speed(a, points[j]) > WALK:
                for k in range(i + 1, j + 1):
                    if pace[k] > WALK:
                        out[k] = "vehicle"
    start = 0
    for k in range(1, len(points) + 1):  # i tratti lenti di fila: a piedi se durano e portano da qualche parte, altrimenti è il GPS
        if k < len(points) and not out[k] and points[k].ts - points[k - 1].until <= SILENCE and not _fast(points[k - 1], points[k]):
            continue
        run = points[start:k]
        if run[-1].ts - run[0].until >= PAUSE and max(metres(run[0], p) for p in run) >= STILL:
            out[start + 1:k] = ["foot"] * (k - start - 1)
        start = k  # il tratto k è veloce, o non si sa: si riparte dal suo arrivo
    return out


def _now(points: List[Point]) -> Role:
    """Una radio DMR all'ultima posizione: se poi tace non si sa più, quindi le frasi sono al passato."""
    how = moves(points)
    a, b = points[-2:] if len(points) > 1 else points * 2
    away, limit = metres(a, b), THERE_AND_BACK if "vehicle" in how[:-1] else WALK
    if b.until == b.ts and away >= HOP and (away - NOISE) / max(1.0, b.ts - a.until) * 3.6 > limit:
        points, how = points[:-1], moves(points[:-1])  # può essere una posizione sbagliata: si aspetta quella dopo
    before = next((h for h in reversed(how) if h), "")
    here = len(points) - 1
    while here and metres(points[here - 1], points[-1]) <= NOISE:
        here -= 1
    stay = points[-1].until - points[here].ts
    if not before:
        near = max(metres(points[0], p) for p in points) < STILL
        long = points[-1].until - points[0].ts
        return ("fixed", f"nello stesso posto da {_hours(long)}") if near and long >= FIXED else ("", "")
    if stay >= PAUSE:
        return "still", f"nello stesso posto per {_hours(stay)}, prima {'in auto' if before == 'vehicle' else 'a piedi'}"
    if before == "foot":
        return "foot", "si spostava a passo d'uomo"
    top = max((_speed(points[k - 1], points[k]) for k in range(1, len(points)) if how[k] == "vehicle" and "foot" not in how[k:]), default=0)
    return "vehicle", f"si spostava in auto{f', fino a {round(top)} km/h' if top else ''}"


def role(station: str, points: List[Point]) -> Role:
    """points: le soste della stazione in ordine di tempo (tracks.py)."""
    match = SSID.fullmatch(station.upper())
    ssid = match[1] if match else ""
    points = cleaned(points)
    if len(points) > 1 and _fast(points[-2], points[-1]):  # forse è un pacchetto rovinato: si aspetta la posizione dopo
        points = points[:-1]
    for i in range(len(points) - 1, 0, -1):  # prima di un salto impossibile non era lei, o non era lì
        if _fast(points[i - 1], points[i]):
            points = points[i:]
            break
    if not points:
        return "", ""
    if handheld(station.upper()):
        return _now(points)
    top, last, doubt = 0.0, None, False  # la velocità più alta, e dove finisce l'ultimo tratto veloce
    for i, a in enumerate(points):
        for j in (i + 1, i + 2):
            if j < len(points) and metres(a, points[j]) >= HOP:
                # in linea retta, anche dopo un lungo silenzio: la velocità vera può solo essere di più
                speed = (metres(a, points[j]) - NOISE) / max(1.0, points[j].ts - a.until) * 3.6
                alone = j == len(points) - 1 and (j == i + 1 or metres(a, points[i + 1]) < STILL)  # l'ultima posizione da sola può essere sbagliata: si aspetta quella dopo
                if speed > WALK and alone and last is None:
                    doubt = True
                elif WALK < speed <= TOP and points[j].ts - a.until >= SHORT:
                    top, last = max(top, speed), j
    if doubt and last is None:
        return role(station, points[:-1])
    after = points[last or 0:]
    legs = [(metres(a, b), b.ts - a.until) for a, b in zip(after, after[1:])]
    known = [(m, s) for m, s in legs if s <= SILENCE]  # di un silenzio lungo non si sa a che velocità si è mosso
    far, long = max(metres(after[0], p) for p in after), points[-1].until - points[0].ts
    pace = max((max(0.0, m - NOISE / 2) / max(1.0, s) * 3.6 for m, s in known), default=0)
    walking = f"si sposta a passo d'uomo, al massimo {max(1, round(min(pace, WALK)))} km/h"
    if ssid == "9":
        return "vehicle", f"SSID -9{f', fino a {round(top)} km/h' if top else ''}"
    if last is not None:
        if len(known) >= 3 and far >= WALKED and after[-1].ts - after[0].until >= LEFT:
            return "foot", f"prima su un mezzo, ora {walking}"
        return "vehicle", f"si è mosso a {round(top)} km/h o più"
    if far >= STILL:
        if len(known) >= 2 and points[-1].ts - points[0].until >= ON_FOOT:
            return "foot", walking
    elif long >= FIXED:
        return "fixed", f"nello stesso posto da {_hours(long)}"
    if ssid == "8":
        return "vehicle", "SSID -8, non ancora visto muoversi"
    if ssid == "7":
        return "foot", "SSID -7, portatile: non ancora visto muoversi"
    return "", ""
