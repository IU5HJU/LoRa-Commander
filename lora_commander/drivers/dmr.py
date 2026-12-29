"""Radio DMR ricevute con una chiavetta RTL-SDR: avvia dsd-fme e ne legge le posizioni."""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .. import dmr
from ..model import Node
from .base import Driver, Sink

GAIN = 38
START_SECONDS = 4.0
SYNC = b"Sync: +DMR", b"Sync: -DMR"
CHIPS = {("0bda", "2832"), ("0bda", "2838")}
USB = Path("/sys/bus/usb/devices")


def plugged() -> bool:
    for vendor in USB.glob("*/idVendor"):
        try:
            if (vendor.read_text().strip(), vendor.with_name("idProduct").read_text().strip()) in CHIPS:
                return True
        except OSError:
            continue
    return False


class DmrDriver(Driver):
    firmware = "Radio DMR (dsd-fme)"
    network = "DMR"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.settings = options
        self.info = f"{options['frequency']:g} MHz · {options['group']}"
        self.fixes = self.discarded = 0
        self.heard = 0.0  # ultimo segnale DMR
        self._last = b""

    def command(self, output: str) -> list:
        program = self.options.get("program") or dmr.program()
        if not program:
            raise OSError("dsd-fme non è installato: le istruzioni sono in docs/dmr.md")
        # -o null e -V 0: la voce non si riproduce e non si salva
        return [program, "-fs", "-i", f"rtl:0:{self.settings['frequency']:.6f}M:{GAIN}:0:12:0:2", "-o", "null", "-V", "0", "-L", output]

    def run(self, sink: Sink, stop: threading.Event) -> None:
        if not plugged():
            raise OSError("chiavetta SDR non collegata")
        run = Path("/run/lora-commander")  # in memoria, per non consumare la SD
        with tempfile.TemporaryDirectory(prefix="dmr-", dir=run if os.access(run, os.W_OK) else None) as folder:
            output = Path(folder) / "posizioni"
            process = subprocess.Popen(self.command(str(output)), cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            reader = threading.Thread(target=self._listen, args=(process.stderr,), name="dmr-log", daemon=True)
            reader.start()
            started, ready, told, checked = time.monotonic(), False, 0.0, 0.0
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
                    if now - checked > 5:
                        checked = now
                        if not plugged():
                            raise OSError("chiavetta SDR scollegata")
                    self.collect(output, sink)
            finally:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                reader.join(5)
                process.stderr.close()

    def _listen(self, pipe) -> None:
        """Le righe di dsd-fme servono solo a sapere se c'è segnale: il contenuto non si tiene."""
        for line in pipe:
            if any(s in line for s in SYNC):
                self.heard = time.time()
            elif not self.heard and line.strip():
                self._last = line

    def collect(self, output: Path, sink: Sink) -> None:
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
            if fix is None:
                continue
            self.fixes += 1
            moving = fix.speed is not None and fix.speed >= 1
            comment = f"{fix.speed:.0f} km/h" + (f", direzione {fix.course}°" if fix.course is not None else "") if moving else "ferma" if fix.speed is not None else None
            # L'ora è quella di ricezione: quella nel pacchetto dipende dall'orologio della radio
            sink.node(Node(self.board_id, fix.radio, name=dmr.label(self.settings, fix.radio), last_seen=time.time(), lat=fix.lat, lon=fix.lon, comment=comment))
