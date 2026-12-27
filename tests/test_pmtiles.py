"""Mappa vettoriale: un piccolo file PMTiles costruito qui, con una cartella interna e una secondaria."""
import gzip
import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from lora_commander.hub import Hub
from lora_commander.maps import open_map
from lora_commander.pmtiles import tile_id
from lora_commander.server import Server
from lora_commander.storage import Store

from .test_hub import get


def varint(value):
    out = b""
    while value > 127:
        out, value = out + bytes([value & 127 | 128]), value >> 7
    return out + bytes([value])


def directory(entries):
    ids = [e[0] for e in entries]
    out = varint(len(entries)) + b"".join(varint(b - a) for a, b in zip([0] + ids, ids))
    for field in (1, 2):
        out += b"".join(varint(e[field]) for e in entries)
    return gzip.compress(out + b"".join(varint(e[3] + 1) for e in entries))


def write_map(path):
    tiles = [gzip.compress(b"mondo"), gzip.compress(b"mare")]
    leaf = directory([(tile_id(2, 1, 0), 3, len(tiles[1]), len(tiles[0]))])  # tre tessere uguali di fila
    root = directory([(0, 1, len(tiles[0]), 0), (5, 0, len(leaf), 0)])
    meta = gzip.compress(json.dumps({"name": "Prova"}).encode())
    at = [127, 127 + len(root), 127 + len(root) + len(meta), 127 + len(root) + len(meta) + len(leaf)]
    head = b"PMTiles\x03" + struct.pack("<11Q", at[0], len(root), at[1], len(meta), at[2], len(leaf), at[3],
                                        sum(map(len, tiles)), 4, 2, 2)
    head += bytes([1, 2, 2, 1, 0, 2]) + struct.pack("<4i", 100000000, 430000000, 110000000, 440000000) + bytes(9)
    Path(path).write_bytes(head + root + meta + leaf + b"".join(tiles))


class VectorPackTest(unittest.TestCase):
    def test_hilbert_numbers(self):  # esempi della specifica PMTiles
        self.assertEqual([tile_id(*t) for t in ((0, 0, 0), (1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0), (2, 0, 0))],
                         [0, 1, 2, 3, 4, 5])
        self.assertEqual(tile_id(12, 3423, 1763), 19078479)

    def test_reads_and_serves(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "m.pmtiles")
            write_map(path)
            tiles = open_map(path)
            self.assertEqual((tiles.info["name"], tiles.info["bounds"], tiles.info["vector"]),
                             ("Prova", [10, 43, 11, 44], True))
            self.assertEqual(gzip.decompress(tiles.tile(0, 0, 0)), b"mondo")
            self.assertIsNone(tiles.tile(1, 0, 0))
            self.assertIsNone(tiles.tile(3, 0, 0))
            found = [t for t in range(16) if tiles.tile(2, t % 4, t // 4)]
            self.assertEqual(len(found), 3)
            server = Server(("127.0.0.1", 0), Hub([], Store()), tiles)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with get(f"http://127.0.0.1:{server.server_port}/tiles/0/0/0") as response:
                    self.assertEqual(response.headers["Content-Encoding"], "gzip")
                    self.assertEqual(gzip.decompress(response.read()), b"mondo")
            finally:
                server.shutdown()
                server.server_close()
                tiles.close()

    def test_wrong_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.pmtiles"
            for content in (b"", b"PMTiles\x03" + bytes(119), b"PMTiles\x02" + bytes(200)):
                path.write_bytes(content)
                with self.assertRaises(ValueError):
                    open_map(str(path))
        with self.assertRaises(OSError):
            open_map("non-esiste.pmtiles")


if __name__ == "__main__":
    unittest.main()
