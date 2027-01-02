"""Navi sentite via radio con l'AIS (161.975 e 162.025 MHz): una riga JSON di AIS-catcher per messaggio.

Nome, tipo e destinazione arrivano ogni 6 minuti, la posizione più spesso: qui si mettono insieme. Nome e destinazione li scrive
l'equipaggio, e possono mancare o essere vecchi. Fari, boe e stazioni costiere non sono navi.
"""
from __future__ import annotations

import json
import math
import threading
from typing import List, Optional

BOARD, NETWORK = "ais", "Navi via radio (AIS)"  # come fonte dei dati

KNOT = 1.852
SHOWN = 24 * 3600  # una nave non più sentita resta sulla mappa per un giorno, grigia e con l'età
POSITIONS = {1, 2, 3, 18, 19, 27}
DISTRESS = {"970": "segnalatore di soccorso (SART)", "972": "uomo in mare", "974": "boa di emergenza (EPIRB)"}
ACTIVE = 14  # stato di navigazione di un segnalatore acceso davvero; durante le prove è 15
STATUS = {1: "all'ancora", 2: "senza governo", 3: "manovra limitata", 4: "limitata dal pescaggio", 5: "ormeggiata", 6: "incagliata", 7: "in pesca", 8: "in navigazione a vela"}


def kind(code: Optional[int]) -> tuple:
    """Il tipo di nave: gruppo, per il colore, e nome."""
    special = {30: ("fishing", "peschereccio"), 31: ("service", "rimorchiatore"), 32: ("service", "rimorchiatore"), 33: ("service", "draga"), 34: ("service", "appoggio subacquei"),
               35: ("service", "nave militare"), 36: ("leisure", "barca a vela"), 37: ("leisure", "imbarcazione da diporto"), 50: ("service", "pilota"),
               51: ("rescue", "ricerca e soccorso"), 52: ("service", "rimorchiatore"), 55: ("rescue", "forze dell'ordine"), 58: ("rescue", "trasporto sanitario")}
    if code in special:
        return special[code]
    return {4: ("passenger", "nave veloce"), 6: ("passenger", "nave passeggeri"), 7: ("cargo", "nave mercantile"), 8: ("tanker", "nave cisterna")}.get((code or 0) // 10, ("other", ""))


def _text(value) -> str:
    return " ".join(str(value or "").replace("@", " ").split())[:40]


class Fleet:
    def __init__(self, known: Optional[dict] = None):
        self._lock, self._ships = threading.Lock(), {}
        for ship in (known or {}).get("items", []):
            self._ships[ship["mmsi"]] = ship

    def saved(self, now: float) -> dict:
        """Da scrivere a fine ascolto: dopo un riavvio le navi restano, con la loro età."""
        with self._lock:
            return {"time": now, "items": [dict(s) for s in self._ships.values() if now - s["heard"] <= SHOWN]}

    @property
    def last(self) -> Optional[float]:
        with self._lock:
            return max((s["heard"] for s in self._ships.values()), default=None)

    def take(self, message: dict) -> None:
        mmsi, what, ts = message.get("mmsi"), message.get("type"), message.get("rxuxtime")
        if type(mmsi) is not int or type(what) is not int or not isinstance(ts, (int, float)):
            return
        code = f"{mmsi:09d}"
        with self._lock:
            if code.startswith(("00", "99")) or what in (4, 21):  # stazioni costiere, fari e boe
                return
            if what not in POSITIONS | {5, 24}:
                return
            ship = self._ships.setdefault(code, {"mmsi": code, "name": "", "call": "", "type": None, "destination": "", "lat": None, "lon": None, "speed": None,
                                                 "course": None, "heading": None, "status": None, "ts": None, "heard": ts})
            ship["heard"] = max(ship["heard"], ts)
            for key, field in (("name", "shipname"), ("call", "callsign"), ("destination", "destination")):
                ship[key] = _text(message.get(field)) or ship[key]
            if message.get("shiptype"):
                ship["type"] = message["shiptype"]
            lat, lon = message.get("lat"), message.get("lon")
            if what in POSITIONS and lat is not None and lon is not None and abs(lat) <= 90 and abs(lon) <= 180 and ts >= (ship["ts"] or 0):  # 91 e 181: posizione sconosciuta
                speed, course, heading = message.get("speed"), message.get("course"), message.get("heading")
                ship.update(lat=lat, lon=lon, ts=ts, status=message.get("status"), speed=round(speed * KNOT, 1) if speed is not None and speed < 102.3 else None,
                            course=course if course is not None and course < 360 else None, heading=heading if heading is not None and heading < 360 else None)

    def read(self, line: str) -> None:
        try:
            message = json.loads(line)
        except ValueError:
            return
        if isinstance(message, dict):
            self.take(message)

    def state(self, now: float, own: Optional[tuple] = None) -> List[dict]:
        out = []
        with self._lock:
            ships = [dict(s) for s in self._ships.values() if s["lat"] is not None and now - s["ts"] <= SHOWN]
        for s in ships:
            group, name = kind(s.pop("type"))
            distress = DISTRESS.get(s["mmsi"][:3])
            status = s.pop("status")
            s.update(group=group, kind=distress or name, status=STATUS.get(status, ""), sos=bool(distress) and status == ACTIVE, drill=bool(distress) and status != ACTIVE,
                     km=round(_km(own, (s["lat"], s["lon"]))) if own else None)
            out.append(s)
        return sorted(out, key=lambda s: s["mmsi"])


def _km(a: tuple, b: tuple) -> float:
    la, lo, lb, lp = map(math.radians, (*a, *b))
    return 12742 * math.asin(math.sqrt(math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin((lp - lo) / 2) ** 2))
