"""Comando della radio tramite rigctld (Hamlib), col suo protocollo di testo su TCP."""
from __future__ import annotations

import socket


class Rig:
    def __init__(self, host: str = "127.0.0.1", port: int = 4532, timeout: float = 3.0):
        self.address, self.timeout = (host, port), timeout

    def _ask(self, command: str) -> str:
        with socket.create_connection(self.address, self.timeout) as sock:
            sock.sendall(command.encode("ascii") + b"\n")
            reply = b""
            while not reply.endswith(b"\n"):
                chunk = sock.recv(256)
                if not chunk:
                    break
                reply += chunk
        text = reply.decode("ascii", errors="replace").strip()
        if not text or (text.startswith("RPRT") and text != "RPRT 0"):
            raise OSError(f"rigctld: comando «{command}» rifiutato ({text or 'nessuna risposta'})")
        return text

    def tune(self, frequency: int, mode: str) -> None:
        self._ask(f"F {int(frequency)}")
        self._ask(f"M {mode} 0")

    def frequency(self) -> int:
        return int(float(self._ask("f").splitlines()[0]))
