"""Controllo dell'orologio: il Raspberry non ha una pila e senza Internet, dopo uno spegnimento, riparte con l'ora sbagliata."""
from __future__ import annotations

import ctypes
import os
import statistics
import threading
import time
from collections import deque
from typing import Optional

SYNC_FILE = "/run/systemd/timesync/synchronized"  # systemd la aggiorna a ogni sincronizzazione; sparisce al riavvio
SYNC_AGE = 7 * 86400  # senza Internet l'orologio scarta di pochi secondi al giorno
TOLERANCE = 180  # l'ora di MeshCom può arrivare con quasi due minuti di ritardo
SAMPLE_AGE = 7200


def synchronized() -> Optional[bool]:
    """L'ora viene da Internet (o da un altro riferimento)? None se non si può sapere."""
    try:
        if 0 <= time.time() - os.stat(SYNC_FILE).st_mtime < SYNC_AGE:
            return True
    except OSError:
        pass
    try:
        result = ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512))  # sola lettura
    except (AttributeError, OSError):
        return None
    return None if result < 0 else result != 5  # 5 = TIME_ERROR, non sincronizzato


class Clock:
    def __init__(self):
        self._samples = deque(maxlen=9)  # (orologio che non salta mai, differenza fra ora della rete e quello)
        self._lock = threading.Lock()

    def network_time(self, ts: float) -> None:
        """Ora trasmessa via radio, appena ricevuta."""
        steady = time.monotonic()
        with self._lock:
            self._samples.append((steady, ts - steady))

    def difference(self) -> Optional[float]:
        """Secondi di cui la rete radio è avanti rispetto a noi; None senza almeno due orari concordi."""
        steady = time.monotonic()
        with self._lock:
            values = [steady + d - time.time() for t, d in self._samples if steady - t < SAMPLE_AGE]
        if len(values) < 2:
            return None
        middle = statistics.median_low(values)
        agree = [v for v in values if abs(v - middle) <= TOLERANCE]  # uno solo sbagliato, o falso, non basta
        return middle if len(agree) >= 2 and len(agree) * 2 > len(values) else None

    def state(self) -> dict:
        """ok = ci si può fidare; difference = quanto dista l'ora della rete radio, se si conosce."""
        synced, difference = synchronized(), self.difference()
        ok = synced if synced is not None else difference is None or abs(difference) <= TOLERANCE
        return {"ok": ok, "difference": difference, "tolerance": TOLERANCE}
