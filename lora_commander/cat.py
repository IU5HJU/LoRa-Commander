"""CAT della radio con Hamlib: si sceglie dalla pagina Motore, avvia `rigctl` e legge frequenza e modo.

Non si usa rigctld di proposito: resterebbe una porta di rete da cui un altro programma può chiedere il PTT, e con alcuni modelli
(FT-817) «-P NONE» non lo impedisce. A rigctl invece scrive solo questo modulo, e solo le due domande di QUESTIONS.
"""
from __future__ import annotations

import logging
import os
import re
import select
import subprocess
import termios
import threading
import time
import tty
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, List, Optional

log = logging.getLogger("lora_commander")

SPEEDS = (4800, 9600, 19200, 38400, 57600, 115200)
QUESTIONS = {"frequency": b"f\n", "mode": b"m\n"}  # le sole cose che si chiedono alla radio attraverso Hamlib
POLL_SECONDS, RETRY_SECONDS, REPLY_SECONDS = 3.0, 10.0, 12.0
MODEL = re.compile(r"\s*(\d+)\s{2,}(\S.*?)\s{2,}(\S.*?)\s{2,}\S+\s+(?:Stable|Beta|Alpha|Untested|Buggy)\b")
VIRTUAL = {"Hamlib", "FLRig", "TRXManager"}  # non sono radio
# Risposta delle Yaesu a "ID;" -> modello Hamlib
YAESU = {"0101": 1030, "0102": 1030, "0103": 1030, "0241": 1027, "0244": 1046, "0251": 1029, "0252": 1029, "0310": 1028, "0362": 1032,
         "0460": 1037, "0462": 1037, "0570": 1035, "0583": 1034, "0650": 1036, "0670": 1035, "0681": 1040, "0682": 1044, "0761": 1042, "0800": 1049}
FT817 = 1020


def _text(path: Path) -> str:
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def _usb(path: Path) -> tuple:
    """Interfaccia e apparato USB a cui appartiene un dispositivo del kernel."""
    interface, path = None, path.resolve()
    for folder in (path, *path.parents):
        if interface is None and (folder / "bInterfaceNumber").exists():
            interface = folder
        if (folder / "idVendor").exists():
            return interface, folder
    return None, None


def ports(sys: Path = Path("/sys/class"), dev: Path = Path("/dev")) -> List[dict]:
    """Porte seriali USB, senza aprirle: che cosa sono e quali stanno nella stessa interfaccia della scheda audio."""
    hubs = set()
    for card in (sys / "sound").glob("card*"):
        device = _usb(card / "device")[1] if (card / "device").exists() else None
        if device:
            hubs.add(device.parent)
    links = {}
    if (dev / "serial/by-id").is_dir():
        links = {os.path.realpath(p): str(p) for p in sorted((dev / "serial/by-id").iterdir())}
    found = []
    for entry in sorted((sys / "tty").glob("tty*")):
        if not (entry / "device").exists():
            continue
        interface, device = _usb(entry / "device")
        if not device:
            continue
        name, path = _text(interface / "interface") if interface else "", str(dev / entry.name)
        role = "cat" if name.startswith("Enhanced") else "ptt" if name.startswith("Standard") else ""
        found.append({"device": path, "path": links.get(os.path.realpath(path), path), "product": _text(device / "product") or "seriale USB", "role": role,
                      # un hub interno (1-1.4) con dentro audio e seriale è un'unica interfaccia; una porta del Raspberry no
                      "radio": device.parent in hubs and device.name.count(".") >= 2})
    return found


def models(program: str = "rigctl") -> List[dict]:
    try:
        text = subprocess.run([program, "-l"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows = [m.groups() for m in map(MODEL.match, text.splitlines()) if m]
    return [{"id": int(n), "brand": brand, "name": name} for n, brand, name in rows if brand not in VIRTUAL]


def _ask(fd: int, question: bytes, end: Callable[[bytes], bool], seconds: float = 0.4) -> bytes:
    termios.tcflush(fd, termios.TCIOFLUSH)
    os.write(fd, question)
    reply, limit = b"", time.monotonic() + seconds
    while not end(reply) and time.monotonic() < limit:
        if select.select([fd], [], [], max(0, limit - time.monotonic()))[0]:
            reply += os.read(fd, 64)
    return reply


def _frequency_817(reply: bytes) -> Optional[int]:
    digits = reply[:4].hex()
    if len(reply) != 5 or not digits.isdigit():
        return None
    value = int(digits) * 10
    return value if 100_000 <= value <= 470_000_000 else None


def identify(path: str, speeds=(38400, 9600, 4800, 19200, 57600, 115200)) -> Optional[dict]:
    """Prova le velocità e chiede alla radio chi è. Solo domande di lettura: frequenza (FT-817 e simili) e «ID;» (le altre)."""
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        def speed(value: int) -> None:
            tty.setraw(fd)
            a = termios.tcgetattr(fd)
            a[2] = (a[2] | termios.CLOCAL | termios.CREAD | termios.CSTOPB) & ~getattr(termios, "CRTSCTS", 0)
            a[4] = a[5] = getattr(termios, f"B{value}")
            termios.tcsetattr(fd, termios.TCSANOW, a)
            time.sleep(0.05)
        for value in (v for v in speeds if v <= 38400):  # prima queste: comandi di 5 byte, che le altre radio ignorano
            speed(value)
            if _frequency_817(_ask(fd, b"\0\0\0\0\x03", lambda r: len(r) >= 5)):
                return {"model": FT817, "speed": value, "id": "FT-817"}
        for value in speeds:
            speed(value)
            _ask(fd, b";", lambda r: b";" in r, 0.1)  # chiude un comando rimasto a metà
            found = re.search(rb"ID(\d{3,4});", _ask(fd, b"ID;", lambda r: re.search(rb"ID\d+;", r) is not None))
            if found:
                code = found[1].decode()
                return {"model": YAESU.get(code), "speed": value, "id": code}
        return None
    finally:
        os.close(fd)


class Cat:
    """Tiene acceso rigctl con la configurazione scelta e ne legge lo stato."""

    def __init__(self, config: Optional[dict] = None, save: Callable[[Optional[dict]], None] = lambda c: None,
                 ports: Callable[[], List[dict]] = ports, program: str = "rigctl",
                 ptt: Callable[[], Optional[str]] = lambda: None):
        self.config, self._save, self.ports, self.program = config, save, ports, program
        self.ptt, self.lent = ptt, False  # la porta del PTT su RTS/DTR non si apre mai per il CAT; lent: la usa Dire Wolf per il PTT via CAT
        self.thread: Optional[threading.Thread] = None
        self._stop, self._changed, self._idle = threading.Event(), threading.Event(), threading.Event()
        self._paused, self._lock, self._models = False, threading.Lock(), None
        self._state = {"status": "off", "error": "", "frequency": None, "mode": ""}

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, name="cat", daemon=True)
        self.thread.start()

    def lend(self, lent: bool) -> None:
        self.lent = lent
        self._changed.set()

    def stop(self) -> None:
        self._stop.set()
        self._changed.set()

    def models(self) -> List[dict]:
        if not self._models:
            self._models = models()
        return self._models

    def state(self) -> dict:
        return {"config": self.config, **self._state}

    def _port(self, path) -> dict:
        port = next((p for p in self.ports() if p["path"] == path), None)
        if port is None:
            raise ValueError("questa porta seriale non è collegata")
        if port["role"] == "ptt":
            raise ValueError("questa è la porta del PTT: per il CAT scegli l'altra (Enhanced)")
        if path == self.ptt():
            raise ValueError("su questa porta c'è il PTT: aprirla per il CAT manderebbe la radio in trasmissione")
        return port

    def configure(self, config: Optional[dict]) -> None:
        if config is not None:
            self._port(config.get("port"))
            if type(config.get("model")) is not int or config["model"] not in {m["id"] for m in self.models()}:
                raise ValueError("modello di radio sconosciuto")
            if config.get("speed") not in SPEEDS:
                raise ValueError("velocità non valida")
            config = {k: config[k] for k in ("model", "port", "speed")}
        with self._lock:
            self._save(config)
            self.config = config
            self._set("connecting" if config else "off")
            self._changed.set()

    def search(self, path) -> dict:
        """Cerca la radio sulla porta scelta; intanto rigctl la lascia libera."""
        port = self._port(path)
        if self.lent:
            raise ValueError("la porta è in uso per il PTT via CAT: prima spegni la trasmissione")
        with self._released():
            try:
                found = identify(port["device"])
            except OSError as exc:
                raise ValueError(f"la porta non si apre: {exc.strerror}")
        if not found:
            raise ValueError("nessuna risposta: controlla che la radio sia accesa e il cavo CAT, oppure scegli modello e velocità a mano")
        return found

    @contextmanager
    def _released(self):
        if not self._lock.acquire(timeout=1):
            raise ValueError("ricerca già in corso")
        try:
            self._idle.clear()
            self._paused = True
            self._changed.set()
            if self.thread and self.thread.is_alive() and not self._idle.wait(14):
                raise ValueError("la porta è ancora occupata: riprova")
            yield
        finally:
            self._paused = False
            self._changed.set()
            self._lock.release()

    def _set(self, status: str, error: str = "", frequency: Optional[int] = None, mode: str = "") -> None:
        if error and error != self._state["error"]:
            log.warning("CAT: %s", error)
        self._state = {"status": status, "error": error, "frequency": frequency, "mode": mode}

    def _run(self) -> None:
        while not self._stop.is_set():
            self._changed.clear()
            config = self.config
            if self._paused or self.lent or not config:
                if config and self.lent and self._state["status"] != "lent":
                    self._set("lent")
                if not config and self._state["status"] != "off":
                    self._set("off")
                self._idle.set()
                self._changed.wait(0.5)
                continue
            try:
                self._serve(config)
            except OSError as exc:
                self._set("offline", str(exc))
            self._changed.wait(RETRY_SECONDS)

    def _serve(self, config: dict) -> None:
        if not any(p["path"] == config["port"] for p in self.ports()):
            raise OSError("la porta seriale non è collegata")
        try:  # stdbuf: le risposte arrivano riga per riga
            child = subprocess.Popen(["stdbuf", "-oL", self.program, "-m", str(config["model"]), "-r", config["port"], "-s", str(config["speed"])],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except FileNotFoundError:
            raise OSError("manca stdbuf (coreutils)")
        try:
            while not self._changed.is_set():
                frequency = int(float(self._question(child, "frequency", "Frequency")))
                self._set("online", "", frequency, self._question(child, "mode", "Mode"))
                self._changed.wait(POLL_SECONDS)
        except InterruptedError:
            pass
        except ValueError:
            raise OSError("la radio ha dato una risposta che non si capisce")
        finally:
            child.terminate()
            try:
                child.wait(3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdin.close()
            child.stdout.close()

    def _question(self, child: subprocess.Popen, question: str, field: str) -> str:
        """Una domanda a rigctl; se intanto cambia la configurazione si interrompe subito."""
        silent = OSError("la radio non risponde: controllare modello, velocità e cavo CAT")
        try:
            child.stdin.write(QUESTIONS[question])
        except OSError:
            raise OSError("Hamlib si è fermato: manca libhamlib-utils o la porta è occupata" if child.poll() == 127 else str(silent))
        reply, limit, found = b"", time.monotonic() + REPLY_SECONDS, None
        while not found:
            if self._changed.is_set():
                raise InterruptedError
            if time.monotonic() > limit:
                raise silent
            if select.select([child.stdout], [], [], 0.2)[0]:
                data = os.read(child.stdout.fileno(), 512)
                if not data:  # rigctl è uscito
                    raise OSError("manca Hamlib: installare libhamlib-utils" if child.wait() == 127 else str(silent))
                reply += data
                if b"error =" in reply:
                    raise silent
                found = re.search(rb"^(?:Rig command: )?" + field.encode() + rb": *(\S+)\s", reply, re.M)
        return found[1].decode("ascii", "replace")
