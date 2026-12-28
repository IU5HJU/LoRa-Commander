"""Meteo ricevuto via radio: valori dei sensori dei nodi e testi "METEO ..." mandati da una stazione."""
from __future__ import annotations

import re
from typing import Optional

from .model import Weather

NUMBER = r"\s*[:=]?\s*(-?\d+(?:[.,]\d+)?)"
# Esempi veri: METEO Bientina(Pi) - Temp: 7°C Umid: 91% Pioggia: 0.0mm Da mezzanotte: 0.0mm Vento: 0Km/h Pressione: 1008.13mb
#   METEO FIRENZE JN53os  - TEMP: 10°C RH: 68% PCPN : 0.0mm WSPD: 2Km/h WDIR: 112° QNH: 1015.92hPa
#   WX N0CALL-10 Montecarelli (FI) JN53pb TEMP: 4.6C HUM: 87% PRESS: 937.6hPa VENTO: 15.6km/h 29deg PIOGGIA: 0.00mm METEO: Nuvoloso
FIELDS = {
    "temp": re.compile(r"\btemp(?:eratura)?\.?" + NUMBER, re.I),
    "humidity": re.compile(r"\b(?:umid(?:it[aà])?|hum|rh)\.?" + NUMBER, re.I),
    "rain": re.compile(r"\b(?:pioggia|pcpn)" + NUMBER, re.I),
    "rain_day": re.compile(r"\bda mezzanotte" + NUMBER, re.I),
    "wind": re.compile(r"\b(?:vento|wspd)" + NUMBER + r"\s*km/h", re.I),
    "gust": re.compile(r"\braffic(?:a|he)" + NUMBER + r"\s*km/h", re.I),
    "pressure": re.compile(r"\b(?:press(?:ione)?|qnh)\.?" + NUMBER, re.I),
}
# Direzione: "WDIR: 112°" oppure subito dopo la velocità, "VENTO: 15.6km/h 29deg".
DIRECTION = re.compile(r"\bwdir\s*[:=]?\s*(\d{1,3})\b|\b(?:vento|wspd)\s*[:=]?\s*[\d.,]+\s*km/h\s+(\d{1,3})\s*(?:deg|°)", re.I)
# Fuori da questi limiti il valore è un errore e si scarta.
LIMITS = {"temp": (-50, 60), "humidity": (1, 100), "rain": (0, 500), "rain_day": (0, 2000), "wind": (0, 400),
          "gust": (0, 400), "pressure": (850, 1100), "pressure_local": (300, 1100)}
SEA_LEVEL = 960
TITLE = re.compile(r"\s*(?:meteo|wx)\b\s*(?:(?=[A-Z]*\d)[A-Z0-9]{3,8}(?:-\d{1,2})?\s+)?(.*?)\s*(?:-|:|\btemp)", re.I)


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


def direction(values: dict, degrees: Optional[str]) -> dict:
    """Aggiunge la direzione, che da sola o con vento zero non dice nulla (molte stazioni ferme mandano 000)."""
    if values.get("wind") and degrees and degrees.strip(" .") and int(degrees) <= 360:
        values["wind_dir"] = float(int(degrees) % 360)
    return values


def from_text(board_id: str, station: str, text: str, ts: float) -> Optional[Weather]:
    """Legge un testo METEO; None se non lo è o se contiene meno di due valori."""
    title = TITLE.match(text)
    if not title:
        return None
    found = {key: pattern.search(text) for key, pattern in FIELDS.items()}
    values = clean({key: m[1].replace(",", ".") for key, m in found.items() if m})
    if len(values) < 2:
        return None
    if values.get("pressure", 1000) < SEA_LEVEL:  # sotto non è una pressione al livello del mare: è quella in quota
        values["pressure_local"] = values.pop("pressure")
    toward = DIRECTION.search(text)
    direction(values, toward and (toward[1] or toward[2]))
    return Weather(board_id, station, "text", ts, place=title[1][:40], **values)


# Meteo APRS: 220/004g005t077r000p000P000h50b09900 (gradi/miglia orarie, Fahrenheit, centesimi di pollice, decimi di hPa)
APRS = re.compile(r"(?:c?(?P<dir>\d{3}|\.{3}| {3})[/s](?P<wind>\d{3}|\.{3}| {3}))?g(?P<gust>\d{3}|\.{3}| {3})t(?P<temp>-?\d{2,3}|\.{3}| {3})(?P<rest>.*)")


def from_aprs(board_id: str, station: str, comment: str, ts: float) -> Optional[Weather]:
    """Dati di una stazione meteo APRS, dal testo che segue la posizione."""
    match = APRS.match(comment)
    if not match:
        return None

    def number(text: Optional[str], factor: float) -> Optional[float]:
        return round(int(text) * factor, 1) if text and text.strip(" .") else None

    rest = {}
    for item in re.finditer(r"([rpPhb])(\d{2,5})", re.match(r"(?:[rpPhbLls#][\d. ]+)*", match["rest"])[0]):
        rest.setdefault(item[1], item[2])
    temp = number(match["temp"], 1)
    values = clean({"temp": None if temp is None else round((temp - 32) / 1.8, 1), "wind": number(match["wind"], 1.609344),
                    "gust": number(match["gust"], 1.609344), "rain": number(rest.get("r"), 0.254),
                    "rain_day": number(rest.get("P"), 0.254), "pressure": number(rest.get("b"), 0.1),
                    "humidity": 100 if rest.get("h") == "00" else number(rest.get("h"), 1)})
    return Weather(board_id, station, "sensor", ts, **direction(values, match["dir"])) if len(values) >= 2 else None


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
