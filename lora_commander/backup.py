"""Copia dell'archivio su una chiavetta USB: `python3 -m lora_commander.backup lora-commander.db config.json`, da root.

Lo avviano systemd (ogni ora) e udev (appena si inserisce la chiavetta): vedi README. È separato dal programma: se la
chiavetta manca o è guasta, LoRa-Commander non se ne accorge. L'archivio contiene tutta la storia, quindi una copia sola
recupera anche i giorni in cui la chiavetta non c'era. Non formatta e non tocca i file altrui: scrive solo in FOLDER.
Con le copie ci sono i registri Excel di tutti gli eventi, da leggere su qualunque PC.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import zlib
from contextlib import closing
from datetime import datetime, tzinfo
from pathlib import Path
from typing import List, Optional
from zoneinfo import ZoneInfo

from . import archive

FOLDER = "LoRa-Commander-copie"
REPORTS = "registri"
DAYS = 14
STATE = Path("/var/lib/lora-commander/copia.json")  # lo legge anche la pagina
SYSTEMS = {"vfat": "vfat", "exfat": "exfat", "ntfs": "ntfs3", "ext4": "ext4", "ext3": "ext4", "ext2": "ext4"}
NAME = re.compile(r"lora-commander-(\d{4}-\d\d-\d\d)-\d{6}\.db")
GUIDE = """Copie dell'archivio di LoRa-Commander: messaggi, eventi, posizioni, meteo, terremoti e vulcani.
Contengono nominativi, testi e posizioni: vanno trattate come riservate.

Ogni file .db contiene tutto, tranne le posizioni degli eventi più vecchie di 7 giorni: quelle sono nella cartella "archivio",
un file per giornata. Di solito basta il .db più recente, insieme a tutta la cartella "archivio". Per ripristinarli sul Raspberry:
  sudo systemctl stop lora-commander
  cp lora-commander-DATA-ORA.db /home/pi/LoRa-Commander/lora-commander.db
  cp -r archivio /home/pi/LoRa-Commander/
  sudo systemctl start lora-commander
Se la cartella di destinazione ha già un lora-commander.db, metterlo prima da parte.
I file di "archivio" sono tabelle CSV compresse: si aprono anche senza il programma, con 7-Zip e un foglio di calcolo.

La cartella "registri" contiene un file Excel per ogni evento, e una sottocartella con un file per ogni giornata. Vengono riscritti:
per aggiungere appunti, salvarli con un altro nome. I registri non si cancellano mai da soli.
"""


class Failure(Exception):
    """Problema da mostrare così com'è nella pagina."""


def state() -> Optional[dict]:
    """Esito dell'ultima copia, None se la copia automatica non è installata."""
    try:
        data = json.loads(STATE.read_text())
        return {key: data.get(key) for key in ("time", "result", "message")}
    except (OSError, ValueError, AttributeError):
        return None


def snapshot(database: Path, target: Path) -> None:
    """Copia coerente anche mentre il programma scrive, e controllata."""
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as source, \
            closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
        if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Failure("l'archivio risulta danneggiato: copia non fatta, quelle precedenti restano")


_digest = archive.digest


def copied() -> dict:
    """Giornate dell'archivio che l'ultima copia ha riletto dalla chiavetta: file -> impronta. Vuoto se la chiavetta ora manca o ha un problema."""
    try:
        data = json.loads(STATE.read_text())
        return dict(data["archive"]) if data["result"] == "ok" and time.time() - data["time"] < 7200 else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def store_archive(source: Path, root: Path) -> tuple:
    """Copia le giornate archiviate e le rilegge tutte. Ritorna le impronte di quelle uguali nei due posti e i problemi trovati."""
    good, troubles = {}, []
    for path in archive.Archive(source, None, None).files():
        name = str(path.relative_to(source))
        final = root / FOLDER / archive.FOLDER / name
        mark = archive.digest(path)
        try:
            if not final.exists() or archive.digest(final, reread=True) != mark:
                rows = archive.read(path)  # un file rovinato sulla SD non deve sostituire quello buono
                if final.exists():
                    try:
                        old = archive.read(final)
                    except (OSError, EOFError, ValueError, zlib.error):
                        old = {}
                    if any(key not in rows for key in old):
                        troubles.append(f"{name}: sulla chiavetta ci sono posizioni che qui mancano, file non sostituito")
                        continue
                if shutil.disk_usage(root).free < path.stat().st_size + 1_000_000:
                    raise Failure("chiavetta piena")
                final.parent.mkdir(parents=True, exist_ok=True)
                _write(path, final)
            good[name] = mark
        except (EOFError, ValueError, zlib.error) as error:
            troubles.append(f"{name}: file rovinato sulla SD ({error})")
    return good, troubles


def surplus(folder: Path) -> List[Path]:
    """Copie da togliere: restano gli ultimi giorni con copie e, per ogni giorno, la più recente e la più grande.

    La più grande serve se si inserisce la chiavetta in un Raspberry appena reinstallato: la sua copia, quasi vuota, non deve
    cancellare quella buona dello stesso giorno."""
    days = {}
    for path in sorted(folder.iterdir()):
        match = NAME.fullmatch(path.name)
        if match:
            days.setdefault(match[1], []).append(path)
    keep = set()
    for day in sorted(days)[-DAYS:]:
        keep |= {days[day][-1], max(days[day], key=lambda p: p.stat().st_size)}
    return [path for paths in days.values() for path in paths if path not in keep]


def _final(path: Path, end: float) -> bool:
    """Il registro sulla chiavetta è già quello definitivo? Il margine è per le conferme in ritardo e per gli orari di FAT32."""
    return path.exists() and path.stat().st_mtime > end + 3 * 3600


def reports(fresh: Path, folder: Path, config: Path, days: Optional[Path] = None, present: Optional[Path] = None) -> None:
    """Registri di tutti gli eventi, uguali a quelli della pagina, e di ogni giornata. Si lavora su una seconda copia: la prima resta intatta.

    days: archivio a giorni; present: registri già sulla chiavetta, per non rifare quelli di giornate o eventi finiti."""
    from .hub import Hub  # qui, perché anche Hub usa questo modulo
    from .storage import Store
    settings = json.loads(config.read_text(encoding="utf-8"))
    work = folder.with_suffix(".db")
    shutil.copyfile(fresh, work)
    store = Store(str(work))
    try:
        # mai avviato: le schede non vengono contattate
        hub = Hub(settings["boards"], store, positions=settings.get("positions"), zone=settings.get("timezone", "Europe/Rome"), archive=days)
        for event in hub.events:
            moment = datetime.fromtimestamp(event.opened, hub.zone)
            jobs = [(None, f"n{event.id}.xlsx", event.closed or float("inf"))]
            jobs += [(day, f"giornate-n{event.id}-{moment:%Y-%m-%d}/{day}.xlsx", archive.bounds(day, hub.zone)[1]) for day in hub.event_days(event)]
            for day, tail, end in jobs:
                if day and present and _final(present / tail, end):
                    continue
                if not day and present and any(_final(p, end) for p in present.glob(f"registro-*-{moment:%Y-%m-%d}-{tail}")):
                    continue
                name, data = hub.report(event.id, day)
                target = folder / (tail if day else f"{Path(name).stem}-{tail}")  # il numero distingue eventi con lo stesso nome
                target.parent.mkdir(exist_ok=True)
                target.write_bytes(data)
    finally:
        store.close()


def _write(source: Path, final: Path) -> None:
    """Il file compare con il suo nome solo dopo essere stato scritto e riletto dalla chiavetta."""
    partial = final.with_name(final.name + ".parziale")
    with open(source, "rb") as src, open(partial, "wb") as dst:
        shutil.copyfileobj(src, dst)
        dst.flush()
        os.fsync(dst.fileno())
    if _digest(partial, reread=True) != _digest(source):
        partial.unlink()
        raise Failure("la chiavetta non restituisce i dati scritti: probabilmente è guasta")
    partial.replace(final)


def store_copy(source: Path, root: Path, moment: datetime) -> Path:
    """Scrive la copia, la rilegge per confronto e solo dopo toglie quelle in più."""
    folder = root / FOLDER
    folder.mkdir(exist_ok=True)
    for left in folder.rglob("*.parziale"):  # chiavetta tolta a metà copia
        left.unlink()
    if shutil.disk_usage(folder).free < source.stat().st_size + 1_000_000:
        raise Failure("chiavetta piena")
    final = folder / f"lora-commander-{moment:%Y-%m-%d-%H%M%S}.db"
    _write(source, final)
    guide = folder / "LEGGIMI.txt"
    if not guide.exists() or guide.read_text(encoding="utf-8", errors="replace") != GUIDE:
        guide.write_text(GUIDE, encoding="utf-8")
    for path in surplus(folder):
        path.unlink()
    os.sync()
    return final


def store_books(shelf: Path, root: Path) -> None:
    target, books = root / FOLDER / REPORTS, sorted(shelf.rglob("*.xlsx"))
    if shutil.disk_usage(root).free < sum(p.stat().st_size for p in books) + 1_000_000:
        raise Failure("chiavetta piena")
    for book in books:
        final = target / book.relative_to(shelf)
        final.parent.mkdir(parents=True, exist_ok=True)
        _write(book, final)
    os.sync()


def _run(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise Failure((done.stderr or done.stdout).strip()[:200] or f"{command[0]}: errore {done.returncode}")
    return done.stdout


def sticks() -> List[dict]:
    """Partizioni USB con un file system scrivibile, tranne il disco da cui è partito il sistema."""
    out = []

    def look(device: dict, busy: bool) -> None:
        children = device.get("children") or []
        if device.get("fstype") in SYSTEMS and not busy:
            if "ID_BUS=usb" in _run("udevadm", "info", "--query=property", device["path"]).splitlines():
                out.append(device)
        for child in children:
            look(child, busy)

    def mounts(device: dict) -> list:
        return [m for m in device.get("mountpoints") or [] if m] + [m for c in device.get("children") or [] for m in mounts(c)]

    for disk in json.loads(_run("lsblk", "-J", "-o", "PATH,FSTYPE,UUID,MOUNTPOINTS"))["blockdevices"]:
        look(disk, any(m == "/" or m.startswith(("/boot", "/usr", "/var", "/home")) for m in mounts(disk)))
    return out


def copy_all(database: Path, config: Path, known: Optional[str], zone: tzinfo) -> tuple:
    """Esito, spiegazione, identificativo della chiavetta usata e giornate dell'archivio che ci sono sopra."""
    found = sticks()
    if not found:
        return "missing", "chiavetta non inserita", known, {}
    errors, used, warnings, good = [], None, [], {}
    days = database.resolve().with_name(archive.FOLDER)
    with tempfile.TemporaryDirectory(prefix="lora-copia-") as work:
        fresh = Path(work) / "archivio.db"
        snapshot(database, fresh)
        for number, device in enumerate(found):
            # Fuori da work, che alla fine si cancella con tutto quello che contiene: se lo smontaggio fallisce, lì dentro c'è ancora la chiavetta.
            root = Path(tempfile.mkdtemp(prefix="lora-chiavetta-"))
            try:
                _run("mount", "-t", SYSTEMS[device["fstype"]], "-o", "nosuid,nodev,noexec", device["path"], str(root))
                try:
                    # La prima chiavetta inserita diventa quella delle copie; un'altra solo se ha già la cartella.
                    if known and device["uuid"] != known and not (root / FOLDER).is_dir():
                        errors.append(f"chiavetta diversa dal solito, non usata: per usarla creare la cartella {FOLDER}")
                        continue
                    now = datetime.now(zone)
                    store_copy(fresh, root, now)  # prima l'archivio: è la cosa più importante
                    marks, troubles = store_archive(days, root)
                    warnings += troubles
                    books = Path(work) / f"registri{number}"
                    books.mkdir()
                    try:
                        reports(fresh, books, config, days, root / FOLDER / REPORTS)
                        store_books(books, root)
                    except Exception as error:  # qualunque cosa succeda ai registri, l'archivio è già copiato
                        warnings.append(f"registri Excel non aggiornati: {error}")
                    if not used:
                        used, good = device["uuid"] or "senza-identificativo", marks
                finally:
                    _run("umount", str(root))
            except (Failure, OSError, subprocess.TimeoutExpired) as error:
                used = None
                errors.append(str(error))
            finally:
                try:
                    root.rmdir()  # mai rmtree: toglie solo una cartella vuota
                except OSError:
                    pass
    if used:
        return "ok", "; ".join(warnings)[:300], used, good
    return "error", "; ".join(errors), known, {}


def main(database: str, config: str) -> int:
    try:
        old = json.loads(STATE.read_text())
    except (OSError, ValueError):
        old = {}
    try:
        result, message, stick, good = copy_all(Path(database), Path(config), old.get("stick"), ZoneInfo("Europe/Rome"))
    except (Failure, OSError, ValueError, sqlite3.Error, subprocess.TimeoutExpired) as error:
        result, message, stick, good = "error", str(error), old.get("stick"), {}
    new = {"time": time.time() if result == "ok" else old.get("time"), "result": result, "message": message, "stick": stick, "archive": good}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    draft = STATE.with_suffix(".tmp")
    draft.write_text(json.dumps(new))
    draft.chmod(0o644)
    draft.replace(STATE)
    print("copia:", result, message, flush=True)
    return 0  # una chiavetta assente o guasta non è un guasto del Raspberry: l'esito si legge nella pagina


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
