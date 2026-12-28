"""Filtri di ricezione dei messaggi."""
import json
import threading
import time
import unittest

from lora_commander.filters import Filter
from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.server import Server
from lora_commander.storage import Store

from .test_hub import get

ME = "N0CALL-11"
SENT = {"tutti": None, "stella": "*", "mio": ME, "mio2": "N0CALL-7", "altri": "N1CALL-1", "simile": "N0CALLX-1",
        "g222": "222", "g22298": "22298"}


class FilterTest(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.hub = Hub([{"id": "a", "driver": "simulator", "options": {"callsign": ME}}], self.store)
        for text, to in SENT.items():
            self.store.add(Message("a", "rx", "N2CALL", text, recipient=to, ts=time.time()))
        self.store.add(Message("a", "tx", ME, "inviato", recipient="N1CALL-1", ts=time.time()))

    def see(self, query):
        snapshot = self.hub.snapshot(Filter.from_query(query))
        return " ".join(m["text"] for m in snapshot["messages"]), snapshot["hidden"]

    def test_filters(self):
        everything = " ".join(SENT) + " inviato"
        for query, expected in (
                ("", (everything, 0)),
                ("all=0", ("mio mio2 altri simile g222 g22298 inviato", 2)),
                ("direct=0", ("tutti stella altri simile g222 g22298 inviato", 2)),
                ("others=0", ("tutti stella mio mio2 g222 g22298 inviato", 2)),
                ("group=0", ("tutti stella mio mio2 altri simile inviato", 2)),
                ("groups=222", ("tutti stella mio mio2 altri simile g222 inviato", 1)),
                ("all=0&others=0&group=0", ("mio mio2 inviato", 6)),  # solo DM
                ("view=222", ("g222", 0)),
                ("view=all&groups=222", ("tutti stella", 1)),
                ("view=direct&others=0", ("mio mio2 inviato", 2)),
                ("view=x'--&groups=a,1;2", (everything, 0))):  # valori non validi: ignorati
            self.assertEqual(self.see(query), expected, query)

    def test_busy_group_does_not_push_out_the_others(self):
        for _ in range(150):
            self.store.add(Message("a", "rx", "N2CALL", "rumore", recipient="222", ts=time.time()))
        self.assertNotIn("mio", self.see("")[0])
        self.assertIn("mio", self.see("groups=22298")[0])

    def test_groups_and_http(self):
        self.assertEqual(sorted(self.hub.snapshot()["groups"]), ["222", "22298"])
        server = Server(("127.0.0.1", 0), self.hub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with get(f"http://127.0.0.1:{server.server_port}/api/state?view=22298") as response:
                self.assertEqual([m["text"] for m in json.load(response)["messages"]], ["g22298"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
