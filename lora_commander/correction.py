"""Errore di pressione di ogni stazione, misurato con i METAR ufficiali finché Internet c'è e tolto anche quando manca.

Si corregge solo la pressione: l'errore di un barometro non tarato, o la quota non calcolata, è quasi sempre lo stesso.
La differenza di temperatura e umidità invece cambia con l'ora, il sole e la quota: correggerla peggiorerebbe la mappa.
"""
from __future__ import annotations

import time
import urllib.request
from statistics import median
from typing import Dict, List, Optional

from .metar import REPORTS, airports, read
from .model import Weather
from .weathermap import HIGH, QNH_CUT, km

BOARD, NETWORK = "net:metar", "METAR (Internet)"
# NOAA, Aviation Weather Center: dati di pubblico dominio. Gli aeroporti si chiedono per nome: di una zona grande il servizio ne manda solo una parte.
URL = "https://aviationweather.gov/api/data/metar?format=raw&ids="
SOUTH, NORTH, WEST, EAST = 35, 48, 6, 19  # l'Italia e i dintorni, senza dire dove siamo
EVERY = 1800.0
FAR, CLOSE = 120.0, 40.0  # km: due aeroporti entro il primo, oppure uno entro il secondo
SAME_TIME = 2700.0  # secondi fra la misura e il METAR
APART, KEPT = 1500.0, 48  # una misura ogni mezz'ora: le ultime 48 sono un giorno intero
NEEDED, STEADY = 6, 1.0  # misure che servono, e quanto possono cambiare (hPa) perché sia davvero un errore fisso
MOVED = 2.0  # km: in un altro posto, e a un'altra quota, l'errore non è più quello


def download() -> List[Weather]:
    codes = ",".join(code for code, a in airports().items() if SOUTH <= a.lat <= NORTH and WEST <= a.lon <= EAST)
    request = urllib.request.Request(URL + codes, headers={"User-Agent": "weather-client/1.0"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        found = read(BOARD, "=".join(reply.read(1_000_000).decode("utf-8", "replace").splitlines()), time.time())
    if not found:
        raise ValueError("nessun METAR nella risposta")
    return found


def expected(metars: List[Weather], lat: float, lon: float, ts: float) -> Optional[float]:
    """La pressione al livello del mare in quel punto, secondo gli aeroporti attorno. None se sono troppo lontani."""
    near = []
    for m in metars:
        a = airports().get(m.station)
        if not a:
            continue
        away = km({"lat": a.lat, "lon": a.lon}, lat, lon)
        if m.pressure is not None and a.alt <= HIGH and away <= FAR and abs(m.ts - ts) <= SAME_TIME:
            near.append((away, m.pressure + QNH_CUT))
    if not near or len(near) < 2 and near[0][0] > CLOSE:
        return None
    weights = [1 / (away * away + 25) for away, _ in near]
    return sum(w * p for w, (_, p) in zip(weights, near)) / sum(weights)


class Errors:
    def __init__(self, saved: Optional[dict] = None):
        self.stations: Dict[str, dict] = {}
        for call, s in (saved or {}).items():
            self.stations[str(call)] = {"lat": float(s["lat"]), "lon": float(s["lon"]), "seen": [(float(ts), float(e)) for ts, e in s["seen"]]}

    def learn(self, rows: List[dict], metars: List[Weather]) -> int:
        """Confronta le misure con i METAR della stessa ora. Dice quante ne ha aggiunte."""
        added = 0
        for w in rows:
            call = w["station"]
            if w.get("pressure") is None or w.get("lat") is None or w.get("bridge") or w["source"] in REPORTS or call in airports():
                continue
            known = self.stations.get(call)
            if known and km(known, w["lat"], w["lon"]) > MOVED:
                known = None
            if known and abs(w["ts"] - known["seen"][-1][0]) < APART:
                continue
            right = expected(metars, w["lat"], w["lon"], w["ts"])
            if right is not None:
                seen = [*(known["seen"] if known else []), (w["ts"], round(w["pressure"] - right, 2))][-KEPT:]
                self.stations = {**self.stations, call: {"lat": w["lat"], "lon": w["lon"], "seen": seen}}
                added += 1
        return added

    def of(self, call: str, lat: float, lon: float) -> Optional[float]:
        """Di quanto sbaglia. None se non si sa, se cambia troppo o se la stazione si è spostata."""
        s = self.stations.get(call)
        return self._fixed(s["seen"]) if s and km(s, lat, lon) <= MOVED else None

    @staticmethod
    def _fixed(seen: list) -> Optional[float]:
        middle = median(e for _, e in seen)
        return round(middle, 1) if len(seen) >= NEEDED and median(abs(e - middle) for _, e in seen) <= STEADY else None

    def state(self) -> List[dict]:
        return [{"station": call, "error": self._fixed(s["seen"]), "count": len(s["seen"]), "ts": s["seen"][-1][0]} for call, s in sorted(self.stations.items())]
