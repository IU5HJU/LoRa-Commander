"""Mappa meteo: dalle misure sparse delle stazioni a una griglia di valori, senza Internet.

Le stazioni non sono tutte buone: sensori in casa, pressioni non tarate. Ognuna si confronta con le vicine e chi è troppo diversa si scarta.
Prima si toglie l'errore di pressione già misurato (correction.py). I METAR sono misure di aeroporto: pesano di più e non si scartano. Lontano dalle stazioni non si inventa niente: lì la mappa resta vuota.
"""
from __future__ import annotations

import math
from statistics import median
from typing import Callable, List, Optional

from .metar import REPORTS, airports

METAR_AGE = 5400.0  # un METAR esce ogni mezz'ora, o ogni ora
AGE = 3600.0
STEP = 0.04  # gradi, circa 4 km
TRUST = 4.0  # peso di un METAR
HIGH = 600  # metri: un aeroporto di montagna non dice il tempo della pianura, e la sua pressione al livello del mare è incerta
QNH_CUT = 0.5  # hPa: il QNH dei METAR è troncato all'intero, in media manca mezzo hPa
AROUND = 100.0  # km: i METAR più lontani da ogni stazione non servono
NEAR, ENOUGH = 60.0, 3  # km entro cui si cercano le vicine con cui confrontarsi, e quante ne servono
# campo: (scarto massimo dalle vicine, km coperti da una stazione)
FIELDS = {"temp": (5.0, 25.0), "humidity": (30.0, 25.0), "pressure": (5.0, 45.0)}


def km(a: dict, lat: float, lon: float) -> float:
    return math.hypot((a["lat"] - lat) * 111.2, (a["lon"] - lon) * 111.2 * math.cos(math.radians(lat)))


def latest(rows: List[dict], field: str, now: float, error: Callable = lambda *_: None) -> List[dict]:
    """La misura fresca più recente di ogni stazione, se ha una posizione. error(stazione, lat, lon): di quanto sbaglia la pressione, o None."""
    found, out = {}, []
    for w in rows:
        if w.get(field) is None or w.get("lat") is None or w.get("off") or now - w["ts"] > (METAR_AGE if w["source"] in REPORTS else AGE):
            continue
        if w["station"] not in found or w["ts"] > found[w["station"]]["ts"]:
            found[w["station"]] = w
    for w in found.values():
        airport = airports().get(w["station"])
        item = {"station": w["station"], "lat": w["lat"], "lon": w["lon"], "value": w[field], "metar": w["source"] in REPORTS or bool(airport)}
        if airport and airport.alt > HIGH:
            continue
        if field == "pressure":
            wrong = -QNH_CUT if item["metar"] else error(w["station"], w["lat"], w["lon"])
            if wrong is not None:
                item["value"] = round(w[field] - wrong, 1)
                if not item["metar"]:
                    item["error"] = wrong
        out.append(item)
    return out


def around(metars: List[dict], rows: List[dict]) -> List[dict]:
    """I METAR vicini ad almeno una stazione."""
    places = {(round(w["lat"], 1), round(w["lon"], 1)) for w in rows if w.get("lat") is not None}
    return [m for m in metars if any(km(m, *p) <= AROUND for p in places)]


def check(stations: List[dict], limit: float) -> tuple:
    """Divide le stazioni in buone e scartate, una alla volta dalla peggiore: una sbagliata non deve far scartare le sue vicine."""
    good, bad = list(stations), []
    while True:
        worst, most = None, limit
        for s in good:
            if s["metar"]:
                continue
            near = [o for o in good if o is not s and km(o, s["lat"], s["lon"]) <= NEAR]
            if len(near) < ENOUGH:
                continue
            expected = median(v for o in near for v in [o["value"]] * (int(TRUST) if o["metar"] else 1))
            if abs(s["value"] - expected) > most:
                worst, most = {**s, "expected": round(expected, 1)}, abs(s["value"] - expected)
        if worst is None:
            return good, bad
        bad.append(worst)
        good = [s for s in good if s["station"] != worst["station"]]


def grid(stations: List[dict], reach: float) -> Optional[dict]:
    """Media pesata con la distanza. None nei quadretti senza una stazione entro reach km."""
    if len(stations) < ENOUGH:
        return None
    rows = {}
    for s in stations:  # solo i quadretti attorno alle stazioni: una lontana non deve riempire la memoria di vuoto
        down, across = math.ceil(reach / 111.2 / STEP), math.ceil(reach / (111.2 * math.cos(math.radians(s["lat"]))) / STEP)
        y, x = round(s["lat"] / STEP), round(s["lon"] / STEP)
        for j in range(y - down, y + down + 1):
            for i in range(x - across, x + across + 1):
                away = km(s, j * STEP, i * STEP)
                if away <= reach:
                    weight = (TRUST if s["metar"] else 1.0) * (1 - away / reach) ** 2 / (away * away + 25) + 1e-9
                    total = rows.setdefault((j, i), [0.0, 0.0])
                    total[0] += weight
                    total[1] += weight * s["value"]
    return {"step": STEP, "cells": [[j, i, round(v / w, 1)] for (j, i), (w, v) in sorted(rows.items())]}


def build(rows: List[dict], now: float, error: Callable = lambda *_: None) -> dict:
    out = {}
    for field, (limit, reach) in FIELDS.items():
        good, bad = check(latest(rows, field, now, error), limit)
        out[field] = {"grid": grid(good, reach), "used": good, "discarded": bad}
    return {"ts": now, "fields": out}
