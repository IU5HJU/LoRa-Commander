"""Posizioni delle radio DMR (LRRP) con una chiavetta RTL-SDR: impostazioni e lettura delle righe di dsd-fme.

dsd-fme è un programma a parte (docs/dmr.md): riceve, decodifica e aggiunge a un file una riga per ogni posizione.
La voce non si ascolta e non si registra.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from .events import base

BOARD = "dmr"  # id della scheda: vale anche per le posizioni in archivio
DEFAULT = {"on": False, "frequency": None, "group": "GRUPPO 1", "radios": {}}  # radios: ID -> nome e operatore
NAME = 8  # caratteri del nome accanto all'ID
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
    """Ricezione, frequenza e gruppo scritti nella pagina, o ValueError con una frase da mostrare."""
    on, group = data.get("on"), data.get("group")
    if type(on) is not bool or not isinstance(group, str):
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
    return {"on": on, "frequency": frequency, "group": group}


def paired(radios: dict, radio: str, name: str, call: str, members: Iterable[str]) -> dict:
    """Le radio conosciute dopo aver dato a una un nome, un operatore dell'evento, o nessuno dei due."""
    if not all(isinstance(v, str) for v in (radio, name, call)) or not re.fullmatch(r"\d{1,8}", radio.strip()) or not int(radio):
        raise ValueError("l'ID della radio è un numero, al massimo di 8 cifre")
    radio, name, call = str(int(radio)), " ".join(name.split()), base(call)
    if len(name) > NAME:
        raise ValueError(f"il nome può avere al massimo {NAME} caratteri: l'ID si vede sempre")
    if call and call not in members and call != radios.get(radio, {}).get("call"):
        raise ValueError(f"{call} non è un operatore dell'evento aperto")
    radios = {k: v for k, v in radios.items() if k != radio}
    if name or call:
        radios[radio] = {"name": name, "call": call}
    if len(radios) > 500:
        raise ValueError("troppe radio: al massimo 500")
    return radios


def label(settings: dict, radio: str) -> str:
    """L'ID c'è sempre: «GRUPPO 1 · 1234 Alfa», oppure «1234 Alfa · N0CALL» se la radio è di un operatore."""
    known = settings["radios"].get(radio, {})
    shown = " ".join(filter(None, [radio, known.get("name")]))
    return f"{shown} · {known['call']}" if known.get("call") else f"{settings['group']} · {shown}"


def device(settings: dict, radio: str) -> str:
    """Come la radio compare nell'evento: apparato di un operatore (N0CALL-DMR1234), oppure solo il suo ID."""
    call = settings["radios"].get(radio, {}).get("call")
    return f"{call}-DMR{radio}" if call else radio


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
