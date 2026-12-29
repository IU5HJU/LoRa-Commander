"""Archivio a giorni delle posizioni di un evento: un evento può durare mesi, e l'archivio attivo deve restare leggero.

Ogni giornata finita da più di ACTIVE giorni diventa un file CSV compresso, leggibile anche senza il programma. backup.py lo copia sulla
chiavetta e lo rilegge. Solo quando le due copie sono uguali quelle posizioni si tolgono dall'archivio attivo: senza chiavetta non si toglie
niente. Nessuna posizione va persa: il registro le ritrova, e i file non si cancellano mai da soli.
"""
from __future__ import annotations

import csv
import gzip
import hashlib
import io
import os
import re
from datetime import date, datetime, time as clock, timedelta, tzinfo
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

FOLDER = "archivio"
ACTIVE = 7  # giorni interi che restano nell'archivio attivo
FILE = re.compile(r"posizioni-(\d{4}-\d\d-\d\d)\.csv\.gz")
COLUMNS = ["orario", "stazione", "latitudine", "longitudine", "provenienza", "secondi_unix"]


def digest(path: Path, reread: bool = False) -> str:
    with open(path, "rb") as file:
        if reread:  # si vuole leggere dal disco, non dalla memoria
            os.posix_fadvise(file.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        found = hashlib.sha256()
        while block := file.read(1 << 20):
            found.update(block)
        return found.hexdigest()


def bounds(day: date, zone: tzinfo) -> Tuple[float, float]:
    """Inizio e fine di una giornata, anche quando cambia l'ora legale."""
    return tuple(datetime.combine(d, clock(), zone).timestamp() for d in (day, day + timedelta(days=1)))


def days(since: float, until: float, zone: tzinfo) -> List[date]:
    first, last = (datetime.fromtimestamp(ts, zone).date() for ts in (since, until))
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def read(path: Path) -> Dict[tuple, dict]:
    """(stazione, ora) -> posizione. Solleva OSError, EOFError o ValueError se il file è rovinato."""
    out = {}
    with gzip.open(path, "rt", encoding="utf-8", newline="") as file:
        rows = csv.reader(file)
        if next(rows, None) != COLUMNS:
            raise ValueError(f"{path.name}: non è un archivio di posizioni")
        for _, station, lat, lon, network, ts in rows:
            out[station, float(ts)] = {"station": station, "ts": float(ts), "lat": float(lat), "lon": float(lon), "network": network or None}
    return out


def write(path: Path, rows: Dict[tuple, dict], zone: tzinfo) -> None:
    """Il file compare con il suo nome solo dopo essere stato scritto e riletto."""
    text = io.StringIO()
    out = csv.writer(text)
    out.writerow(COLUMNS)
    for r in sorted(rows.values(), key=lambda r: (r["ts"], r["station"])):
        out.writerow([datetime.fromtimestamp(r["ts"], zone).strftime("%Y-%m-%d %H:%M:%S"), r["station"], repr(r["lat"]), repr(r["lon"]), r["network"] or "", repr(r["ts"])])
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".parziale")
    with open(partial, "wb") as file:
        file.write(gzip.compress(text.getvalue().encode("utf-8"), mtime=0))
        file.flush()
        os.fsync(file.fileno())
    if read(partial) != rows:
        partial.unlink()
        raise OSError(f"{path.name}: il disco non restituisce i dati scritti")
    partial.replace(path)


class Archive:
    def __init__(self, folder: Path, store, zone: tzinfo):
        self.folder, self.store, self.zone = Path(folder), store, zone

    def _event(self, event) -> Path:
        """Con l'ora di apertura: dopo una reinstallazione i numeri ripartono da 1."""
        return self.folder / f"evento-{event.id}-{datetime.fromtimestamp(event.opened, self.zone):%Y%m%d-%H%M%S}"

    def _files(self, event) -> Dict[date, Path]:
        folder = self._event(event)
        found = [(FILE.fullmatch(p.name), p) for p in folder.iterdir()] if folder.is_dir() else []
        return {date.fromisoformat(m[1]): p for m, p in sorted(found, key=lambda x: x[1].name) if m}

    def rotate(self, events, copied: Dict[str, str], now: float) -> Tuple[int, int]:
        """Scrive i file delle giornate vecchie e toglie dall'archivio attivo quelle già sulla chiavetta. copied: file -> impronta riletta da lì.
        Ritorna quante giornate ha scritto e quante posizioni ha tolto."""
        written = removed = 0
        limit = datetime.fromtimestamp(now, self.zone).date() - timedelta(days=ACTIVE)
        for event in events:
            keep = self.store.last_positions(event.id)  # l'ultima di ogni stazione resta: serve al registro generale
            for day in self.store.position_days(event.id, self.zone):
                if day >= limit:
                    continue
                path = self._event(event) / f"posizioni-{day}.csv.gz"
                present = {(p["station"], p["ts"]): p for p in self.store.positions_between(event.id, *bounds(day, self.zone))}
                known = read(path) if path.exists() else {}
                if any(known.get(k) != p for k, p in present.items()):
                    write(path, {**known, **present}, self.zone)
                    written += 1
                    continue  # prima deve passare sulla chiavetta
                if copied.get(str(path.relative_to(self.folder))) == digest(path, reread=True):
                    removed += self.store.drop_positions(event.id, [k for k in present if k not in keep])
        return written, removed

    def positions(self, event, since: float, until: float) -> List[dict]:
        """Tutte le posizioni di un periodo, da archivio attivo e file."""
        found = {(p["station"], p["ts"]): p for p in self.store.positions_between(event.id, since, until)}
        for day, path in self._files(event).items():
            start, end = bounds(day, self.zone)
            if start < until and end > since:
                found.update((k, p) for k, p in read(path).items() if since <= p["ts"] < until)
        return sorted(found.values(), key=lambda p: (p["ts"], p["station"]))

    def recent(self, event, most: int) -> Tuple[List[dict], Optional[date]]:
        """Le posizioni per il registro generale: tutte, o le giornate più recenti che ci stanno. In quel caso anche da che giorno."""
        active: Dict[date, dict] = {}
        for p in self.store.positions_between(event.id, 0, float("inf")):
            active.setdefault(datetime.fromtimestamp(p["ts"], self.zone).date(), {})[p["station"], p["ts"]] = p
        keep = self.store.last_positions(event.id)
        found = {k: p for rows in active.values() for k, p in rows.items() if k in keep}
        files, start, last = self._files(event), None, None
        for day in sorted({*active, *files}, reverse=True):
            rows = {**(read(files[day]) if day in files else {}), **active.get(day, {})}
            if last and len(found) + len(rows) > most:  # la giornata più recente c'è sempre
                start = last
                break
            found.update(rows)
            last = day
        return sorted(found.values(), key=lambda p: (p["ts"], p["station"])), start

    def files(self) -> Iterator[Path]:
        return (p for p in sorted(self.folder.glob("evento-*/*")) if FILE.fullmatch(p.name))
