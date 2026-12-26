"""Interfaccia che ogni driver di firmware deve rispettare."""
from __future__ import annotations

import threading
from typing import Optional, Protocol

from ..model import Message, Node


class Sink(Protocol):
    """Dove il driver consegna quello che riceve dalla scheda."""

    def online(self) -> None:
        """La scheda si è fatta sentire: si può richiamare a ogni dato ricevuto."""

    def node(self, node: Node) -> None: ...

    def message(self, message: Message) -> None: ...


class NotConnected(Exception):
    """La scheda non è collegata: il messaggio non è partito."""


class Driver:
    firmware = "?"
    max_text_bytes = 0  # 0 = la scheda non può inviare testo
    info = ""  # stato in più mostrato nella scheda, per esempio la frequenza

    def __init__(self, board_id: str, options: dict):
        self.board_id = board_id
        self.options = options

    def run(self, sink: Sink, stop: threading.Event) -> None:
        """Si collega, chiama sink.online() e resta in ascolto finché stop non è attivo.

        Se il collegamento cade solleva un'eccezione: ci pensa il nucleo a riprovare.
        """
        raise NotImplementedError

    def send_text(self, text: str, to: Optional[str] = None) -> str:
        """Invia un testo (chiamata da un altro thread) e ritorna il nominativo mittente.

        Solleva NotConnected se la scheda non è collegata.
        """
        raise NotImplementedError
