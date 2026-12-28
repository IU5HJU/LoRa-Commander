"""Che radio è collegata: scheda audio, PTT e se può trasmettere. Si sceglie dalla pagina Motore e vale per qualsiasi radio.

La trasmissione è spenta finché non la si accende: senza, Dire Wolf non riceve né l'uscita audio né il PTT e nessuna porta si apre.
"""
from __future__ import annotations

import fcntl
import os
import re
import struct
import termios
import time
from pathlib import Path
from typing import List, Optional

SERIAL = {"RTS": termios.TIOCM_RTS, "DTR": termios.TIOCM_DTR, "RTS DTR": termios.TIOCM_RTS | termios.TIOCM_DTR}
METHODS = ("none", *SERIAL, "CAT", "CM108", "VOX")
DEFAULT = {"audio": None, "ptt": "none", "port": None, "tx": False}  # audio None: quella del config.json
DEVICE = re.compile(r"/dev/[A-Za-z0-9_./:+-]+")


def cards(proc: Path = Path("/proc/asound")) -> List[dict]:
    """Schede audio con un ingresso."""
    return [{"id": (c / "id").read_text().strip(), "output": any(c.glob("pcm*p"))}
            for c in sorted(proc.glob("card[0-9]*")) if any(c.glob("pcm*c")) and (c / "id").exists()]


def checked(data: dict, present: List[dict], ports: List[dict], cat: Optional[dict]) -> dict:
    new = {k: data.get(k, v) for k, v in DEFAULT.items()}
    card = next((c for c in present if c["id"] == new["audio"]), None)
    if new["audio"] is not None and card is None:
        raise ValueError("questa scheda audio non è collegata")
    if new["ptt"] not in METHODS or type(new["tx"]) is not bool:
        raise ValueError("tipo di PTT sconosciuto")
    if new["ptt"] in SERIAL:
        if new["port"] not in [p["path"] for p in ports] or not DEVICE.fullmatch(new["port"]):
            raise ValueError("scegli la porta seriale del PTT")
        if cat and cat["port"] == new["port"]:
            raise ValueError("questa porta è già usata dal CAT: scegline un'altra, oppure usa il PTT via CAT")
    else:
        new["port"] = None
    if new["ptt"] == "CAT" and not cat:
        raise ValueError("per il PTT via CAT prima collega il CAT, qui sotto")
    if new["tx"] and new["ptt"] == "none":
        raise ValueError("per trasmettere scegli come si comanda il PTT")
    if new["tx"] and card and not card["output"]:
        raise ValueError("questa scheda audio non ha un'uscita: può solo ricevere")
    return new


def ptt_line(chosen: dict) -> List[str]:
    """La riga PTT per Dire Wolf."""
    method, cat = chosen["ptt"], chosen.get("cat")
    if method in SERIAL and DEVICE.fullmatch(chosen["port"] or ""):
        return [f"PTT {chosen['port']} {method}"]
    if method == "CAT" and cat and DEVICE.fullmatch(cat["port"]):
        return [f"PTT RIG {int(cat['model'])} {cat['port']} {int(cat['speed'])}"]
    if method == "CM108":
        return ["PTT CM108"]
    if method == "VOX":
        return []
    raise ValueError("PTT non configurato")


def key(path: str, method: str, seconds: float = 1.0) -> None:
    """Prova del PTT: MANDA IN TRASMISSIONE la radio per il tempo indicato. Aprire la porta alza già per un attimo le due linee."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    both, chosen = struct.pack("I", SERIAL["RTS DTR"]), struct.pack("I", SERIAL[method])
    try:
        fcntl.ioctl(fd, termios.TIOCMBIC, both)
        time.sleep(0.5)
        fcntl.ioctl(fd, termios.TIOCMBIS, chosen)
        time.sleep(min(seconds, 2.0))
    finally:
        try:
            fcntl.ioctl(fd, termios.TIOCMBIC, both)
        finally:
            os.close(fd)
