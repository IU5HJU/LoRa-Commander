import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from lora_commander.hub import Hub
from lora_commander.maps import TilePack
from lora_commander.server import Server
from lora_commander.storage import Store


class MapTest(unittest.TestCase):
    def test_tiles_are_served_with_flipped_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "m.mbtiles")
            db = sqlite3.connect(path)
            db.executescript("CREATE TABLE metadata (name TEXT, value TEXT);"
                             "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);"
                             "INSERT INTO metadata VALUES ('bounds','10,43,11,44');"
                             "INSERT INTO tiles VALUES (2, 1, 3, X'ABCD');")
            db.commit()
            db.close()
            tiles = TilePack(path)
            server = Server(("127.0.0.1", 0), Hub([], Store()), tiles)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}"
            try:
                with urllib.request.urlopen(url + "/api/map") as response:
                    self.assertEqual(json.load(response)["pack"]["bounds"], [10, 43, 11, 44])
                with urllib.request.urlopen(url + "/tiles/2/1/0") as response:  # riga TMS 3 = XYZ 0
                    self.assertEqual(response.read(), b"\xab\xcd")
                with self.assertRaises(urllib.error.HTTPError) as missing:
                    urllib.request.urlopen(url + "/tiles/2/1/1")
                missing.exception.close()
                self.assertEqual(missing.exception.code, 404)
            finally:
                server.shutdown()
                server.server_close()
                tiles.close()

    def test_wrong_file(self):
        with self.assertRaises(OSError):
            TilePack("non-esiste.mbtiles")
        with self.assertRaises(ValueError):
            TilePack(__file__)


if __name__ == "__main__":
    unittest.main()
