"""Mappa di zona vettoriale in un solo file PMTiles v3 (https://github.com/protomaps/PMTiles), letta senza librerie."""
from __future__ import annotations

import gzip
import json
import os
import struct
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path
from typing import Optional

NONE, GZIP = 1, 2  # compressioni ammesse
VECTOR = 1
MAX_DIRECTORY = 50_000_000


def tile_id(z: int, x: int, y: int) -> int:
    """Numero della tessera: prima tutti gli zoom inferiori, poi la posizione sulla curva di Hilbert."""
    n, d = 2 ** z, 0
    s = n // 2
    while s:
        rx, ry = int(bool(x & s)), int(bool(y & s))
        d += s * s * ((3 * rx) ^ ry)
        if not ry:
            if rx:
                x, y = n - 1 - x, n - 1 - y
            x, y = y, x
        s //= 2
    return (4 ** z - 1) // 3 + d


def read_directory(data: bytes) -> list:
    """Voci (primo numero, ripetizioni, lunghezza, inizio); ripetizioni 0 = rimanda a un'altra cartella."""
    at = 0

    def varint() -> int:
        nonlocal at
        value = shift = 0
        while True:
            byte = data[at]
            at += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value
            shift += 7

    count, last, ids = varint(), 0, []
    for _ in range(count):
        last += varint()
        ids.append(last)
    runs = [varint() for _ in range(count)]
    lengths = [varint() for _ in range(count)]
    offsets = []
    for i in range(count):
        value = varint()
        offsets.append(value - 1 if value else offsets[i - 1] + lengths[i - 1])
    return list(zip(ids, runs, lengths, offsets))


class VectorPack:
    """Stessa interfaccia di maps.TilePack."""
    mime = "application/x-protobuf"

    def __init__(self, path: str):
        if not Path(path).is_file():
            raise OSError(f"mappa non trovata: {path}")
        self._file = open(path, "rb")
        try:
            head = os.pread(self._file.fileno(), 127, 0)
            if len(head) < 127 or head[:8] != b"PMTiles\x03":
                raise ValueError("non è un file PMTiles 3")
            root, root_size, meta, meta_size, self._leaves, _, self._data, _ = struct.unpack_from("<8Q", head, 8)
            self._inner, compression, kind, low, high = head[97:102]
            west, south, east, north = (v / 1e7 for v in struct.unpack_from("<4i", head, 102))
            if kind != VECTOR or self._inner not in (NONE, GZIP) or compression not in (NONE, GZIP):
                raise ValueError("tipo di tessere non gestito")
            self.encoding = "gzip" if compression == GZIP else None
            self._directory = lru_cache(maxsize=32)(self._load_directory)
            self._root = (root, root_size)
            self._directory(*self._root)
            details = json.loads(self._read(meta, meta_size)) if meta_size else {}
        except (ValueError, IndexError, struct.error, OSError, EOFError) as exc:
            self._file.close()
            raise ValueError(f"{path}: {exc}") from exc
        self.info = {"name": details.get("name", "zona"), "bounds": [west, south, east, north], "minzoom": low,
                     "maxzoom": high, "vector": True, "attribution": "© OpenStreetMap contributors · Protomaps"}

    def _read(self, offset: int, size: int) -> bytes:
        if size > MAX_DIRECTORY:
            raise ValueError("file danneggiato")
        data = os.pread(self._file.fileno(), size, offset)
        return gzip.decompress(data) if self._inner == GZIP else data

    def _load_directory(self, offset: int, size: int) -> tuple:
        entries = read_directory(self._read(offset, size))
        return [e[0] for e in entries], entries

    def tile(self, z: int, x: int, y: int) -> Optional[bytes]:
        if not (0 <= z <= self.info["maxzoom"] and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
            return None
        wanted, where = tile_id(z, x, y), self._root
        for _ in range(4):
            ids, entries = self._directory(*where)
            i = bisect_right(ids, wanted) - 1
            if i < 0:
                return None
            first, run, size, offset = entries[i]
            if run:
                return os.pread(self._file.fileno(), size, self._data + offset) if wanted < first + run else None
            where = (self._leaves + offset, size)
        return None

    def close(self) -> None:
        self._file.close()
