import base64
import json
import re
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from lora_commander.drivers import DRIVERS, Driver, NotConnected
from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.server import Server
from lora_commander.storage import Store

SIM = [{"id": "a", "driver": "simulator", "options": {"interval": 0.01, "callsign": "N0CALL"}}]


AUTH = {"Authorization": "Basic " + base64.b64encode(b"lora:commander").decode()}


def get(url, headers=AUTH):
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers))


def wait_for(condition, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("condizione non raggiunta")


class Broken(Driver):
    attempts = 0

    def run(self, sink, stop):
        Broken.attempts += 1
        raise OSError("cavo staccato")


class StoreTest(unittest.TestCase):
    def test_opens_history_created_before_delivery_states(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "storico.db")
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, board_id TEXT, direction TEXT,"
                           " sender TEXT, recipient TEXT, text TEXT, ts REAL, rssi REAL, snr REAL)")
                db.execute("INSERT INTO messages (board_id, direction, sender, text, ts) VALUES ('a','tx','N0CALL','x',1)")
            db.close()
            for _ in range(2):
                store = Store(path)
                self.assertEqual([(m.text, m.status) for m in store.last()], [("x", None)])
                store.close()

    def test_old_message_is_not_matched(self):
        store = Store()
        store.add(Message("a", "tx", "N0CALL", "x", ts=1.0, radio_id="AB"))
        self.assertFalse(store.delivery("a", "AB", "delivered"))


class HubTest(unittest.TestCase):
    def make(self, boards):
        hub = Hub(boards, Store(), first_delay=0.01, max_delay=0.05)
        hub.start()
        self.addCleanup(hub.stop)
        return hub

    def test_receives_and_sends(self):
        hub = self.make(SIM)
        wait_for(lambda: hub.boards["a"].status == "online" and hub.snapshot()["nodes"] and hub.store.last())
        sent = hub.send("a", "  ciao  ")
        self.assertEqual((sent.sender, sent.text, sent.direction), ("N0CALL", "ciao", "tx"))

    def test_rejects_bad_text(self):
        hub = self.make(SIM)
        for board, text in (("x", "ciao"), ("a", "   "), ("a", "è" * 101)):
            with self.assertRaises(ValueError):
                hub.send(board, text)

    def test_broken_board_is_retried_and_does_not_stop_the_others(self):
        DRIVERS["broken"] = Broken
        self.addCleanup(DRIVERS.pop, "broken")
        hub = self.make(SIM + [{"id": "z", "driver": "broken"}])
        wait_for(lambda: Broken.attempts >= 3 and hub.boards["a"].status == "online")
        self.assertEqual(hub.boards["z"].error, "cavo staccato")
        with self.assertRaises((NotConnected, ValueError)):
            hub.send("z", "ciao")

    def test_bad_configuration(self):
        for boards in (SIM + SIM, [{"id": "a", "driver": "nessuno"}], [{"driver": "simulator"}]):
            with self.assertRaises(ValueError):
                Hub(boards, Store())

    def test_history_survives_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "m.db")
            store = Store(path)
            store.add(Message("a", "rx", "N0CALL", "uno", ts=1.0))
            store.close()
            store = Store(path)
            self.assertEqual([m.text for m in store.last()], ["uno"])
            store.close()


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.hub = Hub(SIM, Store())
        self.hub.start()
        self.server = Server(("127.0.0.1", 0), self.hub)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.addCleanup(self.hub.stop)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        wait_for(lambda: self.hub.boards["a"].status == "online")

    def post(self, body, content_type="application/json"):
        request = urllib.request.Request(self.url + "/api/send", data=body, headers={"Content-Type": content_type, **AUTH})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status
        except urllib.error.HTTPError as error:
            error.close()
            return error.code

    def test_page_and_state(self):
        with get(self.url + "/") as response:
            self.assertIn(b"LoRa-Commander", response.read())
        with get(self.url + "/api/state") as response:
            self.assertEqual(json.load(response)["boards"][0]["status"], "online")

    def test_login_is_required(self):
        wrong = {"Authorization": "Basic " + base64.b64encode(b"lora:sbagliata").decode()}
        for headers in ({}, wrong):
            for path in ("/", "/motore", "/style.css", "/texts.js", "/motore.js", "/map.js", "/api/state"):
                with self.assertRaises(urllib.error.HTTPError) as refused:
                    get(self.url + path, headers)
                refused.exception.close()
                self.assertEqual(refused.exception.code, 401, path)
            request = urllib.request.Request(self.url + "/api/send", data=b'{"board": "a", "text": "no"}',
                                             headers={"Content-Type": "application/json", **headers})
            with self.assertRaises(urllib.error.HTTPError) as refused:
                urllib.request.urlopen(request)
            refused.exception.close()
            self.assertEqual(refused.exception.code, 401)
        self.assertNotIn("no", [m.text for m in self.hub.store.last()])

    def test_login_can_be_disabled(self):
        server = Server(("127.0.0.1", 0), self.hub, login=None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with get(f"http://127.0.0.1:{server.server_port}/api/state", {}) as reply:
            self.assertEqual(reply.status, 200)

    def test_every_file_of_the_pages_is_served(self):
        for page in ("/", "/motore"):
            text = urllib.request.urlopen(urllib.request.Request(self.url + page, headers=AUTH)).read().decode()
            files = re.findall(r'(?:src|<link rel="stylesheet" href)="([^"]+)"', text)
            self.assertIn("style.css", files)
            for name in files:
                reply = urllib.request.urlopen(urllib.request.Request(f"{self.url}/{name}", headers=AUTH))
                self.assertIn("css" if name.endswith("css") else "javascript", reply.headers["Content-Type"])

    def test_send(self):
        self.assertEqual(self.post(b'{"board": "a", "text": "ciao"}'), 200)
        self.assertIn("ciao", [m.text for m in self.hub.store.last()])

    def test_send_rejects_bad_requests(self):
        self.assertEqual(self.post(b'{"board": "a", "text": "ciao"}', "text/plain"), 415)
        for body in (b"no", b"[]", b'{"board": "a"}', b'{"board": [], "text": "x"}'):
            self.assertEqual(self.post(body), 400, body)


if __name__ == "__main__":
    unittest.main()
