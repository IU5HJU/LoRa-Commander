"""Mappa di zona senza Internet: legge un pacchetto MBTiles (fatto con tools/tessere_zona.py)."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Optional

from .pmtiles import VectorPack


def open_map(path: str):
    """Il pacchetto giusto secondo il tipo di file: vettoriale (.pmtiles) o immagini (.mbtiles)."""
    return VectorPack(path) if path.lower().endswith(".pmtiles") else TilePack(path)


class TilePack:
    encoding = None  # le immagini sono già compresse

    def __init__(self, path: str):
        if not Path(path).is_file():
            raise OSError(f"mappa non trovata: {path}")
        self._lock = threading.Lock()
        self._db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
        try:
            meta = dict(self._db.execute("SELECT name, value FROM metadata"))
            low, high = self._db.execute("SELECT MIN(zoom_level), MAX(zoom_level) FROM tiles").fetchone()
        except sqlite3.Error as exc:
            self._db.close()
            raise ValueError(f"{path}: non è un file MBTiles ({exc})") from exc
        if low is None:
            self._db.close()
            raise ValueError(f"{path}: nessuna tessera")
        try:
            bounds = [float(v) for v in meta.get("bounds", "").split(",")]
        except ValueError:
            bounds = []
        self.mime = "image/jpeg" if meta.get("format", "").lower() in ("jpg", "jpeg") else "image/png"
        self.info = {"name": meta.get("name", "zona"), "bounds": bounds if len(bounds) == 4 else None,
                     "minzoom": low, "maxzoom": high,
                     "attribution": meta.get("attribution", "© OpenStreetMap contributors")}

    def tile(self, z: int, x: int, y: int) -> Optional[bytes]:
        """Tessera in schema XYZ (nel file le righe sono in schema TMS, contate dal basso)."""
        if not (0 <= z <= 22 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            return None
        with self._lock:
            row = self._db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                                   (z, x, 2 ** z - 1 - y)).fetchone()
        return row[0] if row else None

    def close(self) -> None:
        with self._lock:
            self._db.close()
