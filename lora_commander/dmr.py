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

# Due reti separate: quella civile è la normale, quella radioamatoriale serve in casi eccezionali. Una chiavetta ne riceve una alla volta.
BOARDS = {"civil": "dmr", "ham": "dmr-ham"}  # rete -> id della scheda: vale anche per le posizioni in archivio
USES = {board: use for use, board in BOARDS.items()}
TITLES = {"civil": "Radio DMR", "ham": "Radio DMR radioamatori"}
DEFAULT = {"on": False, "use": "civil", "civil": {"frequency": None, "group": "GRUPPO 1", "radios": {}},  # radios: ID -> nome
           "ham": {"frequency": None, "group": "RADIOAMATORI", "radios": {}}}
CALL = re.compile(r"(?:[A-Z]{1,2}|[A-Z][0-9]|[0-9][A-Z])[0-9][A-Z]{2,4}")  # nominativo di una persona: IU5ABC, I5ABC, 9A1AB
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


def load(saved: Optional[dict]) -> dict:
    """Impostazioni dall'archivio, anche di quando la rete era una sola."""
    saved = saved or {}
    if "group" in saved:
        radios = {k: r.get("name") or r.get("call", "") for k, r in (saved.get("radios") or {}).items()}
        saved = {"on": saved.get("on", False), "civil": {"frequency": saved.get("frequency"), "group": saved["group"], "radios": radios}}
    return {**DEFAULT, **{k: v for k, v in saved.items() if k in DEFAULT}}


def checked(current: dict, data: dict) -> dict:
    """Che cosa ricevere, frequenza e gruppo delle due reti, o ValueError con una frase da mostrare."""
    on, use = data["on"], data["use"]
    if type(on) is not bool or use not in BOARDS:
        raise ValueError("impostazioni della radio DMR non valide")
    new = {**current, "on": on, "use": use}
    for kind, title in (("civil", "rete civile"), ("ham", "rete radioamatoriale")):
        group, text = data[kind]["group"], str(data[kind]["frequency"] or "").strip().replace(",", ".")
        frequency = None
        if text:
            if not re.fullmatch(r"\d{2,4}(\.\d{1,6})?", text) or not LOW <= float(text) <= HIGH:
                raise ValueError(f"{title}: la frequenza va scritta in MHz, da {LOW:g} a {HIGH:g}, per esempio 446.00625")
            frequency = float(text)
        elif on and use == kind:
            raise ValueError(f"{title}: scrivi la frequenza in MHz")
        group = " ".join(group.split())
        if not 1 <= len(group) <= 40:
            raise ValueError(f"{title}: il nome del gruppo deve avere da 1 a 40 caratteri")
        new[kind] = {**current[kind], "frequency": frequency, "group": group}
    return new


def call_of(name: str) -> str:
    """Il nominativo, se il nome dato alla radio lo è: solo così una radio civile si abbina a un radioamatore."""
    return name if CALL.fullmatch(name) else ""


def number(radio: str) -> str:
    if not isinstance(radio, str) or not re.fullmatch(r"\d{1,8}", radio.strip()) or not int(radio):
        raise ValueError("l'ID della radio è un numero, al massimo di 8 cifre")
    return str(int(radio))


def named(radios: dict, radio: str, name: str) -> dict:
    """I nomi delle radio dopo averne cambiato, o tolto, uno."""
    if not isinstance(name, str):
        raise ValueError("nome non valido")
    name = " ".join(name.split())
    name = name.upper() if CALL.fullmatch(name.upper()) else name
    if len(name) > NAME:
        raise ValueError(f"il nome può avere al massimo {NAME} caratteri: l'ID si vede sempre")
    radios = {k: v for k, v in radios.items() if k != radio}
    if name:
        radios[radio] = name
    if len(radios) > 500:
        raise ValueError("troppe radio: al massimo 500")
    return radios


def label(network: dict, radio: str, call: str = "") -> str:
    """L'ID c'è sempre: «GRUPPO 1 · 1234 Alfa». Senza un nome si mostra il nominativo, se si conosce."""
    return f"{network['group']} · {radio} {network['radios'].get(radio) or call}".rstrip()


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
