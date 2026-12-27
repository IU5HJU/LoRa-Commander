"""Storico dei messaggi su SQLite."""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import asdict
from typing import List, Optional

from .model import DELIVERY, Message

FIELDS = ("board_id", "direction", "sender", "recipient", "text", "ts", "rssi", "snr", "radio_id", "status", "status_by")
STATUS_AGE = 2 * 86400  # i codici delle schede si ripetono: una conferma non riguarda messaggi più vecchi


class Store:
    def __init__(self, path: str = ":memory:"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, board_id TEXT, direction TEXT,"
                " sender TEXT, recipient TEXT, text TEXT, ts REAL, rssi REAL, snr REAL)")
            present = {row["name"] for row in self._db.execute("PRAGMA table_info(messages)")}
            for column in ("radio_id", "status", "status_by"):  # archivi creati prima delle conferme
                if column not in present:
                    self._db.execute(f"ALTER TABLE messages ADD COLUMN {column} TEXT")

    def add(self, message: Message) -> None:
        data = asdict(message)
        with self._lock, self._db:
            cur = self._db.execute(
                f"INSERT INTO messages ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
                [data[f] for f in FIELDS])
            message.id = cur.lastrowid

    def delivery(self, board_id: str, radio_id: str, status: str, by: Optional[str] = None,
                 new_id: Optional[str] = None) -> bool:
        """Aggiorna lo stato di un messaggio inviato; False se non lo conosce o se lo stato non avanza."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT id, ts, status FROM messages WHERE board_id = ? AND direction = 'tx' AND radio_id = ?"
                " ORDER BY id DESC LIMIT 1", (board_id, radio_id)).fetchone()
            if row is None or time.time() - row["ts"] > STATUS_AGE:
                return False
            if row["status"] and DELIVERY.index(status) <= DELIVERY.index(row["status"]):
                return False
            self._db.execute("UPDATE messages SET radio_id = ?, status = ?, status_by = ? WHERE id = ?",
                             (new_id or radio_id, status, by, row["id"]))
            return True

    def last(self, limit: int = 100) -> List[Message]:
        """Gli ultimi messaggi, dal più vecchio al più recente."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [Message(**dict(r)) for r in reversed(rows)]

    def close(self) -> None:
        with self._lock:
            self._db.close()
