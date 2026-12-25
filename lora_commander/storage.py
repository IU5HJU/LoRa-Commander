"""Storico dei messaggi su SQLite."""
from __future__ import annotations

import sqlite3
import threading
from dataclasses import asdict
from typing import List

from .model import Message

FIELDS = ("board_id", "direction", "sender", "recipient", "text", "ts", "rssi", "snr")


class Store:
    def __init__(self, path: str = ":memory:"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, board_id TEXT, direction TEXT,"
                " sender TEXT, recipient TEXT, text TEXT, ts REAL, rssi REAL, snr REAL)")

    def add(self, message: Message) -> None:
        data = asdict(message)
        with self._lock, self._db:
            cur = self._db.execute(
                f"INSERT INTO messages ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
                [data[f] for f in FIELDS])
            message.id = cur.lastrowid

    def last(self, limit: int = 100) -> List[Message]:
        """Gli ultimi messaggi, dal più vecchio al più recente."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [Message(**dict(r)) for r in reversed(rows)]

    def close(self) -> None:
        with self._lock:
            self._db.close()
