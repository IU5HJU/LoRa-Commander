"""Radio DMR ricevute con una o più chiavette RTL-SDR: avvia dsd-fme e ne legge le posizioni.

Ogni rete è una scheda. Con meno chiavette che reti si salta da una frequenza all'altra, dopo ROUNDS giri di interrogazione.
"""
from __future__ import annotations

import logging
import math
import os
import re
import shlex
import signal
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from statistics import median
from typing import Dict, List, Optional

from .. import dmr
from ..model import Node
from .base import Driver

GAIN, WEAK_GAIN = 38, 49  # con segnale forte e debole
ASIDE = 0.05  # MHz: con dmr-ricevi la chiavetta si sintonizza accanto, perché al centro ha un disturbo suo
START_SECONDS = 4.0
ROUNDS = 2  # giri di interrogazione prima di cambiare frequenza
QUIET = 60.0  # secondi senza segnale DMR: si passa oltre. Una rete vera tace anche 26 secondi fra una radio e l'altra
EMPTY = 120.0  # c'è segnale ma nessuno chiede o manda posizioni
LONGEST = 300.0  # in ogni caso le altre reti non aspettano di più
RETRY = 10.0
TOGETHER = 3.0  # secondi entro cui dsd-fme e dmr-ricevi leggono lo stesso messaggio
SYNC = re.compile(rb"Sync: [+-]DMR(.*)")
COLOR = re.compile(rb"Color Code=(\d+)")
REAL, WITHIN = 3, 2.0  # pacchetti senza errori e con lo stesso codice colore, entro tanti secondi: una rete ne dà 30 al secondo, il rumore uno ogni tanto
REQUEST = re.compile(rb"LRRP SRC: \d+; Request from TGT: (\d+)")  # dsd-fme chiama TGT la radio interrogata
BLANK = re.compile(rb"Hytera LP; Radio: (\d+); No valid position")
UNREAD = re.compile(rb"Hytera LP; Opcode: ([0-9A-F]{4}) not decoded")  # tools/dsd-fme-hytera.patch
# Le misure le aggiungono tools/dsd-fme-segnale.patch (RMS) e dmr-ricevi (Power, già in dB rispetto al massimo della chiavetta)
SIGNAL = re.compile(rb" Signal; (?:RMS: (\d+)|Power: (-?[\d.]+)); Errors: (\d+);")  # un pacchetto: potenza e bit sbagliati fra i 20 del tipo
CHANNEL = re.compile(rb" Channel; (?:RMS: (\d+)|Power: (-?[\d.]+));")  # ogni secondo, anche se non si decodifica niente
BITS, BURSTS, FEW = 20, 600, 10  # bit per pacchetto, pacchetti che fanno la media (circa 20 secondi di trasmissione), e quanti ne servono
TRAIN = 5  # pacchetti in un secondo perché non sia rumore
FULL = {GAIN: -61.0, WEAK_GAIN: -72.0}  # dBm che riempiono la chiavetta, per ogni guadagno: stimati dal rumore proprio della chiavetta, docs/dmr.md
RMS_FULL = 127 * 128 / math.sqrt(2)  # il massimo di dsd-fme, dopo la decimazione per 128
CHIPS = {("0bda", "2832"), ("0bda", "2838")}
USB = Path("/sys/bus/usb/devices")

log = logging.getLogger("lora_commander")


def plugged() -> int:
    """Quante chiavette ci sono."""
    found = 0
    for vendor in USB.glob("*/idVendor"):
        try:
            found += (vendor.read_text().strip(), vendor.with_name("idProduct").read_text().strip()) in CHIPS
        except OSError:
            continue
    return found


class DmrDriver(Driver):
    """Una rete. Non si collega da sola: la fa ascoltare Tuner quando è il suo turno."""
    firmware = "Radio DMR (dsd-fme)"
    network = "DMR"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.frequency, self.weak = options["frequency"], bool(options.get("weak"))
        self.fixes = self.discarded = self.visits = 0
        self.blank = 0  # radio Hytera che rispondono senza GPS agganciato
        self.unread: Dict[str, int] = {}  # messaggi Hytera di altri tipi: tipo -> quanti
        self.heard = 0.0  # ultimo segnale DMR vero, non rumore
        self.asked = 0.0  # ultima richiesta della centrale
        self.listening: Optional[float] = None  # da quando la si ascolta; None = aspetta il suo turno
        self.rounds = 0  # giri dell'ultimo ascolto
        self._last = b""
        self._bursts, self._train, self._levels = deque(maxlen=BURSTS), deque(maxlen=TRAIN), deque(maxlen=30)
        self._measured = 0.0
        self._same: Dict[tuple, float] = {}  # con dmr-ricevi lo stesso messaggio può essere letto da tutti e due i programmi
        self._requests, self._answers = dmr.Rounds(), dmr.Rounds()
        self._held = dmr.Held()

    @property
    def held(self) -> list:
        """Le radio con una posizione in sospeso."""
        return self._held.radios(time.time())

    @property
    def info(self) -> str:
        return f"{self.frequency} MHz · " + ("in ascolto" if self.listening else "aspetta il suo turno")

    @property
    def signal(self) -> Optional[dict]:
        """Potenza e BER degli ultimi pacchetti DMR."""
        bursts = list(self._bursts)
        if len(bursts) < FEW:
            return None
        return {"dbm": round(median(p for p, _ in bursts)), "ber": round(100 * sum(e for _, e in bursts) / len(bursts) / BITS, 1), "ts": self._measured}

    @property
    def level(self) -> Optional[int]:
        """Il massimo in dBm degli ultimi 30 secondi di ascolto, che sia DMR o no."""
        return round(max(self._levels)) if self._levels else None

    def _dbm(self, rms: Optional[bytes], power: Optional[bytes]) -> float:
        return FULL[WEAK_GAIN if self.weak else GAIN] + (float(power) if power else 20 * math.log10(max(int(rms), 1) / RMS_FULL))

    def _measure(self, line: bytes) -> bool:
        """Riconosce le righe con le misure."""
        burst, channel = SIGNAL.search(line), CHANNEL.search(line)
        if channel:
            self._levels.append(self._dbm(channel[1], channel[2]))
        elif burst:
            now = time.monotonic()
            self._train.append(now)
            if len(self._train) == TRAIN and now - self._train[0] <= 1:
                self._bursts.append((self._dbm(burst[1], burst[2]), int(burst[3])))
                self._measured = time.time()
        return bool(channel or burst)

    def command(self, output: str, dongle: int) -> list:
        program = dmr.program()
        if not program:
            raise OSError("dsd-fme non è installato: le istruzioni sono in docs/dmr.md")
        # -o null e -V 0: la voce non si riproduce e non si salva
        if self.weak:
            receive = dmr.program("dmr-ricevi")
            if not receive:
                raise OSError("dmr-ricevi non è installato: le istruzioni sono in docs/dmr.md")
            # -l: il segnale arriva già filtrato
            chain = (["rtl_sdr", "-d", str(dongle), "-f", str(round((self.frequency + ASIDE) * 1e6)), "-s", "240000", "-g", str(WEAK_GAIN), "-"],
                     [receive, "-L", output], [program, "-fs", "-l", "-i", "-", "-o", "null", "-V", "0", "-L", output])
            return ["sh", "-c", " | ".join(shlex.join(c) for c in chain)]
        return [program, "-fs", "-i", f"rtl:{dongle}:{self.frequency:.6f}M:{GAIN}:0:12:0:2", "-o", "null", "-V", "0", "-L", output]

    def listen(self, sink, dongle: int, stop: threading.Event, others) -> None:
        """Ascolta finché tocca a un'altra rete: others() dice se ce n'è una che aspetta."""
        run = Path("/run/lora-commander")  # in memoria, per non consumare la SD
        self._requests, self._answers, self._last, self.rounds = dmr.Rounds(), dmr.Rounds(), b"", 0
        self._levels.clear()
        with tempfile.TemporaryDirectory(prefix="dmr-", dir=run if os.access(run, os.W_OK) else None) as folder:
            output = Path(folder) / "posizioni"
            process = subprocess.Popen(self.command(str(output), dongle), cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
            reader = threading.Thread(target=self._listen, args=(process.stderr,), name="dmr-log", daemon=True)
            reader.start()
            started, begun, ready, told = time.monotonic(), time.time(), False, 0.0
            self.listening = begun
            self.visits += 1
            try:
                while not stop.wait(0.5):
                    now = time.monotonic()
                    if process.poll() is not None:
                        raise OSError(f"dsd-fme si è fermato ({process.returncode}): {self._last.decode(errors='replace').strip()[:120] or 'nessun messaggio'}")
                    if not ready and now - started > START_SECONDS:
                        ready = True
                        sink.online()
                    if ready and self.heard > told:
                        told = self.heard
                        sink.online()
                    self.collect(output, sink)
                    self.rounds = max(self._requests.count, self._answers.count)
                    if ready and self._enough(now - started, time.time() - max(self.heard, begun)) and others():
                        return
            finally:
                self.listening = None
                self._end(process, signal.SIGTERM)  # tutta la catena, non solo il primo programma
                reader.join(5)  # finisce quando l'ultimo ha chiuso: solo allora la chiavetta è libera
                if reader.is_alive() or process.poll() is None:
                    self._end(process, signal.SIGKILL)
                process.wait()
                reader.join(5)
                process.stderr.close()
                self.collect(output, sink)

    @staticmethod
    def _end(process, how) -> None:
        try:
            os.killpg(process.pid, how)
        except ProcessLookupError:
            pass

    def _enough(self, seconds: float, silence: float) -> bool:
        empty = not (self._requests.any or self._answers.any)
        return self.rounds >= ROUNDS or silence > QUIET or empty and seconds > EMPTY or seconds > LONGEST

    def _listen(self, pipe) -> None:
        """Le righe di dsd-fme dicono solo se c'è segnale e a chi la centrale chiede la posizione: non si tengono."""
        begun = time.time()
        color, good = b"", []  # quando sono arrivati gli ultimi pacchetti buoni di quel codice colore
        for line in pipe:
            if self._measure(line):
                continue
            sync = SYNC.search(line)
            asked = REQUEST.search(line)
            if asked:
                self.asked = time.time()
                self._requests.heard(asked[1].decode(), time.monotonic())
            elif BLANK.search(line):
                self.blank += not self._twice(BLANK.search(line)[1].decode())
            elif UNREAD.search(line):
                kind = UNREAD.search(line)[1].decode()
                self.unread = {**self.unread, kind: self.unread.get(kind, 0) + 1}
            elif sync:
                found = COLOR.search(sync[1])
                if not found or b"ERR" in sync[1]:
                    continue
                now = time.monotonic()
                good = [t for t in good if now - t <= WITHIN][1 - REAL:] + [now] if found[1] == color else [now]
                color = found[1]
                if len(good) >= REAL:
                    self.heard = time.time()
            elif self.heard < begun and line.strip():
                self._last = line

    def _twice(self, *what) -> bool:
        if not self.weak:
            return False
        now = time.monotonic()
        again = now - self._same.get(what, -TOGETHER) < TOGETHER
        self._same = {**{k: t for k, t in self._same.items() if now - t < TOGETHER}, what: now}
        return again

    def collect(self, output: Path, sink) -> None:
        """Si sposta il file prima di leggerlo: dsd-fme lo riapre a ogni riga, così non cresce e non si perde niente."""
        taken = output.with_suffix(".letto")
        try:
            output.rename(taken)
        except FileNotFoundError:
            return
        time.sleep(0.05)  # una riga iniziata un istante prima
        lines = taken.read_text(errors="replace").splitlines()
        taken.unlink()
        for line in lines:
            try:
                fix = dmr.parse(line)
            except ValueError:
                self.discarded += 1
                continue
            if fix is None or self._twice(fix.radio, fix.lat, fix.lon):
                continue
            self.fixes += 1
            self.heard = time.time()
            self._answers.heard(fix.radio, time.monotonic())
            place, now, doubt = (fix.lat, fix.lon), time.time(), self.options.get("doubt")
            if doubt and not self._held.accept(fix.radio, place, now, doubt(self.board_id, fix.radio, place, now)):
                continue
            moving = fix.speed is not None and fix.speed >= 1
            comment = f"{fix.speed:.0f} km/h" + (f", direzione {fix.course}°" if fix.course is not None else "") if moving else "ferma" if fix.speed is not None else None
            # L'ora è quella di ricezione: quella nel pacchetto dipende dall'orologio della radio
            sink.node(Node(self.board_id, fix.radio, last_seen=time.time(), lat=fix.lat, lon=fix.lon, comment=comment))


class Tuner:
    """Divide le reti fra le chiavette. Se bastano, ognuna resta sulla sua; altrimenti si salta, passando ogni volta dalla prioritaria.
    Con più chiavette che non bastano, la prioritaria ne ha una tutta sua."""

    def __init__(self, boards: List, priority: Optional[str] = None):
        self.boards, self.priority = {b.id: b for b in boards}, priority
        self.dongles = 0
        self._lock, self._stop = threading.Lock(), threading.Event()
        self._busy: set = set()
        self._ended: Dict[str, float] = {}  # quando si è smesso di ascoltare ogni rete
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._supervise, name="dmr-tuner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Aspetta che dsd-fme lasci le chiavette."""
        self._stop.set()
        if self._thread:
            self._thread.join(15)

    def _supervise(self) -> None:
        """Se si aggiunge o si toglie una chiavetta la divisione ricomincia."""
        while not self._stop.is_set():
            self.dongles = plugged()
            if not self.dongles:
                self._all("offline", "chiavetta SDR non collegata")
                self._stop.wait(5)
                continue
            self._all("online", "")  # chi aspetta il suo turno non è un guasto
            self._busy.clear()
            again = threading.Event()
            workers = [threading.Thread(target=self._work, args=(i, again), name=f"dmr-{i}", daemon=True) for i in range(min(self.dongles, len(self.boards)))]
            for worker in workers:
                worker.start()
            while not self._stop.wait(2) and plugged() == self.dongles:
                pass
            again.set()
            for worker in workers:
                worker.join(12)
        self._all("offline", "")

    def _all(self, status: str, error: str) -> None:
        for board in self.boards.values():
            board.status, board.error = status, error

    def take(self, previous: Optional[str]) -> Optional[str]:
        """La prossima rete da ascoltare, fra quelle che nessun'altra chiavetta sta ascoltando."""
        with self._lock:
            if previous:
                self._busy.discard(previous)
                self._ended[previous] = time.monotonic()
            free = [b for b in self.boards if b not in self._busy]
            fresh = [b for b in free if b != previous] or free
            if not fresh:
                return None
            chosen = self.priority if self.priority in fresh else min(fresh, key=lambda b: self._ended.get(b, 0.0))
            self._busy.add(chosen)
            return chosen

    def waiting(self, current: str) -> bool:
        """Un'altra rete aspetta, e questa può lasciarle la chiavetta?"""
        with self._lock:
            if current == self.priority and min(self.dongles, len(self.boards)) > 1:
                return False
            return any(b not in self._busy for b in self.boards)

    def _work(self, dongle: int, stop: threading.Event) -> None:
        current = None
        while not stop.is_set():
            current = self.take(current)
            if current is None:
                stop.wait(2)
                continue
            board = self.boards[current]
            try:
                board.driver.listen(board, dongle, stop, lambda: self.waiting(current))
            except Exception as exc:  # una rete guasta non deve fermare le altre
                board.status, board.error = "offline", str(exc) or type(exc).__name__
                log.warning("scheda %s: %s", board.id, board.error)
                stop.wait(RETRY)
