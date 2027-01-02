"""METAR e ATIS: il meteo degli aeroporti, letto nei messaggi fra aerei e terra (ACARS e VDL Mode 2)."""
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
# ATIS: VHHH ARR ATIS G 1407Z ... WIND 090/06KT. VIS 10KM. T23 DP18. QNH 1022HPA; oppure ATIS YPPH S 080532 WND: 300/20 TMP: 31 QNH: 1014
ATIS = re.compile(r"\b([A-Z]{4}) (?:(?:ARR|DEP|ENR) )?ATIS [A-Z] (\d{2})(\d{2})Z|\bATIS ([A-Z]{4}) [A-Z] (\d{2})(\d{2})(\d{2})\b")
ATIS_OLDEST, ATIS_LONG = 3 * 3600, 1500  # l'ATIS si rifà ogni mezz'ora o ora; quanto testo può occupare
ATIS_WIND = re.compile(r"\bWI?ND\b:?[A-Z0-9 :]{0,25}?\b(\d{3}|VRB) ?(?:DEG(?:REES)? ?)?(/?) ?(\d{1,2})(?!\d)(?: ?G(\d{2}))? ?(KT|MPS|KMH)?\b")
SIGNED = r"(M|MS|MINUS |-)? ?(\d{1,2})(?!\d)"
ATIS_TEMP = re.compile(r"\b(?:TE?MP(?:ERATURE)?\b:? ?" + SIGNED + r"|T ?" + SIGNED + r"(?= ?/? ?DP))")  # la sola T può essere una via di rullaggio: vale se segue DP
ATIS_DEW = re.compile(r"\b(?:DPT?|DEW ?POINT|DEW) ?:? ?" + SIGNED)
ATIS_QNH = re.compile(r"\bQNH ?:? ?(\d{3,4})(?!\d)")
REPORTS = ("metar", "atis")  # le fonti che sono misure di un aeroporto
TOPIC = re.compile(r"\b(?:METAR|SPECI|TAF|ATIS|QNH|SIGMET|CAVOK|NOSIG|VOLMET)\b")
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


def _signed(sign: Optional[str], digits: Optional[str]) -> Optional[float]:
    return None if digits is None else float(digits) * (-1 if sign else 1)


def richness(w: Weather) -> int:
    return sum(v is not None for v in (w.temp, w.humidity, w.wind, w.gust, w.wind_dir, w.pressure))


def about(text: str) -> bool:
    """Il messaggio parla di meteo? Serve a sapere se da qui ne passa, anche quando non si riesce a leggerlo."""
    return bool(TOPIC.search(text) or START.search(text))


def read_atis(board_id: str, text: str, now: float) -> List[Weather]:
    """Gli ATIS di un messaggio: il testo cambia da un aeroporto all'altro, si prende solo ciò che è scritto in modo chiaro."""
    found, text = {}, re.sub(r"\s+", " ", text)
    starts = list(ATIS.finditer(text))
    for start in starts:
        code = start[1] or start[4]
        airport = airports().get(code)
        if not airport or code in found:  # l'intestazione si ripete nello stesso messaggio
            continue
        today = datetime.fromtimestamp(now, timezone.utc)
        if start[1]:  # c'è solo l'ora: è l'ultima volta che è stata quell'ora
            times = [when(d.day, int(start[2]), int(start[3]), now) for d in (today + timedelta(days=1), today, today - timedelta(days=1))]
            ts = next((t for t in times if t is not None), None)
        else:
            ts = when(int(start[5]), int(start[6]), int(start[7]), now)
        if ts is None or ts < now - ATIS_OLDEST:
            continue
        end = next((s.start() for s in starts if s.start() > start.start() and (s[1] or s[4]) != code), len(text))
        body = text[start.end():min(end, start.end() + ATIS_LONG)]
        wind, temp, dew, qnh, values = ATIS_WIND.search(body), ATIS_TEMP.search(body), ATIS_DEW.search(body), ATIS_QNH.search(body), {}
        if wind and (wind[2] or wind[5]):
            factor = SPEED[wind[5] or "KT"]
            values.update(wind=round(int(wind[3]) * factor, 1), gust=round(int(wind[4]) * factor, 1) if wind[4] else None)
        else:
            wind = None
        if temp:
            degrees, point = _signed(temp[1] or temp[3], temp[2] or temp[4]), _signed(dew[1], dew[2]) if dew else None
            values.update(temp=degrees, humidity=None if point is None or point > degrees else humidity(degrees, point))
        if qnh:
            values["pressure"] = float(qnh[1])
        values = clean(values)
        if len(values) >= 2:
            found[code] = Weather(board_id, code, "atis", ts, place=airport.name, **direction(values, wind[1] if wind and wind[1] != "VRB" else None))
    return list(found.values())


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
