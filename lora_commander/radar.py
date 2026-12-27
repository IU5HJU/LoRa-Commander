"""Orario degli strati meteo Radar-DPC (Protezione Civile) mostrati sulla mappa Internet.

Le immagini le prende il browser; qui si legge solo a che ora si riferiscono. Attenzione: se si chiede un orario non
ancora pubblicato il servizio risponde con un'immagine vuota, che sembrerebbe "non piove", e la conserva per tutti.
Perciò l'orario non si indica mai: vale l'ultimo pubblicato, che il servizio scrive nell'intestazione "warning" quando
l'immagine non è già nella sua memoria. Si chiede quindi un riquadro minuscolo a caso.
Documentazione: https://dpc-radar.readthedocs.io (licenza CC BY-SA, citare Radar-DPC).
"""
from __future__ import annotations

import random
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone

LAYERS = ("sri", "srt1", "srt24", "temperature")
URL = ("https://radar-geowebcache.protezionecivile.it/service/wms?service=WMS&version=1.1.1&request=GetMap&styles="
       "&format=image/png&transparent=true&tiled=true&srs=EPSG:900913&width=256&height=256&layers=radar:{}&bbox={}")
TIME = re.compile(r"time=(\d{4}-\d\d-\d\dT\d\d:\d\d):\d\d")
HALF, ZOOM = 20037508.342789244, 17
AREA = (1.12e6, 5.35e6, 1.30e6, 5.50e6)  # una zona d'Italia qualsiasi, coperta da tutti gli strati
KEEP, RETRY = 120.0, 30.0


def random_tile() -> str:
    size = 2 * HALF / 2 ** ZOOM
    west = random.randrange(int((AREA[0] + HALF) / size), int((AREA[2] + HALF) / size)) * size - HALF
    north = HALF - random.randrange(int((HALF - AREA[3]) / size), int((HALF - AREA[1]) / size)) * size
    return f"{west:.6f},{north - size:.6f},{west + size:.6f},{north:.6f}"


def published(layer: str) -> float:
    """Ora (Unix) dell'ultima immagine pubblicata. Solleva OSError o ValueError se non si riesce a sapere."""
    request = urllib.request.Request(URL.format(layer, random_tile()), headers={"User-Agent": "LoRa-Commander"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        found = TIME.search(" ".join(reply.headers.get_all("warning") or []))
    if not found:
        raise ValueError("orario non indicato dal servizio")
    return datetime.strptime(found[1], "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc).timestamp()


class LayerTimes:
    def __init__(self, read=published):
        self._read, self._lock, self._known = read, threading.Lock(), {}

    def get(self, layer: str):
        """Orario dello strato, oppure None se il servizio non risponde."""
        with self._lock:  # una richiesta per volta, qualunque sia il numero di pagine aperte
            until, value = self._known.get(layer, (0.0, None))
            if time.monotonic() >= until:
                try:
                    value = self._read(layer)
                except (OSError, ValueError):
                    value = None
                self._known[layer] = (time.monotonic() + (KEEP if value else RETRY), value)
            return value
