"""Posizioni delle radio DMR (LRRP) con una chiavetta RTL-SDR: impostazioni e lettura delle righe di dsd-fme.

dsd-fme è un programma a parte (docs/dmr.md): riceve, decodifica e aggiunge a un file una riga per ogni posizione.
La voce non si ascolta e non si registra.
"""
from __future__ import annotations

import math
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import List, Optional

# Ogni rete ha la sua frequenza, il suo gruppo e i suoi nomi. Quelle civili sono le normali, le radioamatoriali un caso eccezionale.
KINDS = ("civil", "ham")
MOST = 10  # reti
FIRST = {"id": 1, "kind": "ham", "frequency": None, "group": "GRUPPO 1", "on": True, "weak": False, "priority": False, "radios": {}}  # radios: ID -> nome; weak: segnale debole, di qualunque marca
DEFAULT = {"on": False, "next": 2, "networks": [FIRST]}  # next: i numeri delle reti tolte non si riusano, stanno nei registri
CALL = re.compile(r"(?:[A-Z]{1,2}|[A-Z][0-9]|[0-9][A-Z])[0-9][A-Z]{2,4}")  # nominativo di una persona: IU5ABC, I5ABC, 9A1AB
NAME = 8  # caratteri del nome accanto all'ID
AGAIN = 15.0  # secondi: sotto, la stessa radio è un secondo tentativo e non un altro giro
LOW, HIGH = 24.0, 1766.0  # MHz che le chiavette con R820T ricevono
FASTEST, MARGIN = 300.0, 1.0  # km/h e km: oltre, nemmeno un elicottero
FAR = 100.0  # km dalle altre radio della rete
HOLD, APART, NEAR = 3600.0, 5.0, 20.0  # una posizione dubbia aspetta un'ora la conferma, che deve arrivare dopo 5 secondi e entro 20 km
AREA = (34.0, 49.0, 5.0, 20.0)  # Italia e dintorni: un pacchetto rovinato mette la radio dall'altra parte del mondo


@dataclass
class Fix:
    radio: str
    lat: float
    lon: float
    speed: Optional[float]  # km/h
    course: Optional[int]  # gradi


def program(name: str = "dsd-fme") -> Optional[str]:
    """Dov'è dsd-fme, o dmr-ricevi: nel sistema, o compilato come dice docs/dmr.md."""
    own = Path.home() / "dsd-fme/inst/bin" / name
    return shutil.which(name) or (str(own) if own.is_file() else None)


def board_id(network: dict) -> str:
    """L'id della scheda: vale anche per le posizioni in archivio."""
    return "dmr" if network["id"] == 1 else f"dmr-{network['id']}"


def is_board(board: str) -> bool:
    return board == "dmr" or board.startswith("dmr-")


def member(network: dict, radio: str) -> str:
    """Una radio nell'evento con il suo ID. Lo stesso ID su due reti sono due radio: dalla seconda in poi c'è il numero della rete."""
    return f"DMR{radio}" + ("" if network["id"] == 1 else f"G{network['id']}")


def load(saved: Optional[dict]) -> dict:
    """Impostazioni dall'archivio, anche di quando la rete era una, o una civile e una radioamatoriale."""
    saved = saved or {}
    if "networks" in saved:
        return {**DEFAULT, **saved, "networks": [{**FIRST, "kind": "civil", **n} for n in saved["networks"]]}
    if "group" in saved:  # la prima versione: una rete sola, con i nomi in due forme diverse
        radios = {k: r.get("name") or r.get("call", "") for k, r in (saved.get("radios") or {}).items()} or dict(saved.get("names") or {})
        saved = {"on": saved.get("on"), "civil": {"frequency": saved.get("frequency"), "group": saved["group"], "radios": radios}}
    networks = []
    for number, kind in enumerate(KINDS, 1):
        old = saved.get(kind)
        if old and (kind == "civil" or old["frequency"] or old["radios"]):
            networks.append({**FIRST, **old, "id": number, "kind": kind, "on": saved.get("use", "civil") == kind})
    return {"on": bool(saved.get("on")), "next": len(networks or [1]) + 1, "networks": networks or [FIRST]}


def checked(current: dict, data: dict) -> dict:
    """Le reti scritte nella pagina, o ValueError con una frase da mostrare."""
    if type(data["on"]) is not bool or not isinstance(data["networks"], list) or not 1 <= len(data["networks"]) <= MOST:
        raise ValueError(f"le frequenze DMR possono essere da 1 a {MOST}")
    known, new, upcoming = {n["id"]: n for n in current["networks"]}, [], current["next"]
    for row in data["networks"]:
        group, text = " ".join(row["group"].split()), str(row["frequency"] or "").strip().replace(",", ".")
        if not 1 <= len(group) <= 40:
            raise ValueError("il nome del gruppo deve avere da 1 a 40 caratteri")
        if row["kind"] not in KINDS or type(row["on"]) is not bool or type(row.get("weak", False)) is not bool:
            raise ValueError(f"{group}: impostazioni non valide")
        frequency = None
        if text:
            if not re.fullmatch(r"\d{2,4}(\.\d{1,6})?", text) or not LOW <= float(text) <= HIGH:
                raise ValueError(f"{group}: la frequenza va scritta in MHz, da {LOW:g} a {HIGH:g}, per esempio 446.00625")
            frequency = float(text)
        elif data["on"] and row["on"]:
            raise ValueError(f"{group}: scrivi la frequenza in MHz")
        old = known.pop(row.get("id"), None)
        if old is None:
            if row.get("id") is not None:
                raise ValueError(f"{group}: questa frequenza è già stata tolta, ricarica la pagina")
            old, upcoming = {**FIRST, "id": upcoming, "radios": {}}, upcoming + 1
        new.append({**old, "kind": row["kind"], "frequency": frequency, "group": group, "on": row["on"], "weak": row.get("weak", old["weak"])})
    used = [n["frequency"] for n in new if n["on"] and n["frequency"]]
    if len(set(used)) < len(used):
        raise ValueError("la stessa frequenza è scritta due volte")
    if len({n["group"].upper() for n in new}) < len(new):
        raise ValueError("due gruppi hanno lo stesso nome: sulla mappa non si distinguerebbero")
    return {"on": data["on"], "next": upcoming, "networks": new}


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


def distance(a: tuple, b: tuple) -> float:
    """km fra due punti (latitudine, longitudine): basta l'approssimazione piana."""
    return math.hypot(a[0] - b[0], (a[1] - b[1]) * math.cos(math.radians(a[0]))) * 111.2


def doubt(place: tuple, now: float, last: Optional[tuple], others: List[tuple], known: bool) -> str:
    """Perché una posizione non convince, o "": dsd-fme lascia passare anche pacchetti con il codice di controllo sbagliato.
    last: ultima posizione e ora della radio; others: dove sono le altre della rete; known: la radio è stata scritta a mano."""
    if last and distance(last[:2], place) > MARGIN + FASTEST * max(0.0, now - last[2]) / 3600:
        return "salto impossibile"
    if len(others) >= 3 and not (last and distance(last[:2], place) <= FAR):
        if distance((median(o[0] for o in others), median(o[1] for o in others)), place) > FAR:
            return "lontana dal gruppo"
    return "" if last or known else "radio nuova"


class Held:
    """Le posizioni dubbie, in sospeso finché una seconda trasmissione della stessa radio non le conferma."""

    def __init__(self) -> None:
        self._places = {}

    def accept(self, radio: str, place: tuple, now: float, reason: str) -> bool:
        first = self._places.pop(radio, None)
        if not reason:
            return True
        if first and now - first[2] < HOLD:
            if now - first[2] < APART:  # lo stesso pacchetto letto due volte non è una conferma
                self._places[radio] = first
                return False
            if distance(first[:2], place) <= min(NEAR, MARGIN + FASTEST * (now - first[2]) / 3600):
                return True
        self._places[radio] = (*place, now)
        return False

    def radios(self, now: float) -> List[str]:
        return sorted((r for r, p in list(self._places.items()) if now - p[2] < HOLD), key=int)


class Rounds:
    """Conta i giri di interrogazione. La centrale chiede la posizione a una radio dopo l'altra: quando ne torna una già sentita
    il giro è finito. Una ripetizione ravvicinata è solo un secondo tentativo."""

    def __init__(self) -> None:
        self.count, self.any, self._seen = 0, False, {}

    def heard(self, radio: str, now: float) -> None:
        self.any = True
        if radio not in self._seen:
            self._seen[radio] = now
        elif now - self._seen[radio] >= AGAIN:
            self.count, self._seen = self.count + 1, {radio: now}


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
