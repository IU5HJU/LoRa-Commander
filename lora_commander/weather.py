"""Meteo ricevuto via radio: valori dei sensori dei nodi e testi "METEO ..." mandati da una stazione."""
from __future__ import annotations

import re
from typing import Optional

from .model import Weather

NUMBER = r"\s*[:=]?\s*(-?\d+(?:[.,]\d+)?)"
# Esempi veri: METEO Bientina(Pi) - Temp: 7°C Umid: 91% Pioggia: 0.0mm Da mezzanotte: 0.0mm Vento: 0Km/h Pressione: 1008.13mb
#   METEO FIRENZE JN53os  - TEMP: 10°C RH: 68% PCPN : 0.0mm WSPD: 2Km/h WDIR: 112° QNH: 1015.92hPa
FIELDS = {
    "temp": re.compile(r"\btemp(?:eratura)?\.?" + NUMBER, re.I),
    "humidity": re.compile(r"\b(?:umid(?:it[aà])?|rh)\.?" + NUMBER, re.I),
    "rain": re.compile(r"\b(?:pioggia|pcpn)" + NUMBER, re.I),
    "rain_day": re.compile(r"\bda mezzanotte" + NUMBER, re.I),
    "wind": re.compile(r"\b(?:vento|wspd)" + NUMBER + r"\s*km/h", re.I),
    "gust": re.compile(r"\braffic(?:a|he)" + NUMBER + r"\s*km/h", re.I),
    "pressure": re.compile(r"\b(?:press(?:ione)?|qnh)\.?" + NUMBER, re.I),
}
# Fuori da questi limiti il valore è un errore e si scarta.
LIMITS = {"temp": (-50, 60), "humidity": (1, 100), "rain": (0, 500), "rain_day": (0, 2000), "wind": (0, 400),
          "gust": (0, 400), "pressure": (850, 1100), "pressure_local": (300, 1100)}
TITLE = re.compile(r"\s*meteo\b\s*(.*?)\s*(?:-|:|\btemp)", re.I)


# Soglie di attenzione (gialla, rossa) scelte per questo programma: non sono le allerte ufficiali.
ALERTS = {
    "rain": ("pioggia", "mm", 10, 30),
    "rain_day": ("pioggia da mezzanotte", "mm", 50, 100),
    "wind": ("vento", "km/h", 40, 62),
    "gust": ("raffica", "km/h", 60, 90),
    "temp": ("gelo", "°C", 0, -5),  # qui conta scendere
}


def alert(values: dict) -> dict:
    """Livello (0 normale, 1 giallo, 2 rosso), motivi, campi oltre una soglia e, fra questi, quelli oltre la rossa."""
    level, reasons, fields, over_red = 0, [], [], []
    for key, (name, unit, yellow, red) in ALERTS.items():
        value = values.get(key)
        if value is None:
            continue
        sign = -1 if red < yellow else 1
        reached = (value * sign >= yellow * sign) + (value * sign >= red * sign)
        if reached:
            level = max(level, reached)
            reasons.append(f"{name} {value:g} {unit}".replace(".", ","))
            fields.append(key)
            if reached == 2:
                over_red.append(key)
    return {"level": level, "reasons": reasons, "fields": fields, "red": over_red}


def clean(values: dict) -> dict:
    """Solo i valori presenti e credibili."""
    out = {}
    for key, value in values.items():
        low, high = LIMITS[key]
        if value is not None and low <= float(value) <= high:
            out[key] = float(value)
    return out


def from_text(board_id: str, station: str, text: str, ts: float) -> Optional[Weather]:
    """Legge un testo METEO; None se non lo è o se contiene meno di due valori."""
    title = TITLE.match(text)
    if not title:
        return None
    found = {key: pattern.search(text) for key, pattern in FIELDS.items()}
    values = clean({key: m[1].replace(",", ".") for key, m in found.items() if m})
    if len(values) < 2:
        return None
    return Weather(board_id, station, "text", ts, place=title[1][:40], **values)


def from_meshcom(board_id: str, station: str, item: dict, ts: float) -> Optional[Weather]:
    """Telemetria di un nodo MeshCom. Lo zero vuol dire "sensore assente": il nodo manda comunque tutti i campi."""
    def number(key: str) -> float:
        return float(item.get(key) or 0)

    humidity, local, sea, inside, outside = map(number, ("hum", "qfe", "qnh", "temp1", "temp2"))
    # temp2 è il sensore esterno, se c'è. Zero gradi è un valore vero solo se un altro sensore funziona.
    temp = outside or inside
    if not (temp or humidity or local):
        return None
    values = clean({"temp": temp, "humidity": humidity or None, "pressure": sea or None,
                    "pressure_local": local or None})
    return Weather(board_id, station, "sensor", ts, **values) if values else None
