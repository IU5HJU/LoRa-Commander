"""Scheda finta: serve a sviluppare e provare senza hardware. Non trasmette niente."""
from __future__ import annotations

import random
import threading
import time
from typing import Optional

from ..model import Message, Node
from .base import Driver, NotConnected, Sink

TEXTS = ("Buongiorno a tutti", "Prova di collegamento", "Qui si riceve bene", "73 a tutti")


class SimulatorDriver(Driver):
    max_text_bytes = 200

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.network = "Simulatore"
        self.firmware = "simulatore " + str(options.get("imitates", "generico"))
        self.callsign = str(options.get("callsign", "SIM-" + board_id.upper()))
        self.interval = float(options.get("interval", 5.0))
        self._connected = threading.Event()

    def run(self, sink: Sink, stop: threading.Event) -> None:
        rnd = random.Random(self.board_id)
        stations = [f"SIM{n}-{self.board_id.upper()}" for n in range(1, 4)]
        self._connected.set()
        try:
            sink.online()
            while not stop.wait(self.interval):
                who = rnd.choice(stations)
                rssi, snr = rnd.randint(-120, -60), round(rnd.uniform(-10, 10), 1)
                sink.node(Node(self.board_id, who, name=who, last_seen=time.time(), rssi=rssi, snr=snr,
                               lat=43.7 + rnd.uniform(-0.1, 0.1), lon=10.9 + rnd.uniform(-0.1, 0.1),
                               battery=rnd.randint(20, 100)))
                if rnd.random() < 0.6:
                    sink.message(Message(self.board_id, "rx", who, rnd.choice(TEXTS), ts=time.time(), rssi=rssi, snr=snr))
        finally:
            self._connected.clear()

    def send_text(self, text: str, to: Optional[str] = None, ref: str = "") -> str:
        if not self._connected.is_set():
            raise NotConnected("scheda non collegata")
        return self.callsign
