"""Interfaccia che ogni driver di firmware deve rispettare."""
from __future__ import annotations

import threading
from typing import Optional, Protocol

from ..model import Message, Node, Weather


class Sink(Protocol):
    """Dove il driver consegna quello che riceve dalla scheda."""

    def online(self) -> None:
        """La scheda si è fatta sentire: si può richiamare a ogni dato ricevuto."""

    def node(self, node: Node) -> None: ...

    def message(self, message: Message) -> None: ...

    def weather(self, reading: Weather) -> None:
        """Misura di un sensore. I testi METEO li riconosce già il nucleo, da message()."""

    def network_time(self, ts: float) -> None:
        """Ora trasmessa dalla rete radio (secondi Unix), da consegnare appena arriva: serve a controllare l'orologio."""

    def delivery(self, radio_id: str, status: str, by: Optional[str] = None, new_id: Optional[str] = None,
                 internet: bool = False) -> None:
        """Stato (model.DELIVERY) del messaggio inviato con quel codice; new_id è il codice dato dalla scheda.

        Aspetta la fine di un invio in corso: non va chiamata dal thread di cui send_text attende la risposta.
        """

    def bulletin(self, central) -> None:
        """È arrivato un pezzo di bollettino dal ponte (bulletin.Central)."""

    def transmitted(self, radio_id: str, times: int) -> None:
        """Quante volte è stato trasmesso finora il messaggio con quel codice, se lo ripete il driver."""


class NotConnected(Exception):
    """La scheda non è collegata: il messaggio non è partito."""


class Driver:
    firmware = "?"
    network = "?"  # rete radio da cui arrivano i dati: si mostra accanto a meteo e terremoti
    internet = False  # True: i dati non arrivano via radio, quindi si vedono solo con la mappa Internet
    max_text_bytes = 0  # 0 = la scheda non può inviare testo
    settled = 180.0  # secondi: la scheda ripete un messaggio non confermato per circa 160, poi si arrende
    in_flight = 3  # messaggi in attesa di esito in un invio agli operatori: una scheda MeshCom con 5 in coda chiede di rallentare
    info = ""  # stato in più mostrato nella scheda, per esempio la frequenza

    def __init__(self, board_id: str, options: dict):
        self.board_id = board_id
        self.options = options

    def check_text(self, text: str) -> None:
        """Solleva ValueError se questa rete non può portare il testo."""

    def run(self, sink: Sink, stop: threading.Event) -> None:
        """Si collega, chiama sink.online() e resta in ascolto finché stop non è attivo.

        Se il collegamento cade solleva un'eccezione: ci pensa il nucleo a riprovare.
        """
        raise NotImplementedError

    def send_text(self, text: str, to: Optional[str] = None, ref: str = "") -> str:
        """Invia un testo (chiamata da un altro thread) e ritorna il nominativo mittente.

        ref identifica il messaggio: chi riceve conferme dalla scheda lo ripassa a sink.delivery().
        Solleva NotConnected se la scheda non è collegata.
        """
        raise NotImplementedError
