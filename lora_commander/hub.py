"""Nucleo: tiene le schede, le riconnette se cadono, raccoglie nodi e messaggi."""
from __future__ import annotations

import logging
import secrets
import threading
import time
from dataclasses import asdict, fields
from typing import Dict, Iterable, Optional, Tuple

from .drivers import DRIVERS, Driver
from .model import Message, Node
from .storage import Store

log = logging.getLogger("lora_commander")


class Board:
    def __init__(self, hub: "Hub", board_id: str, name: str, driver: Driver):
        self.hub, self.id, self.name, self.driver = hub, board_id, name, driver
        self.status, self.error = "connecting", ""
        self.last_contact: Optional[float] = None
        self.sending = threading.Lock()  # la conferma può arrivare prima che il messaggio sia nell'archivio

    # Sink usato dal driver
    def online(self) -> None:
        self.status, self.error = "online", ""
        self.last_contact = time.time()

    def node(self, node: Node) -> None:
        with self.hub.lock:
            key = (node.board_id, node.node_id)
            previous = self.hub.nodes.get(key)
            if previous:  # un messaggio non porta la posizione: si tiene quella già nota
                for f in fields(Node):
                    if getattr(node, f.name) is None:
                        setattr(node, f.name, getattr(previous, f.name))
            self.hub.nodes[key] = node

    def message(self, message: Message) -> None:
        message.ts = message.ts or time.time()
        self.hub.store.add(message)

    def delivery(self, radio_id: str, status: str, by: Optional[str] = None, new_id: Optional[str] = None) -> None:
        with self.sending:
            self.hub.store.delivery(self.id, radio_id, status, by, new_id)

    def supervise(self, stop: threading.Event, first_delay: float, max_delay: float) -> None:
        delay = first_delay
        while not stop.is_set():
            self.status = "connecting"
            started = time.monotonic()
            try:
                self.driver.run(self, stop)
                reason = "collegamento chiuso"
            except Exception as exc:  # un driver guasto non deve fermare le altre schede
                reason = str(exc) or type(exc).__name__
                log.warning("scheda %s: %s", self.id, reason)
            if stop.is_set():
                break
            self.status, self.error = "offline", reason
            if time.monotonic() - started > max_delay:
                delay = first_delay
            stop.wait(delay)
            delay = min(delay * 2, max_delay)
        self.status = "offline"


class Hub:
    def __init__(self, boards: Iterable[dict], store: Store, first_delay: float = 1.0, max_delay: float = 60.0):
        self.store = store
        self.lock = threading.Lock()
        self.nodes: Dict[Tuple[str, str], Node] = {}
        self.boards: Dict[str, Board] = {}
        self._delays = (first_delay, max_delay)
        self._stop = threading.Event()
        self._threads = []
        for cfg in boards:
            board_id = str(cfg.get("id", ""))
            if not board_id or board_id in self.boards:
                raise ValueError(f"id di scheda mancante o ripetuto: {board_id!r}")
            if cfg.get("driver") not in DRIVERS:
                raise ValueError(f"scheda {board_id}: driver sconosciuto {cfg.get('driver')!r}")
            driver = DRIVERS[cfg["driver"]](board_id, cfg.get("options", {}))
            self.boards[board_id] = Board(self, board_id, str(cfg.get("name", board_id)), driver)

    def start(self) -> None:
        for board in self.boards.values():
            thread = threading.Thread(target=board.supervise, args=(self._stop, *self._delays),
                                      name=f"board-{board.id}", daemon=True)
            self._threads.append(thread)
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=5)

    def send(self, board_id: str, text: str, to: Optional[str] = None) -> Message:
        board = self.boards.get(board_id)
        if board is None:
            raise ValueError("scheda sconosciuta")
        limit = board.driver.max_text_bytes
        text = text.strip()
        if not text:
            raise ValueError("testo vuoto")
        if not limit:
            raise ValueError("questa scheda non invia testo")
        if len(text.encode("utf-8")) > limit:
            raise ValueError(f"testo troppo lungo (massimo {limit} byte)")
        ref = secrets.token_hex(4)
        with board.sending:
            sender = board.driver.send_text(text, to, ref)
            message = Message(board_id, "tx", sender, text, recipient=to, ts=time.time(), radio_id=ref)
            self.store.add(message)
        return message

    def snapshot(self) -> dict:
        with self.lock:
            nodes = sorted((asdict(n) for n in self.nodes.values()), key=lambda n: -n["last_seen"])
        boards = [{"id": b.id, "name": b.name, "firmware": b.driver.firmware, "status": b.status,
                   "error": b.error, "last_contact": b.last_contact, "info": b.driver.info, "max_text_bytes": b.driver.max_text_bytes} for b in self.boards.values()]
        return {"now": time.time(), "boards": boards, "nodes": nodes,
                "messages": [asdict(m) for m in self.store.last()]}
