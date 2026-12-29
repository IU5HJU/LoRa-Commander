"""Elenco pubblico degli ID DMR dei radioamatori (RadioID.net), scaricato una volta alla settimana.

Resta su questo computer, così funziona anche senza Internet. Si tengono solo ID e nominativo.
"""
from __future__ import annotations

import http.client
import logging
import re
import sqlite3
import threading
import time
import urllib.request
from pathlib import Path
from typing import Optional

URL = "https://radioid.net/static/dmrid.dat"  # righe "ID;nominativo;nome"
EVERY = 7 * 86400
RETRY = 1800
LARGEST = 40_000_000
FEWEST = 100_000  # con meno righe il file è rovinato o è cambiato: si tiene quello vecchio
LINE = re.compile(r"(\d{7});([A-Z0-9]{3,8});")  # sette cifre: persone; i ripetitori ne hanno sei

log = logging.getLogger("lora_commander")


def download() -> str:
    request = urllib.request.Request(URL, headers={"User-Agent": "LoRa-Commander"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        data = reply.read(LARGEST + 1)
    if len(data) > LARGEST:
        raise ValueError("elenco troppo grande")
    return data.decode("utf-8", errors="replace")


class RadioId:
    def __init__(self, path: Optional[Path], read=download, fewest: int = FEWEST):
        self.path, self._read, self._fewest = path, read, fewest
        self._lock, self._db = threading.Lock(), None
        self.time: Optional[float] = None
        self.count, self.failed = 0, False
        self.thread: Optional[threading.Thread] = None
        self._open()

    def _open(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            db = sqlite3.connect(self.path, check_same_thread=False)
            self.time, self.count = db.execute("SELECT time, count FROM about").fetchone()
        except (sqlite3.Error, TypeError) as exc:
            log.warning("elenco RadioID illeggibile, si riscarica: %s", exc)
            return
        self._db = db

    def call(self, radio: str) -> str:
        """Il nominativo di quell'ID, o niente."""
        with self._lock:
            row = self._db.execute("SELECT call FROM ids WHERE id = ?", (int(radio),)).fetchone() if self._db and radio.isdigit() else None
        return row[0] if row else ""

    def state(self) -> dict:
        return {"time": self.time, "count": self.count, "failed": self.failed}

    def update(self) -> None:
        found = {int(m[1]): m[2] for m in map(LINE.match, self._read().splitlines()) if m}
        if len(found) < self._fewest:
            raise ValueError(f"solo {len(found)} ID nell'elenco")
        new = self.path.with_suffix(".new")
        new.unlink(missing_ok=True)
        db = sqlite3.connect(new)
        with db:
            db.execute("CREATE TABLE ids (id INTEGER PRIMARY KEY, call TEXT)")
            db.execute("CREATE TABLE about (time REAL, count INTEGER)")
            db.executemany("INSERT INTO ids VALUES (?, ?)", found.items())
            db.execute("INSERT INTO about VALUES (?, ?)", (time.time(), len(found)))
        db.close()
        with self._lock:
            if self._db:
                self._db.close()
                self._db = None
            new.replace(self.path)
            self._open()

    def start(self, stop: threading.Event, changed=lambda: None) -> None:
        if self.path:
            self.thread = threading.Thread(target=self._run, args=(stop, changed), name="radioid", daemon=True)
            self.thread.start()

    def _run(self, stop: threading.Event, changed) -> None:
        while not stop.is_set():
            left = (self.time or 0) + EVERY - time.time()
            if left <= 0:
                try:
                    self.update()
                    self.failed, left = False, EVERY
                    changed()
                except (OSError, ValueError, sqlite3.Error, http.client.HTTPException) as exc:
                    log.warning("elenco RadioID non scaricato: %s", exc)
                    self.failed, left = True, RETRY
            stop.wait(min(left, 86400))
