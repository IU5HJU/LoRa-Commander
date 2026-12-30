"""Punti dell'evento messi a mano sulla mappa: sala radio, strade chiuse, allagamenti. Stanno sul Raspberry e non servono né radio né Internet."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

KINDS = {"base": "Sala radio", "coc": "Centro operativo (COC)", "area": "Area di attesa", "closed": "Strada o ponte chiuso",
         "flood": "Allagamento", "bank": "Argine da sorvegliare", "danger": "Pericolo", "other": "Altro"}
MAX_POINTS = 200


@dataclass
class Point:
    event_id: int
    kind: str
    name: str
    lat: float
    lon: float
    note: str = ""
    created: float = 0.0
    changed: Optional[float] = None
    removed: Optional[float] = None  # tolto dalla mappa: nel registro resta
    id: Optional[int] = None


def checked(data: dict) -> dict:
    """I valori scritti nella pagina, controllati; ValueError dice che cosa non va."""
    name, note, kind = (" ".join(str(data.get(k) or "").split()) for k in ("name", "note", "kind"))
    if kind not in KINDS:
        raise ValueError("scegli il tipo di punto")
    if not 1 <= len(name) <= 60:
        raise ValueError("scrivi il nome del punto (massimo 60 caratteri)")
    if len(note) > 200:
        raise ValueError("nota troppo lunga (massimo 200 caratteri)")
    lat, lon = data.get("lat"), data.get("lon")
    if any(type(v) not in (int, float) for v in (lat, lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("posizione non valida")
    return {"kind": kind, "name": name, "note": note, "lat": round(float(lat), 6), "lon": round(float(lon), 6)}


def point_time(p) -> float:
    """L'ultima modifica: fra due postazioni vale la più recente."""
    return p.removed or p.changed or p.created


def describe(point: Point) -> str:
    """Per il registro delle operazioni: dice da solo che cosa c'era e dove."""
    return f"{KINDS[point.kind]}: {point.name} ({point.lat:.5f}, {point.lon:.5f})" + (f" - {point.note}" if point.note else "")
