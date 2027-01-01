"""METAR: il meteo degli aeroporti, letto nei messaggi fra aerei e terra (ACARS e VDL Mode 2)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import List, NamedTuple, Optional

from .model import Weather
from .weather import clean, direction

DATA = Path(__file__).with_name("data") / "aeroporti.csv"
OLDEST, AHEAD = 12 * 3600, 900  # un aereo può chiedere anche un METAR di ore prima
# LIRQ 010850Z AUTO 12004G15KT 090V150 9999 -RA FEW030 08/M01 Q1018 NOSIG; nei messaggi può andare a capo fra un gruppo e l'altro
START = re.compile(r"\b([A-Z]{4})\s+(\d{2})(\d{2})(\d{2})Z\s+(?:(?:AUTO|COR)\s+)?(?=(?:\d{3}|VRB|///)\d{2,3}|/////)")
STOP = re.compile(r"=|\bTAF\b|\b(?:NOSIG|BECMG|TEMPO|RMK)\b|\b[A-Z]{4}\s+\d{6}Z")
WIND = re.compile(r"\b(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS|KMH)\b")
TEMP = re.compile(r"\s(M?\d{2})/(M?\d{2})?(?=\s|$)")
QNH = re.compile(r"\b(?:Q(\d{4})|A(\d{4}))\b")
SPEED = {"KT": 1.852, "MPS": 3.6, "KMH": 1.0}


class Airport(NamedTuple):
    name: str
    lat: float
    lon: float
    alt: int


@lru_cache(maxsize=1)
def airports() -> dict:
    rows = (line.split(";") for line in DATA.read_text(encoding="utf-8").splitlines() if line and line[0] != "#")
    return {code: Airport(name, float(lat), float(lon), int(alt)) for code, name, lat, lon, alt in rows}


def when(day: int, hour: int, minute: int, now: float) -> Optional[float]:
    """L'ora del METAR ha solo il giorno del mese: si prende quello più vicino. None se è vecchio o nel futuro."""
    today = datetime.fromtimestamp(now, timezone.utc)
    for date in (today, today - timedelta(days=1), today + timedelta(days=1)):
        if date.day == day and hour < 24 and minute < 60:
            ts = date.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
            return ts if now - OLDEST <= ts <= now + AHEAD else None
    return None


def humidity(temp: float, dew: float) -> float:
    """Umidità dalla temperatura e dal punto di rugiada (formula di Magnus)."""
    return min(100.0, round(100 * 10 ** (7.5 * dew / (237.7 + dew) - 7.5 * temp / (237.7 + temp))))


def read(board_id: str, text: str, now: float) -> List[Weather]:
    """Tutti i METAR di un messaggio. Un aeroporto sconosciuto o un'ora impossibile si scartano: di solito è un errore di ricezione."""
    found = {}
    text = re.sub(r"\s+", " ", text)
    for start in START.finditer(text):
        airport, ts = airports().get(start[1]), when(int(start[2]), int(start[3]), int(start[4]), now)
        if not airport or ts is None:
            continue
        body = text[start.end():]
        stop = STOP.search(body)
        body = " " + (body[:stop.start()] if stop else body[:160])
        wind, temp, qnh, values = WIND.search(body), TEMP.search(body), QNH.search(body), {}
        if wind:
            factor = SPEED[wind[4]]
            values.update(wind=round(int(wind[2]) * factor, 1), gust=round(int(wind[3]) * factor, 1) if wind[3] else None)
        if temp:
            degrees, dew = (None if t is None else float(t.replace("M", "-")) for t in temp.groups())
            values.update(temp=degrees, humidity=None if dew is None else humidity(degrees, dew))
        if qnh:
            values["pressure"] = float(qnh[1]) if qnh[1] else round(int(qnh[2]) * 0.338639, 1)
        values = clean(values)
        if len(values) >= 2:
            found[start[1]] = Weather(board_id, start[1], "metar", ts, place=airport.name, **direction(values, wind[1] if wind and wind[1] != "VRB" else None))
    return list(found.values())
