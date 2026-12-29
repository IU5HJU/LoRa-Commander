"""Messaggio a tutti gli operatori dell'evento, contro un nodo MeshCom finto su 127.0.0.1: niente parte via radio."""
import io
import json
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

from lora_commander import aprs, multisend
from lora_commander.events import Event
from lora_commander.filters import Filter
from lora_commander.drivers.aprs import AprsDriver
from lora_commander.drivers.base import Driver, NotConnected
from lora_commander.hub import Board, Hub
from lora_commander.model import Message, Node, Weather
from lora_commander.server import Server
from lora_commander.storage import Store

from .test_hub import AUTH, wait_for
from .test_meshcom import free_port


class MultiSendTest(unittest.TestCase):
    def setUp(self):
        self.node = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.node.bind(("127.0.0.1", 0))
        self.node.settimeout(3)
        self.addCleanup(self.node.close)
        self.port = free_port()
        self.hub = Hub([{"id": "m", "driver": "meshcom", "options": {
            "host": "127.0.0.1", "port": self.node.getsockname()[1], "listen": "127.0.0.1", "listen_port": self.port,
            "callsign": "N0ME-11"}}], Store())
        self.hub.clock.state = lambda: {"ok": True}
        self.multi = self.hub.multi
        self.multi.gap, self.multi.wait, self.multi.poll = 0, 0.3, 0.01
        self.hub.start()
        self.addCleanup(self.hub.stop)
        wait_for(lambda: self.hub.boards["m"].driver._link)
        self.hub.change_event("open", name="Prova", calls="N1OP N2OP N3OP N4OP")
        self.event = self.hub.event.id
        self.count = 0

    def start(self, *targets, text="ciao"):
        self.multi.start(self.event, text, {t: "m" for t in targets})

    def take(self, status=None):
        """Il nodo riceve un messaggio e, se richiesto, dà il codice e l'esito."""
        item = json.loads(self.node.recv(2048))
        if status is not None:
            self.count += 1
            code = f"{self.count:08X}"
            self.say(type="msgid", msg_id=code, dst=item["dst"], ref=item["ref"])
            if status >= 0:
                self.say(type="ack", msg_id=code, status=status, **{"from": item["dst"]})
        return item["dst"]

    def say(self, **item):
        self.node.sendto(json.dumps(item).encode(), ("127.0.0.1", self.port))

    def silent(self, seconds):
        self.node.settimeout(seconds)
        with self.assertRaises(socket.timeout):
            self.node.recv(2048)
        self.node.settimeout(3)

    def done(self):
        wait_for(lambda: self.multi.state() is None)

    def outcome(self, chosen=Filter()):
        [m] = self.hub.snapshot(chosen)["messages"]
        return {t["to"]: t["status"] for t in m["sending"]["targets"]}, [t["to"] for t in m["sending"]["targets"] if t["retry"]]

    def test_one_at_a_time_one_message_in_the_page(self):
        self.multi.wait = 60
        self.start("n1op-1", "N2OP-1", "N1OP-1")
        self.assertEqual(self.outcome()[0], {"N1OP-1": "sent", "N2OP-1": "queued"})
        self.assertEqual(self.take(), "N1OP-1")
        self.silent(0.2)  # il secondo aspetta la conferma del primo
        self.assertEqual(self.hub.snapshot()["sending"], {"id": 1, "total": 2, "left": 1, "stopping": False})
        with self.assertRaisesRegex(ValueError, "già un invio"):
            self.start("N3OP-1")
        [m] = self.hub.store.last()
        self.hub.boards["m"].delivery(m.radio_id, "delivered", "N1OP-1")
        self.assertEqual(self.take(2), "N2OP-1")
        self.done()
        wait_for(lambda: self.outcome() == ({"N1OP-1": "delivered", "N2OP-1": "delivered"}, []))
        self.assertEqual(self.outcome(Filter(view="event"))[0], {"N1OP-1": "delivered", "N2OP-1": "delivered"})
        self.assertEqual([(m.recipient, m.text) for m in self.hub.store.last()], [("N1OP-1", "ciao"), ("N2OP-1", "ciao")])
        with self.assertRaisesRegex(ValueError, "nessuno a cui ritentare"):
            self.multi.retry(1)

    def test_silence_does_not_block_the_next_and_retry_reaches_only_who_is_missing(self):
        self.start("N1OP-1", "N2OP-1", "N3OP-1")
        self.assertEqual([self.take(2), self.take(3), self.take(-1)], ["N1OP-1", "N2OP-1", "N3OP-1"])
        self.done()
        wait_for(lambda: self.outcome() == ({"N1OP-1": "delivered", "N2OP-1": "failed", "N3OP-1": "accepted"}, ["N2OP-1"]))
        self.multi.retry(1)  # N3OP-1 lo sta ancora ripetendo il nodo: non si raddoppia
        self.assertEqual(self.take(2), "N2OP-1")
        self.done()
        wait_for(lambda: self.outcome()[0]["N2OP-1"] == "delivered")
        self.silent(0.2)

    def test_no_more_than_three_waiting_for_an_answer(self):
        self.start("N1OP-1", "N2OP-1", "N3OP-1", "N4OP-1")
        for _ in range(3):
            self.take(0)
        self.silent(0.8)
        self.say(type="ack", msg_id="00000001", status=2, **{"from": "N1OP-1"})
        self.assertEqual(self.take(2), "N4OP-1")

    def test_stop_and_closed_event(self):
        self.multi.wait = 60
        self.start("N1OP-1", "N2OP-1")
        self.take()
        self.multi.stop(1)
        self.done()
        self.silent(0.2)
        [m] = self.hub.snapshot()["messages"]
        self.assertEqual((m["sending"]["note"], self.outcome()), ("fermato", ({"N1OP-1": "sent", "N2OP-1": "unsent"}, ["N2OP-1"])))
        with self.assertRaisesRegex(ValueError, "già finito"):
            self.multi.stop(1)
        self.multi.wait = 0.3
        self.multi.retry(1)
        self.assertEqual(self.take(2), "N2OP-1")
        self.done()
        self.multi.wait = 0.5
        self.start("N1OP-1", "N2OP-1", "N3OP-1")
        self.take()
        self.hub.change_event("remove", self.event, calls="N2OP")
        self.assertEqual(self.take(), "N3OP-1")  # chi è stato tolto non lo riceve
        self.done()
        self.start("N1OP-1", "N3OP-1")
        self.take()
        self.hub.change_event("close", self.event)
        self.done()
        self.silent(0.1)
        self.assertIn("l'evento è stato chiuso", self.hub.snapshot()["messages"][-1]["sending"]["note"])
        with self.assertRaisesRegex(ValueError, "non è più aperto"):
            self.multi.retry(1)
        steps = [(s["action"], s["calls"]) for s in self.hub.store.event_steps(self.event) if s["action"].startswith("send")]
        self.assertEqual(steps[:3], [("send", "N1OP-1 N2OP-1"), ("send_stop", "N2OP-1"), ("send_retry", "N2OP-1")])
        book = zipfile.ZipFile(io.BytesIO(self.hub.report(self.event)[1]))
        self.assertIn("Messaggio agli operatori fermato, non inviato a", book.read("xl/worksheets/sheet6.xml").decode())
        self.assertEqual(book.read("xl/worksheets/sheet3.xml").decode().count("invio agli operatori"), 5)

    def test_broken_link_and_restart(self):
        self.multi.wait = 0.5
        driver = self.hub.boards["m"].driver
        self.start("N1OP-1", "N2OP-1")
        self.take()
        link, driver._link = driver._link, None
        self.done()
        again = Hub([], self.hub.store)  # dopo un riavvio la fila non riparte da sola, ma si può ritentare
        for hub in (self.hub, again):
            [m] = hub.snapshot()["messages"]
            self.assertEqual((m["sending"]["note"], m["sending"]["active"], m["sending"]["targets"][1]["retry"]),
                             ("interrotto: scheda non collegata", False, True))
        with self.assertRaises(Exception):
            self.start("N1OP-1")
        self.assertEqual((self.hub.store.sendings([2]), self.multi.state()), ({}, None))  # niente è partito: niente resta
        driver._link = link

    def test_refused(self):
        for targets, text in (([], "x"), (["222"], "x"), (["*"], "x"), (["N9XX-1"], "x"), (["N1OP-1"], " "), (["N1OP-1"], "x" * 151), (["N1OP-123"], "x"), (["N1OP-1", "N1OP-2"], "x")):
            with self.assertRaises(ValueError):
                self.start(*targets, text=text)
        self.hub.change_event("add", self.event, calls="N0ME")
        with self.assertRaisesRegex(ValueError, "stessa scheda"):
            self.start("N0ME-11")
        with self.assertRaisesRegex(ValueError, "non è più aperto"):
            self.multi.start(self.event + 1, "x", {"N1OP-1": "m"})
        with self.assertRaisesRegex(ValueError, "scheda sconosciuta"):
            self.multi.start(self.event, "x", {"N1OP-1": "z"})
        self.silent(0.1)
        self.assertEqual((self.hub.snapshot()["messages"], self.multi.state()), ([], None))

    def test_recipients(self):
        event = Event("X", 0, ["N0ME", "N1OP", "N2OP", "N3OP", "N4OP", "N5OP", "N6OP"], devices={"N1OP": ["N1OP-1"], "N2OP": ["N2OP-9"], "N6OP": ["N6OP-9"]})
        heard = [{"id": c, "board": b, "ts": ts, "internet": net} for c, b, ts, net in (
            ("N0ME-11", "m", 9, False), ("N1OP-1", "m", 1, False), ("N1OP-2", "m", 5, False), ("N2OP-3", "m", 3, False), ("N2OP-4", "m", 4, True), ("N3OP-1", "m", 1, True),
            ("N5OP-1", "m", 5, False), ("N5OP-1", "v", 7, False), ("N5OP-2", "spenta", 9, False), ("N6OP-1", "m", 9, False), ("N6OP-9", "v", 2, False))]
        self.assertEqual([(r["call"], r["device"], r["board"], r["why"], len(r["devices"])) for r in multisend.recipients(event, heard, ["N0ME-11", ""], ["m", "v"])], [
            ("N0ME", "", "", "own", 0), ("N1OP", "N1OP-1", "m", "", 2), ("N2OP", "N2OP-3", "m", "other", 2), ("N3OP", "", "", "internet", 1), ("N4OP", "", "", "never", 0),
            ("N5OP", "N5OP-1", "v", "", 3),  # l'ultima rete dove si è sentito, se la scheda è collegata
            ("N6OP", "N6OP-9", "v", "", 2)])  # l'apparato scelto nell'evento decide la rete

    def test_a_weather_station_is_not_written_to(self):
        station = [{"id": "N1OP-3", "board": "v", "ts": 9, "internet": False, "weather": True}]
        phone = [{"id": "N1OP-9", "board": "v", "ts": 1, "internet": False, "weather": False}]
        def ask(heard, devices={}):
            [r] = multisend.recipients(Event("X", 0, ["N1OP"], devices=devices), heard, [], ["v"])
            return r["device"], r["why"]
        self.assertEqual(ask(station + phone), ("N1OP-9", ""))
        self.assertEqual(ask(station), ("", "weather"))
        self.assertEqual(ask(station + phone, {"N1OP": ["N1OP-3"]}), ("N1OP-3", ""))  # scelta a mano: decide chi usa il programma
        hub = Hub([{"id": "v", "driver": "aprs", "options": {"callsign": "N0ME-8", "tx": True}}, {"id": "m", "driver": "simulator"}], Store())
        hub.change_event("open", name="X", calls="N1OP N2OP")
        for board, call in (("v", "N1OP-3"), ("m", "N2OP-3")):
            hub.boards[board].node(Node(board, call, last_seen=time.time(), lat=1, lon=1))
            hub.boards[board].weather(Weather(board, call, "sensor", time.time(), temp=10.0))
        self.assertEqual([(r["device"], r["why"]) for r in hub.snapshot()["event"]["recipients"]], [("", "weather"), ("N2OP-3", "")])  # un nodo MeshCom con un sensore riceve

    def test_a_weather_station_is_not_a_contact(self):
        hub = Hub([{"id": "v", "driver": "aprs", "options": {"callsign": "N0ME-8"}}, {"id": "i", "driver": "aprs", "options": {"callsign": "N0ME-7", "source": "internet"}},
                   {"id": "m", "driver": "simulator"}], Store())
        hub.change_event("open", name="X", calls="N1OP N2OP")
        number, now = hub.event.id, time.time()
        def packet(board, call, info, ago=0):
            with mock.patch("lora_commander.drivers.aprs.time.time", return_value=now - ago):
                hub.boards[board].driver.handle(aprs.build_frame(call, "APZTST", [], info), hub.boards[board])
        wx, car = b"!4343.68N/01053.87E_090/005g010t050h50b10132", b"!4343.68N/01053.87E>auto"
        def see():
            s = hub.snapshot()
            return s["event"]["contacts"]["N1OP"], s["event"]["online"].get("N1OP"), s["event"]["levels"]["N1OP"], [n["node_id"] for n in s["nodes"] if n["operator"] and n["node_id"].startswith("N1OP")]
        packet("v", "N1OP-3", wx)
        packet("i", "N1OP-3", wx)
        self.assertEqual(see(), (None, None, "wait", []))
        self.assertEqual(hub.store.event_positions(number), [])
        self.assertTrue(hub.snapshot()["event"]["heard"]["N1OP"][0]["weather"])
        packet("v", "N1OP-9", car, 600)
        self.assertEqual(see(), (now - 600, None, "ok", ["N1OP-9"]))
        hub.boards["m"].node(Node("m", "N2OP-3", last_seen=now, lat=1, lon=1))  # un nodo MeshCom con un sensore è un apparato come gli altri
        hub.boards["m"].weather(Weather("m", "N2OP-3", "sensor", now, temp=10.0))
        self.assertEqual(hub.snapshot()["event"]["contacts"]["N2OP"], now)
        hub.change_event("device", number, calls="N1OP-3")  # scelta apposta: vale
        self.assertEqual(see(), (now, now, "ok", ["N1OP-3", "N1OP-3"]))

    def test_recipients_from_the_boards_that_transmit(self):
        self.hub.store.add(Message("m", "rx", "N1OP-2", "x", ts=50))
        self.hub.store.add(Message("altra", "rx", "N2OP-9", "x", ts=time.time()))
        self.hub.boards["m"].node(Node("m", "N1OP-1", last_seen=time.time(), lat=1, lon=1))
        [first, second, *_] = self.hub.snapshot()["event"]["recipients"]
        self.assertEqual((first["device"], first["board"], len(first["devices"]), second["why"]), ("N1OP-1", "m", 2, "never"))

    def second_board(self, limit=67):
        """Una radio APRS finta: tiene ciò che trasmetterebbe."""
        sent, driver = [], Driver("v", {})
        driver.max_text_bytes, driver.callsign = limit, "N0ME-8"
        def send_text(text, to, ref):
            if driver.broken:
                raise NotConnected("scheda non collegata")
            sent.append((to, ref))
            return "N0ME-8"
        driver.send_text, driver.broken = send_text, False
        self.hub.boards["v"] = Board(self.hub, "v", "APRS", driver)
        self.hub.boards["v"].online()
        return sent, driver

    def test_two_networks_together(self):
        self.multi.wait = 60  # ogni scheda aspetta solo le sue conferme
        sent, _ = self.second_board()
        self.multi.start(self.event, "ciao", {"N1OP-1": "m", "N2OP-9": "v", "N3OP-1": "m", "N4OP-9": "v"})
        self.assertEqual((self.take(), [to for to, _ in sent]), ("N1OP-1", ["N2OP-9"]))
        self.hub.boards["v"].delivery(sent[0][1], "delivered", "N2OP-9")
        wait_for(lambda: len(sent) == 2)
        self.silent(0.2)  # la conferma sull'altra rete non fa avanzare questa
        self.multi.stop(1)
        self.done()
        [m] = self.hub.snapshot()["messages"]
        self.assertEqual([(t["call"], t["board"], t["status"]) for t in m["sending"]["targets"]],
                         [("N1OP", "m", "sent"), ("N2OP", "v", "delivered"), ("N3OP", "m", "unsent"), ("N4OP", "v", "sent")])
        self.assertEqual({(x.recipient, x.board_id) for x in self.hub.store.last()}, {("N1OP-1", "m"), ("N2OP-9", "v"), ("N4OP-9", "v")})

    def test_the_shortest_limit_holds_for_everybody(self):
        sent, _ = self.second_board()
        with self.assertRaisesRegex(ValueError, "APRS il massimo è 67"):
            self.multi.start(self.event, "x" * 68, {"N1OP-1": "m", "N2OP-9": "v"})
        self.hub.boards["v"].driver.check_text = AprsDriver("v", {"callsign": "N0ME-8"}).check_text
        with self.assertRaisesRegex(ValueError, "non può contenere"):
            self.multi.start(self.event, "a|b", {"N1OP-1": "m", "N2OP-9": "v"})
        self.silent(0.1)  # non parte nemmeno dove starebbe
        self.assertEqual((sent, self.hub.snapshot()["messages"]), ([], []))
        with self.assertRaisesRegex(ValueError, "stessa scheda"):
            self.hub.change_event("add", self.event, calls="N0ME")
            self.multi.start(self.event, "x", {"N0ME-8": "m"})

    def test_a_broken_board_does_not_stop_the_other(self):
        sent, driver = self.second_board()
        driver.broken = True
        self.multi.start(self.event, "ciao", {"N1OP-1": "v", "N2OP-1": "m", "N3OP-1": "m"})
        self.assertEqual([self.take(2), self.take(2)], ["N2OP-1", "N3OP-1"])
        self.done()
        wait_for(lambda: self.outcome() == ({"N1OP-1": "unsent", "N2OP-1": "delivered", "N3OP-1": "delivered"}, ["N1OP-1"]))
        self.assertEqual(self.hub.snapshot()["messages"][0]["sending"]["note"], "APRS interrotto: scheda non collegata")
        self.multi.retry(1, {"N1OP-5": "m", "N2OP-1": "v"})  # per un'altra strada, con un altro apparato; chi l'ha già ricevuto non conta
        self.assertEqual(self.take(2), "N1OP-5")
        self.done()
        wait_for(lambda: self.outcome() == ({"N1OP-5": "delivered", "N2OP-1": "delivered", "N3OP-1": "delivered"}, []))
        self.assertEqual(sent, [])

    def test_sendings_made_before(self):
        """Un invio di quando la scheda era una sola."""
        store = Store()
        store._db.execute("DROP TABLE sendings")
        store._db.execute("CREATE TABLE sendings (id INTEGER PRIMARY KEY, event_id INTEGER, board_id TEXT, ts REAL, text TEXT, targets TEXT, note TEXT)")
        store._db.execute("ALTER TABLE sendings ADD COLUMN boards TEXT")
        store._db.execute("INSERT INTO sendings VALUES (1, 1, 'm', 0, 'x', '[\"N1OP-1\", \"N2OP-1\"]', '', NULL)")
        self.assertEqual(store.sendings([1])[1]["routes"], {"N1OP-1": "m", "N2OP-1": "m"})

    def test_http(self):
        server = Server(("127.0.0.1", 0), self.hub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def post(**data):
            request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/api/sending", json.dumps(data).encode(),
                                             {**AUTH, "Content-Type": "application/json"})
            try:
                return urllib.request.urlopen(request).status
            except urllib.error.HTTPError as exc:
                exc.close()
                return exc.code
        good = {"action": "start", "id": self.event, "text": "ciao", "targets": [{"to": "N1OP-1", "board": "m"}]}
        for bad in ({**good, "targets": "N1OP-1"}, {**good, "targets": [1]}, {**good, "targets": ["N1OP-1"]}, {**good, "targets": [{"to": "N1OP-1"}]}, {**good, "text": 5}, {**good, "id": None}, {**good, "action": "lock"}, {"action": "stop", "id": 5}, {}):
            self.assertEqual(post(**bad), 400)
        self.assertEqual(post(**good), 200)
        self.assertEqual(self.take(2), "N1OP-1")


if __name__ == "__main__":
    unittest.main()
