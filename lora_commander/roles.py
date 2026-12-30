"""Che cos'è una stazione: un mezzo, qualcuno a piedi o una postazione fissa. Lo dice come si muove; finché non basta, l'SSID.

Degli SSID si usano solo -7 (portatile), -8 (barca o secondo mezzo) e -9 (mezzo) della tabella APRS (aprs.org, SSID Recommendations).
Quelli da -10 in su le reti LoRa li usano per altro, e gli altri non dicono se una stazione si muove."""
from __future__ import annotations

import re
from typing import List, Tuple

from .tracks import SILENCE, Point, _fast, cleaned, metres

WALK = 6  # km/h: oltre non è più uno a piedi
NOISE = 100  # metri che possono essere solo il GPS, 50 per posizione: si tolgono prima di fare la velocità
HOP = 200  # metri: quanto si deve spostare, in un tratto o in due di fila, perché la velocità sia credibile
STILL = 150  # metri: chi resta qui dentro non si è spostato, anche con un GPS che balla molto
FIXED = 3600  # secondi nello stesso posto per dirla fissa
ON_FOOT = 900  # secondi a passo d'uomo prima di dirlo a piedi
LEFT, WALKED = 1800, 300  # se era su un mezzo: mezz'ora e 300 metri a passo d'uomo dopo l'ultimo tratto veloce
SHORT, TOP = 20, 200  # secondi e km/h: due posizioni troppo ravvicinate, o una velocità così, sono un orario o una posizione sbagliati
SSID = re.compile(r"[A-Z0-9]{3,}-([789])")

Role = Tuple[str, str]  # "vehicle", "foot", "fixed" o "" se non si sa ancora; e il perché


def _hours(seconds: float) -> str:
    return f"{round(seconds / 60)} minuti" if seconds < 5400 else f"{round(seconds / 3600)} ore"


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
