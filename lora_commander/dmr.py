"""Posizioni delle radio DMR (LRRP) con una chiavetta RTL-SDR: impostazioni e lettura delle righe di dsd-fme.

dsd-fme è un programma a parte (docs/dmr.md): riceve, decodifica e aggiunge a un file una riga per ogni posizione.
La voce non si ascolta e non si registra.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

BOARD = "dmr"  # id della scheda: vale anche per le posizioni in archivio
DEFAULT = {"on": False, "frequency": None, "group": "GRUPPO 1", "names": {}}
LOW, HIGH = 24.0, 1766.0  # MHz che le chiavette con R820T ricevono
AREA = (34.0, 49.0, 5.0, 20.0)  # Italia e dintorni: un pacchetto rovinato mette la radio dall'altra parte del mondo


@dataclass
class Fix:
    radio: str
    lat: float
    lon: float
    speed: Optional[float]  # km/h
    course: Optional[int]  # gradi


def program() -> Optional[str]:
    """Dov'è dsd-fme: nel sistema, o compilato come dice docs/dmr.md."""
    own = Path.home() / "dsd-fme/inst/bin/dsd-fme"
    return shutil.which("dsd-fme") or (str(own) if own.is_file() else None)


def checked(data: dict) -> dict:
    """Impostazioni dalla pagina, o ValueError con una frase da mostrare."""
    on, group, names = data.get("on"), data.get("group"), data.get("names")
    if type(on) is not bool or not isinstance(group, str) or not isinstance(names, dict):
        raise ValueError("impostazioni della radio DMR non valide")
    text = str(data.get("frequency") or "").strip().replace(",", ".")
    frequency = None
    if text:
        if not re.fullmatch(r"\d{2,4}(\.\d{1,6})?", text) or not LOW <= float(text) <= HIGH:
            raise ValueError(f"la frequenza va scritta in MHz, da {LOW:g} a {HIGH:g}, per esempio 446.00625")
        frequency = float(text)
    elif on:
        raise ValueError("scrivi la frequenza in MHz")
    group = " ".join(group.split())
    if not 1 <= len(group) <= 40:
        raise ValueError("il nome del gruppo deve avere da 1 a 40 caratteri")
    clean = {}
    for radio, name in names.items():
        name = " ".join(str(name).split())
        if not re.fullmatch(r"\d{1,8}", radio) or not 1 <= len(name) <= 40:
            raise ValueError(f"nome di radio non valido: {radio[:20]} = {name[:20]}; si scrive ID = nome, uno per riga")
        clean[str(int(radio))] = name
    if len(clean) > 500:
        raise ValueError("troppi nomi: al massimo 500")
    return {"on": on, "frequency": frequency, "group": group, "names": clean}


def label(settings: dict, radio: str) -> str:
    return f"{settings['group']} · {settings['names'].get(radio) or radio}"


def parse(line: str) -> Optional[Fix]:
    """Data, ora, ID, latitudine, longitudine, km/h, gradi, separati da tabulazioni. ValueError se la posizione è impossibile."""
    parts = [p.strip() for p in line.split("\t")]
    if len(parts) < 5:
        return None
    try:
        radio, lat, lon = int(parts[2]), float(parts[3]), float(parts[4])
        speed = float(parts[5]) if len(parts) > 5 and parts[5] else None
        course = int(parts[6]) if len(parts) > 6 and parts[6] else None
    except ValueError:
        return None
    if radio <= 0:
        return None
    if not (AREA[0] <= lat <= AREA[1] and AREA[2] <= lon <= AREA[3]):
        raise ValueError("posizione fuori zona")
    if speed is not None and not 0 <= speed <= 400:
        speed = None
    return Fix(str(radio), lat, lon, speed, course if course is not None and 0 <= course < 360 else None)
