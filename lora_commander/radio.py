"""Che radio è collegata: scheda audio, PTT e se può trasmettere. Si sceglie dalla pagina Motore e vale per qualsiasi radio.

La trasmissione è spenta finché non la si accende: senza, Dire Wolf non riceve né l'uscita audio né il PTT e nessuna porta si apre.
"""
from __future__ import annotations

import fcntl
import os
import re
import struct
import subprocess
import termios
import time
from pathlib import Path
from typing import Callable, List, Optional

SERIAL = {"RTS": termios.TIOCM_RTS, "DTR": termios.TIOCM_DTR, "RTS DTR": termios.TIOCM_RTS | termios.TIOCM_DTR}
METHODS = ("none", *SERIAL, "CAT", "CM108", "VOX")
DEFAULT = {"audio": None, "ptt": "none", "port": None, "tx": False, "volume": None}  # audio None: quella del config.json; volume None: non toccato
CARD = re.compile(r"[A-Za-z0-9_]+")
DEVICE = re.compile(r"/dev/[A-Za-z0-9_./:+-]+")


def cards(proc: Path = Path("/proc/asound")) -> List[dict]:
    """Schede audio con un ingresso."""
    return [{"id": (c / "id").read_text().strip(), "output": any(c.glob("pcm*p"))}
            for c in sorted(proc.glob("card[0-9]*")) if any(c.glob("pcm*c")) and (c / "id").exists()]


def _amixer(card: str, *command: str) -> str:
    if not CARD.fullmatch(card):
        raise ValueError("nome della scheda audio non valido")
    try:
        done = subprocess.run(["amixer", "-c", card, *command], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("il volume non si può leggere: manca amixer (alsa-utils) o la scheda non risponde")
    if done.returncode:
        raise ValueError("la scheda audio non è collegata")
    return done.stdout


def volume(card: str) -> Optional[dict]:
    """Volume dell'uscita verso la radio: il primo comando di riproduzione della scheda. None se non ce l'ha."""
    for part in re.split(r"(?=^Simple mixer control )", _amixer(card, "scontents"), flags=re.M):
        name, value = re.match(r"Simple mixer control '([^']+)',0", part), re.search(r"Playback \d+ \[(\d+)%\](?: \[(-?[\d.]+)dB\])?", part)
        if name and value and "pvolume" in part:
            return {"control": name[1], "percent": int(value[1]), "db": float(value[2]) if value[2] else None}
    return None


def set_volume(card: str, percent: int) -> None:
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("il volume va da 0 a 100")
    now = volume(card)
    if now is None:
        raise ValueError("questa scheda audio non ha un volume di uscita: regola il livello sull'interfaccia o sulla radio")
    _amixer(card, "sset", now["control"], f"{percent}%", "unmute") if "pswitch" in _amixer(card, "sget", now["control"]) else _amixer(card, "sset", now["control"], f"{percent}%")


def play(card: str, wav: bytes) -> None:
    if not CARD.fullmatch(card):
        raise ValueError("nome della scheda audio non valido")
    try:
        done = subprocess.run(["aplay", "-q", "-D", f"plughw:CARD={card},DEV=0"], input=wav, capture_output=True, timeout=8)
    except FileNotFoundError:
        raise OSError(2, "manca aplay (alsa-utils)")
    except subprocess.TimeoutExpired:
        raise OSError(5, "la scheda audio si è bloccata")
    if done.returncode:
        raise OSError(16, "la scheda audio non è collegata o è occupata")


def checked(data: dict, present: List[dict], ports: List[dict], cat: Optional[dict]) -> dict:
    new = {k: data.get(k, v) for k, v in DEFAULT.items()}
    card = next((c for c in present if c["id"] == new["audio"]), None)
    if new["audio"] is not None and card is None:
        raise ValueError("questa scheda audio non è collegata")
    if new["volume"] is not None and (type(new["volume"]) is not int or not 0 <= new["volume"] <= 100):
        raise ValueError("il volume va da 0 a 100")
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


def key(path: str, method: str, action: Callable[[], None] = lambda: time.sleep(1)) -> None:
    """Prova del PTT: MANDA IN TRASMISSIONE la radio mentre dura action (al massimo pochi secondi). Aprire la porta alza già per un attimo le due linee."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    both, chosen = struct.pack("I", SERIAL["RTS DTR"]), struct.pack("I", SERIAL[method])
    try:
        fcntl.ioctl(fd, termios.TIOCMBIC, both)
        time.sleep(0.5)
        fcntl.ioctl(fd, termios.TIOCMBIS, chosen)
        time.sleep(0.2)
        action()
    finally:
        try:
            fcntl.ioctl(fd, termios.TIOCMBIC, both)
        finally:
            os.close(fd)
