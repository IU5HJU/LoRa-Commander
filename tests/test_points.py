"""Punti dell'evento messi a mano sulla mappa."""
import io
import json
import threading
import unittest
import urllib.error
import urllib.request
import zipfile

from lora_commander.hub import Hub
from lora_commander.server import Server
from lora_commander.storage import Store

from .test_hub import AUTH

GOOD = {"kind": "closed", "name": "Ponte  alla Navetta", "note": "deviazione da sud", "lat": 43.77, "lon": 11.2}


class PointTest(unittest.TestCase):
    def setUp(self):
        self.hub = Hub([{"id": "a", "driver": "simulator", "options": {}}], Store())
        self.hub.clock.state = lambda: {"ok": True}
        self.hub.change_event("open", name="Piena", calls="N1OP")
        self.event = self.hub.event.id

    def change(self, action, number=None, **data):
        self.hub.change_point(action, self.event, number, {**GOOD, **data})

    def names(self, hub=None):
        return [p["name"] for p in (hub or self.hub).snapshot()["event"]["points"]]

    def test_life_of_a_point(self):
        self.change("add")
        self.change("add", kind="flood", name="Via Roma", note="")
        first, second = self.hub.snapshot()["event"]["points"]
        self.assertEqual((first["name"], first["changed"], first["removed"]), ("Ponte alla Navetta", None, None))
        self.change("edit", first["id"], name="Ponte riaperto", lat=43.78)
        self.change("remove", second["id"])
        self.assertEqual(self.names(), ["Ponte riaperto"])
        self.assertEqual(self.names(Hub([], self.hub.store)), ["Ponte riaperto"])  # resta dopo un riavvio
        for action in ("remove", "edit"):
            with self.assertRaisesRegex(ValueError, "già stato tolto"):
                self.change(action, second["id"])
        self.hub.change_event("close", self.event)
        with self.assertRaisesRegex(ValueError, "non è più aperto"):
            self.change("add")
        book = zipfile.ZipFile(io.BytesIO(self.hub.report(self.event)[1]))
        points, steps = (book.read(f"xl/worksheets/sheet{i}.xml").decode() for i in (7, 6))
        self.assertIn("Via Roma", points)
        self.assertIn("Strada o ponte chiuso: Ponte alla Navetta (43.77000, 11.20000) - deviazione da sud", steps)
        self.assertIn("Punto tolto", steps)
        self.hub.change_event("open", name="Altro", calls="N1OP")
        self.assertEqual(self.names(), [])  # ogni evento ha i suoi

    def test_refused(self):
        for bad in ({"kind": "x"}, {"name": " "}, {"name": "x" * 61}, {"note": "x" * 201}, {"lat": 91}, {"lat": None}, {"lon": "11"}, {"lat": True}, {"lat": float("nan")}):
            with self.assertRaises(ValueError, msg=bad):
                self.change("add", **bad)
        with self.assertRaises(ValueError):
            self.change("sposta", 1)
        self.assertEqual(self.names(), [])

    def test_http(self):
        server = Server(("127.0.0.1", 0), self.hub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(data):
            try:
                return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/point", json.dumps(data).encode(),
                                                                     {**AUTH, "Content-Type": "application/json"})).status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code
        good = {"action": "add", "event": self.event, "id": None, **GOOD}
        self.assertEqual([post(good), post({**good, "event": "1"}), post({**good, "id": "1"}), post([]), post({**good, "event": 99})], [200, 400, 400, 400, 400])
        self.assertEqual(self.names(), ["Ponte alla Navetta"])


if __name__ == "__main__":
    unittest.main()
