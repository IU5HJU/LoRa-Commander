"""Ascolti a richiesta con la chiavetta SDR. Le navi, con l'AIS e AIS-catcher (ships.py, docs/ais.md); e i messaggi fra aerei e terra, per trovare METAR e ATIS: VDL Mode 2 con dumpvdl2, ACARS con acarsdec (docs/metar.md).

Usa la stessa chiavetta SDR delle radio DMR: per il tempo dell'ascolto la ricezione DMR è ferma, e riparte da sola.
Dei messaggi si contano solo quanti sono e da chi vengono; si tengono solo METAR e ATIS.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Iterator, Optional

from . import metar
from .drivers.dmr import plugged

BOARD = "metar"  # come una scheda, per l'archivio e le fonti dei dati
NETWORK = "METAR via radio"
MINUTES = (5, 15, 30, 60)
SYSTEMS = {"vdl2": ("dumpvdl2", ("136.725", "136.775", "136.825", "136.875", "136.975")), "acars": ("acarsdec", ("131.525", "131.725", "131.825", "131.850"))}
SHIPS = {"ais": ("AIS-catcher", ("161.975", "162.025"))}  # le navi: due canali vicini, sempre insieme
ALL = {**SYSTEMS, **SHIPS}
GAIN = "40"
BLOCK = re.compile(r"(?m)^\[#")  # acarsdec: ogni messaggio comincia così
UPLINK = re.compile(r"\bId : [A-Z]\b|\bLabel : SQ\b")  # da terra l'identificativo del blocco è una lettera, da un aereo una cifra; SQ è l'annuncio periodico di una stazione a terra
ASKED = re.compile(r"\bLabel : B9\b|\.TI2/0\d{2}[A-Z]{4}")  # un aereo chiede un ATIS
FREQUENCY = re.compile(r"\bF:(\d+\.\d+)")
IDLE = {"running": False, "system": None, "started": None, "until": None, "aircraft": 0, "ground": 0, "weather": 0, "asked": 0, "metars": [], "channels": {}, "error": "", "ended": None}

log = logging.getLogger("lora_commander")


def program(name: str) -> Optional[str]:
    own = [p for p in (Path.home() / "vdl2/inst/bin" / name, Path.home() / "ais/inst/bin" / name) if p.is_file()]
    return shutil.which(name) or (str(own[0]) if own else None)


def command(system: str, output: str, channels: list) -> list:
    name = ALL[system][0]
    found = program(name)
    if not found:
        raise OSError(f"{name} non è installato: le istruzioni sono in docs/metar.md")
    if system == "vdl2":
        return [found, "--rtlsdr", "0", "--gain", GAIN, "--output", f"decoded:json:file:path={output}", *(c + "M" for c in channels)]
    if system == "ais":  # scrive solo a schermo
        return ["sh", "-c", 'exec "$0" -d:0 -gr TUNER auto RTLAGC on -o 5 >"$1"', found, output]
    return [found, "--output", f"full:file:path={output}", "-g", GAIN, "--rtlsdr", "0", *channels]


def _strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for x in value.values() if isinstance(value, dict) else value:
            yield from _strings(x)


def parse(system: str, text: str) -> tuple:
    """Dai messaggi completi: (da terra?, frequenza, testo) per ognuno, e ciò che avanza perché non è ancora finito."""
    out = []
    if system == "vdl2":
        *lines, rest = text.split("\n")
        for line in lines:
            try:
                message = json.loads(line)["vdl2"]
                out.append((message["avlc"]["src"]["type"] == "Ground station", f"{message['freq'] / 1e6:.3f}", "\n".join(_strings(message))))
            except (ValueError, KeyError, TypeError):
                continue
        return out, rest
    if system == "ais":
        *lines, rest = text.split("\n")
        for line in lines:
            try:
                message = json.loads(line)
                out.append((f"{message['mmsi']:09d}".startswith(("00", "99")), {"A": "161.975", "B": "162.025"}.get(message.get("channel"), ""), line))  # da terra: stazioni costiere, fari e boe
            except (ValueError, KeyError, TypeError):
                continue
        return out, rest
    starts = [m.start() for m in BLOCK.finditer(text)]
    for begin, end in zip(starts, starts[1:]):  # l'ultimo può essere a metà: si legge quando ne arriva un altro, o alla fine
        frequency = FREQUENCY.search(text, begin, end)
        out.append((bool(UPLINK.search(text[begin:end])), frequency[1] if frequency else "", text[begin:end]))
    return out, text[starts[-1]:] if starts else text[-200:]


class Listener:
    def __init__(self, found: Callable, pause: Callable, resume: Callable, ship: Callable = lambda line: None, ended: Callable = lambda: None):
        self.found, self.pause, self.resume = found, pause, resume  # un METAR; libera la chiavetta; la ridà alle radio DMR
        self.ship, self.ended = ship, ended  # un messaggio di una nave; fine di un ascolto delle navi
        self._lock, self._stop = threading.Lock(), threading.Event()
        self._states, self._use = {"metar": dict(IDLE), "ais": dict(IDLE)}, "metar"  # ognuno ricorda il suo ultimo ascolto
        self._values: dict = {}  # quanti valori si sono letti di ogni bollettino: un messaggio lungo arriva a pezzi, sempre più completo
        self.thread: Optional[threading.Thread] = None

    @property
    def _state(self) -> dict:
        return self._states[self._use]

    @_state.setter
    def _state(self, value: dict) -> None:
        self._states[self._use] = value

    @property
    def running(self) -> bool:
        return any(s["running"] for s in self._states.values())

    def ships(self) -> dict:
        return {**self._states["ais"], "busy": self._states["metar"]["running"], "installed": bool(program(SHIPS["ais"][0]))}

    def state(self) -> dict:
        return {**self._states["metar"], "busy": self._states["ais"]["running"], "available": {s: channels for s, (_, channels) in SYSTEMS.items()}, "installed": {s: bool(program(name)) for s, (name, _) in SYSTEMS.items()}}

    def start(self, channels, minutes) -> None:
        """I canali di un sistema si ascoltano tutti insieme. VDL2 e ACARS sono troppo lontani per la chiavetta: con tutti e due il tempo si divide."""
        known = [c for _, all_ in ALL.values() for c in all_]
        if not isinstance(channels, list) or any(c not in known for c in channels) or type(minutes) is not int or minutes not in MINUTES:
            raise ValueError("scelta non valida")
        ships = [c in SHIPS["ais"][1] for c in channels]
        if any(ships) and not all(ships):
            raise ValueError("le navi e i METAR si ascoltano separatamente")
        if not channels:
            raise ValueError("scegli almeno una frequenza")
        plan = {s: [c for c in all_ if c in channels] for s, (_, all_) in ALL.items()}
        plan = {s: chosen for s, chosen in plan.items() if chosen}
        for system in plan:
            name = ALL[system][0]
            if not program(name):
                raise ValueError(f"{name} non è installato: le istruzioni sono in docs/{'ais' if system == 'ais' else 'metar'}.md")
        if not plugged():
            raise ValueError("chiavetta SDR non collegata")
        with self._lock:
            if self.running:
                raise ValueError("un ascolto è già in corso")
            self._stop.clear()
            self._values = {}
            self._use = "ais" if all(ships) else "metar"
            now = time.time()
            self._state = {**IDLE, "metars": [], "channels": {c: [0, 0, 0] for chosen in plan.values() for c in chosen}, "running": True, "started": now, "until": now + minutes * 60}
            self.thread = threading.Thread(target=self._run, args=(plan, minutes * 60), name="metar", daemon=True)
            self.thread.start()

    def stop(self, wait: float = 0) -> None:
        self._stop.set()
        if wait and self.thread:
            self.thread.join(wait)

    def _run(self, plan: dict, seconds: float) -> None:
        error = ""
        try:
            self.pause()
            self._state["until"] = time.time() + seconds
            for system, channels in plan.items():
                if not self._stop.is_set():
                    self._state["system"] = system
                    self._listen(system, channels, seconds / len(plan))
        except Exception as exc:  # comunque vada la chiavetta torna alle radio DMR
            error = str(exc) or type(exc).__name__
            log.warning("ascolto %s: %s", "delle navi" if self._use == "ais" else "METAR", error)
        finally:
            self._state = {**self._state, "running": False, "system": None, "error": error, "ended": time.time()}
            self.resume()
            if self._use == "ais":
                self.ended()

    def _listen(self, system: str, channels: list, seconds: float) -> None:
        run = Path("/run/lora-commander")  # in memoria, per non consumare la SD
        with tempfile.TemporaryDirectory(prefix="metar-", dir=run if os.access(run, os.W_OK) else None) as folder:
            output, notes = Path(folder) / "messaggi", Path(folder) / "note"
            with notes.open("wb") as file:
                process = subprocess.Popen(command(system, str(output), channels), cwd=folder, stdin=subprocess.DEVNULL, stdout=file, stderr=file, start_new_session=True)
            end, rest, read = time.monotonic() + seconds, "", 0
            try:
                while time.monotonic() < end and not self._stop.wait(1):
                    if process.poll() is not None:
                        last = notes.read_text(errors="replace").strip().splitlines() or ["nessun messaggio"]
                        raise OSError(f"{ALL[system][0]} si è fermato: {last[-1][:120]}")
                    rest, read = self._collect(system, output, rest, read)
            finally:
                for how in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(process.pid, how)
                        process.wait(5)
                        break
                    except ProcessLookupError:
                        break
                    except subprocess.TimeoutExpired:
                        continue
                process.wait()
            rest, read = self._collect(system, output, rest, read)
            self._take(parse(system, rest + ("\n[#" if system == "acars" else "\n"))[0])

    def _collect(self, system: str, output: Path, rest: str, read: int) -> tuple:
        try:
            with output.open("rb") as file:
                file.seek(read)
                new = file.read()
        except FileNotFoundError:
            return rest, read
        messages, rest = parse(system, rest + new.decode("utf-8", "replace"))
        self._take(messages)
        return rest, read + len(new)

    def _take(self, messages: list) -> None:
        for ground, frequency, text in messages:
            self._state["ground" if ground else "aircraft"] += 1
            counts = self._state["channels"].get(frequency, [0, 0, 0])  # da aerei, da terra, METAR
            counts[1 if ground else 0] += 1
            if self._use == "ais":
                self.ship(text)
                continue
            if ground and metar.about(text):
                self._state["weather"] += 1
            if not ground and ASKED.search(text):
                self._state["asked"] += 1
            now = time.time()
            for reading in [*metar.read(BOARD, text, now), *metar.read_atis(BOARD, text, now)]:
                key, values = [reading.station, reading.ts, reading.source], metar.richness(reading)
                if values <= self._values.get(tuple(key), 0):
                    continue
                self._values[tuple(key)] = values
                if key not in self._state["metars"]:
                    self._state["metars"] = [*self._state["metars"], key]
                    counts[2] += 1
                self.found(reading)
