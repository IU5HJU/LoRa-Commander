"""Da dove viene ogni strato della mappa, e quali fonti sono spente con la spunta (finestra «Fonti dei dati»).

Le spunte cambiano solo ciò che si VEDE. Contatti, silenzi e avvisi guardano sempre tutte le fonti: una spunta tolta per sbaglio non deve
spegnere un allarme. Per questo le fonti nuove sono accese e in archivio stanno solo quelle spente."""
from __future__ import annotations

from dataclasses import replace
from typing import Iterable, List, Optional

from . import airband, correction, dmr, ships
from .drivers.bulletin import BulletinDriver
from .quakes import INTERNET

LAYERS = {"stations": "Stazioni e operatori", "weather": "Meteo", "field": "Mappa meteo", "rivers": "Fiumi", "quakes": "Terremoti", "volcanoes": "Vulcani", "roads": "Strade",
          "points": "Punti dell'evento", "ships": "Navi"}
CFR, INGV = "net:cfr", "net:ingv"
BRIDGE = "ponte"  # rete di tutto ciò che arriva con i bollettini
MAX = 500


def checked(off) -> List[str]:
    """Le spunte tolte, come "strato fonte"."""
    if not isinstance(off, list) or len(off) > MAX or not all(isinstance(x, str) and len(x) <= 100 and x.partition(" ")[0] in LAYERS and x.partition(" ")[2] for x in off):
        raise ValueError("elenco delle fonti non valido")
    return sorted(set(off))


def available(boards: Iterable) -> List[dict]:
    """Le fonti che ci sono adesso e gli strati che possono riempire."""
    out = []
    for b in boards:
        if isinstance(b.driver, BulletinDriver):
            if b.driver.role == "central" or b.driver.central.heard:  # alla centrale operativa solo se il comando avanzato si è sentito
                out.append({"id": b.id, "name": "Bollettini via radio", "layers": [x for x in LAYERS if x != "ships"], "status": b.status, "last": b.driver.central.heard})
        else:
            layers = ["stations"] if dmr.is_board(b.id) else ["stations", "weather", "field", "quakes", "volcanoes", "roads"]
            out.append({"id": b.id, "name": b.name, "layers": layers, "status": b.status, "last": b.last_contact})
    return out


def air(state: dict, last: Optional[float]) -> List[dict]:
    """I METAR si ricevono solo a richiesta: la fonte c'è se i programmi sono installati o se ne è già arrivato uno."""
    if not any(state["installed"].values()) and not last:
        return []
    return [{"id": airband.BOARD, "name": airband.NETWORK, "layers": ["weather", "field"], "status": "online" if state["running"] else "idle", "last": last}]


def sea(state: dict, last: Optional[float]) -> List[dict]:
    """Anche le navi si ascoltano a richiesta."""
    return [{"id": ships.BOARD, "name": ships.NETWORK, "layers": ["ships"], "status": "online" if state["running"] else "idle", "last": last}] if state["installed"] or last else []


def web(link: dict, feeds: dict) -> List[dict]:
    status = "offline" if link["kind"] == "internet" else "online"
    return [{"id": CFR, "name": "Centro Funzionale (Internet)", "layers": ["rivers"], "status": status, "last": feeds["rivers"]},
            {"id": INGV, "name": "INGV (Internet)", "layers": ["quakes", "volcanoes"], "status": status, "last": feeds["quakes"]},
            {"id": correction.BOARD, "name": correction.NETWORK, "layers": ["weather", "field"], "status": status, "last": feeds["metars"]}]


def source(origin: dict, boards: Iterable) -> Optional[str]:
    """La fonte di una provenienza. Negli archivi più vecchi la scheda non è scritta: si riconosce dalla rete; None se non si può."""
    if origin.get("board"):
        return origin["board"]
    if origin["network"] == INTERNET:
        return INGV
    return next((b.id for b in boards if origin["network"] == b.network(bool(origin.get("internet")))), None)


def kept(layer: str, items: Iterable, off: set, boards: list) -> list:
    """Terremoti, vulcani e strade con le sole provenienze accese; chi non ne ha più non si vede."""
    out = []
    for item in items:
        origins = [o for o in item.origins if f"{layer} {source(o, boards)}" not in off]
        if origins or not item.origins:
            out.append(item if len(origins) == len(item.origins) else replace(item, origins=origins))
    return out
