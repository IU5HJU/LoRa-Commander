"""Mappa meteo: dalle misure sparse delle stazioni a una griglia di valori, senza Internet.

Le stazioni non sono tutte buone: sensori in casa, pressioni non tarate. Ognuna si confronta con le vicine e chi è troppo diversa si scarta.
I METAR sono misure di aeroporto: pesano di più e non si scartano. Lontano dalle stazioni non si inventa niente: lì la mappa resta vuota.
"""
from __future__ import annotations

import math
from statistics import median
from typing import List, Optional

from .metar import airports

METAR_AGE = 5400.0  # un METAR esce ogni mezz'ora, o ogni ora
AGE = 3600.0
STEP = 0.04  # gradi, circa 4 km
TRUST = 4.0  # peso di un METAR
NEAR, ENOUGH = 60.0, 3  # km entro cui si cercano le vicine con cui confrontarsi, e quante ne servono
# campo: (scarto massimo dalle vicine, km coperti da una stazione)
FIELDS = {"temp": (5.0, 25.0), "humidity": (30.0, 25.0), "pressure": (5.0, 45.0)}


def km(a: dict, lat: float, lon: float) -> float:
    return math.hypot((a["lat"] - lat) * 111.2, (a["lon"] - lon) * 111.2 * math.cos(math.radians(lat)))


def latest(rows: List[dict], field: str, now: float) -> List[dict]:
    """La misura fresca più recente di ogni stazione, se ha una posizione."""
    found = {}
    for w in rows:
        if w.get(field) is None or w.get("lat") is None or w.get("off") or now - w["ts"] > (METAR_AGE if w["source"] == "metar" else AGE):
            continue
        if w["station"] not in found or w["ts"] > found[w["station"]]["ts"]:
            found[w["station"]] = w
    return [{"station": w["station"], "lat": w["lat"], "lon": w["lon"], "value": w[field], "metar": w["source"] == "metar" or w["station"] in airports()} for w in found.values()]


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


def build(rows: List[dict], now: float) -> dict:
    out = {}
    for field, (limit, reach) in FIELDS.items():
        good, bad = check(latest(rows, field, now), limit)
        out[field] = {"grid": grid(good, reach), "used": good, "discarded": bad}
    return {"ts": now, "fields": out}
