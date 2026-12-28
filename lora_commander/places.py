"""Dai nomi alle coordinate senza Internet: comuni italiani (data/comuni.csv, da GeoNames, CC BY 4.0) e locatori."""
from __future__ import annotations

import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple, Optional

DATA = Path(__file__).with_name("data") / "comuni.csv"
LOCATOR = re.compile(r"\b([A-R]{2}\d{2}[A-X]{2})\b", re.I)
WORD = r"[^\W\d_][\w'’.-]*"
SIDES = {"N": 0, "NNE": 22.5, "NE": 45, "ENE": 67.5, "E": 90, "ESE": 112.5, "SE": 135, "SSE": 157.5, "S": 180,
         "SSW": 202.5, "SW": 225, "WSW": 247.5, "W": 270, "WNW": 292.5, "NW": 315, "NNW": 337.5}
# "3 km E Acquasanta Terme (AP)", come scrive l'INGV; anche "3 km a SO di Norcia"
OFFSET = re.compile(r"(\d{1,3}(?:[.,]\d)?)\s*km\s+(?:a\s+)?([NSEWO]{1,3})\s+(?:di\s+|da\s+)?$", re.I)
# Un nome senza provincia vale solo dove ci si aspetta un luogo: molti comuni si chiamano come parole comuni.
BEFORE = re.compile(r"(?:\b(?:a|ad|di|da|presso|vicino|epicentro|localit[aà]|loc|zona|luogo|comune|terremoto|sisma|scossa|evento)"
                    r"[\s:.,-]*|[-–|:;,]\s*|^\s*)$", re.I)
WIDE = re.compile(r"\b(?:mare|adriatico|tirreno|ionio|jonio|ligure|canale|golfo|stretto|isol[ae]|costa)\b|\[", re.I)
NOT_PLACES = {"italia", "ora", "ala", "re", "ne", "vo", "lu", "meta", "massa", "magnitudo", "san", "santa", "monte", "terra",
              "forte", "costa", "zona", "campo", "centro", "data", "scala", "cento", "pace"}


class Place(NamedTuple):
    lat: float
    lon: float
    text: str


def plain(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


@lru_cache(maxsize=1)
def towns() -> dict:
    """nome semplificato -> {provincia: (lat, lon, nome)}"""
    out = {}
    with open(DATA, encoding="utf-8") as lines:
        for line in lines:
            if not line.startswith("#"):
                name, province, lat, lon = line.rstrip("\n").split(";")
                for part in {name, *name.split("/")}:  # nomi doppi, come Bolzano/Bozen
                    out.setdefault(plain(part), {})[province] = (float(lat), float(lon), name)
    return out


def _moved(lat: float, lon: float, before: str) -> tuple:
    match = OFFSET.search(before)
    if not match:
        return lat, lon, ""
    angle = SIDES.get(match[2].upper().replace("O", "W"))
    if angle is None:
        return lat, lon, ""
    distance = float(match[1].replace(",", ".")) / 111.2
    lat2 = lat + distance * math.cos(math.radians(angle))
    return lat2, lon + distance * math.sin(math.radians(angle)) / math.cos(math.radians(lat)), match[0]


def find_town(text: str) -> Optional[Place]:
    """Comune citato nel testo: prima con la sigla della provincia, poi da solo se il nome è di un comune soltanto."""
    known = towns()
    for match in re.finditer(r"\(\s*([A-Za-z]{2})\s*\)", text):
        words = list(re.finditer(WORD, text[:match.start()]))[-8:]
        for first in words:  # il nome più lungo possibile
            found = known.get(plain(text[first.start():match.start()]), {}).get(match[1].upper())
            if found:
                lat, lon, offset = _moved(found[0], found[1], text[:first.start()])
                return Place(lat, lon, f"{offset}{found[2]} ({match[1].upper()})")
    if WIDE.search(text):  # "Adriatico Centrale", "Isole Eolie": non è un punto
        return None
    words = list(re.finditer(WORD, text))
    for length in (7, 6, 5, 4, 3, 2, 1):
        for i in range(len(words) - length + 1):
            start, end = words[i].start(), words[i + length - 1].end()
            name = text[start:end]
            key = plain(name)
            if not name[0].isupper() or len(key) < 4 or key in NOT_PLACES or len(known.get(key, {})) != 1:
                continue
            if not (OFFSET.search(text[:start]) or BEFORE.search(text[:start])):
                continue
            if re.search(r"\b(?:ingv|emsc|usgs)[\s:-]*$", text[:start], re.I):  # "INGV Roma" è chi lo dice, non dove
                continue
            province, found = next(iter(known[key].items()))
            lat, lon, offset = _moved(found[0], found[1], text[:start])
            return Place(lat, lon, f"{offset}{found[2]} ({province})")
    return None


def locator(text: str) -> Optional[Place]:
    """Centro del quadrato di un locatore a sei caratteri (JN53os), largo circa 6 x 4 km."""
    match = LOCATOR.search(text)
    if not match:
        return None
    a, b, c, d, e, f = match[1].upper()
    lon = (ord(a) - 65) * 20 + int(c) * 2 + (ord(e) - 65) / 12 + 1 / 24 - 180
    lat = (ord(b) - 65) * 10 + int(d) + (ord(f) - 65) / 24 + 1 / 48 - 90
    return Place(lat, lon, match[1])
