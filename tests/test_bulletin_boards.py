"""Ponte e centrale, due programmi veri collegati da un finto modem KISS: nessuna radio."""
import socket
import threading
import time
import unittest
from unittest import mock

from lora_commander.drivers import bulletin as driver
from lora_commander.hub import Hub
from lora_commander.model import Node
from lora_commander.quakes import Feed, Quake
from lora_commander.rivers import River
from lora_commander.storage import Store

KEY = "chiave-di-prova-0123"


class Air:
    """Due modem sullo stesso canale: ciò che uno manda, l'altro lo sente. lose(n) decide se il pacchetto n si perde."""
    def __init__(self, lose=lambda n: False):
        self.server, self.socks, self.n, self.lose, self.said = socket.create_server(("127.0.0.1", 0)), [], 0, lose, []
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                sock = self.server.accept()[0]
            except OSError:
                return
            self.socks.append(sock)
            threading.Thread(target=self._relay, args=(sock,), daemon=True).start()

    def _relay(self, sock):
        rest = b""
        while True:
            try:
                data = sock.recv(4096)
            except OSError:
                return
            if not data:
                return
            *frames, rest = (rest + data).split(b"\xc0")
            for frame in filter(None, frames):
                self.n += 1
                self.said.append(frame)
                if not self.lose(self.n):
                    for other in self.socks:
                        if other is not sock:
                            other.sendall(b"\xc0" + frame + b"\xc0")

    def close(self):
        for s in (self.server, *self.socks):
            s.close()


def board(role, port=1, **options):
    return {"id": role, "driver": "bulletin", "options": {"role": role, "callsign": "N0PNT-1" if role == "bridge" else "N0CEN-1", "key": KEY, "port": port, "speed": 1_000_000, **options}}


def river(n, level, ts, first=3.0, second=5.0):
    return River(f"TOS0{n:07d}", "Arno", f"Ponte {n}", ts, level, first, second, None, 0.1, None, None)


class BoardsTest(unittest.TestCase):
    def wait(self, what, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if what():
                return
            time.sleep(.05)
        self.fail("tempo scaduto")

    def start(self, air, bridge={}, central={}):
        for p in (mock.patch.object(Feed, "get", lambda feed: feed.items), mock.patch.object(driver, "CHECK", 0.1)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(air.close)
        self.now = time.time() // 60 * 60
        self.central = Hub([board("central", air.port, **central)], Store(), first_delay=.1)
        self.bridge = Hub([board("bridge", air.port, **{"tx": True, **bridge}), {"id": "x", "driver": "simulator"}], Store(), first_delay=.1)
        self.bridge.rivers.items = [river(n, 1.0, self.now - 600) for n in range(120)]
        self.bridge.feed.items = [Quake(self.now - 900, 4.1, 8, "Empoli", 43.7, 10.9), Quake(self.now - 900, 2.0, 8, "Debole", 44.7, 10.9)]
        for hub in (self.central, self.bridge):
            hub.change_event("open", name="Piena", calls="N1OP N2OP")
        self.bridge.boards["x"].node(Node("x", "N1OP-9", last_seen=time.time(), lat=43.72, lon=10.89, internet=True))
        self.bridge.boards["x"].node(Node("x", "N7QRM-9", last_seen=time.time(), lat=43.72, lon=10.89, internet=True))
        for hub in (self.central, self.bridge):
            self.addCleanup(hub.stop)
        self.central.start()
        self.wait(lambda: self.central.boards["central"].status == "online")
        self.bridge.start()

    def state(self):
        return self.central.snapshot(internet=True, watch_rivers=True)

    def test_from_bridge_to_central(self):
        air = Air()
        self.start(air)
        c = self.central.central
        self.wait(lambda: len(c.rivers) == 120 and len(c.limits) == 120 and c.quakes)
        s = self.state()
        r = s["rivers"][0]
        self.assertEqual((r["level"], r["first"], r["ts"], r["via"], r["state"]), (1.0, 3.0, self.now - 600, "N0PNT-1", "below"))
        self.assertEqual([(n["node_id"], n["internet"], n["network"]) for n in s["nodes"]], [("N1OP-9", True, "ponte")])  # solo gli operatori dell'evento
        self.assertEqual([(q["mag"], q["place"], q["radio"]) for q in s["quakes"]], [(4.1, "Empoli", False)])
        self.assertEqual(s["event"]["levels"]["N1OP"], "ok")
        self.assertEqual((s["river_alarms"], s["river_feed"]["radio"]["bridge"]), ([], "N0PNT-1"))
        # una soglia superata: subito, senza aspettare i 15 minuti
        self.bridge.rivers.items = [river(0, 5.3, self.now), *self.bridge.rivers.items[1:]]
        self.wait(lambda: self.state()["river_alarms"])
        alarm = self.state()["river_alarms"][0]
        self.assertEqual((alarm["number"], alarm["level"], alarm["limit"]), (2, 5.3, 5.0))
        self.assertGreater(self.bridge.boards["bridge"].driver.next, time.time() + 800)

    def test_lost_packets_are_asked(self):
        air = Air(lambda n: n in (2, 4))
        self.start(air, central={"tx": True})
        c = self.central.central
        self.wait(lambda: len(c.rivers) == 120 and len(c.limits) == 120 and not c.missing())
        self.assertTrue(any(b"{{1R" in f for f in air.said))

    def test_real_time(self):
        air = Air(lambda n: n % 3 == 0)  # un pacchetto su tre si perde, e la centrale non può chiedere
        self.start(air)
        self.bridge.change_bulletins({"live": True})
        c = self.central.central
        self.wait(lambda: len(c.rivers) == 120 and len(c.limits) == 120 and c.operators)
        self.assertTrue(Hub([], self.bridge.store).bulletins_live)  # vale anche dopo un riavvio
        self.assertFalse(any(b"{{1R" in f for f in air.said))

    def test_trial_never_connects(self):
        air = Air()
        self.start(air, bridge={"tx": False})
        self.wait(lambda: self.bridge.boards["bridge"].driver.count)
        self.assertEqual((air.said, len(air.socks)), ([], 1))  # collegata c'è solo la centrale
        self.assertFalse(self.bridge.snapshot()["bulletins"]["boards"][0]["tx"])

    def test_operators_followed_by_the_bridge(self):
        hub = Hub([board("central")], Store())
        hub.change_event("open", name="X", calls="N1OP N2OP")
        now = time.time()
        with hub.lock:
            hub.event.added = hub.event.joined = {"N1OP": 0, "N2OP": 0}
        hub.link.lost, hub.link.ok = now - 7200, False
        c = hub.central
        def heard(call, ago, listed):
            c.operators[call] = {"ts": now - ago, "lat": 43.0, "lon": 11.0, "listed": now - listed}
            hub.boards["central"].node(Node("central", call, last_seen=now - ago, lat=43.0, lon=11.0, internet=True, network="ponte"))
        level = lambda: hub.snapshot()["event"]["levels"]["N1OP"]
        heard("N1OP-9", 600, 60)
        self.assertEqual(level(), "ok")
        heard("N1OP-9", 600, 60), hub.nodes.clear(), heard("N1OP-9", 6000, 60)
        self.assertEqual(level(), "alarm")  # il ponte si sente e lui tace: è un silenzio vero
        hub.nodes.clear(), heard("N1OP-9", 6000, 5000)
        self.assertEqual(level(), "unknown")  # tace il ponte

    def test_central_that_never_had_internet(self):
        hub = Hub([board("central")], Store())
        hub.central.rivers["TOS01004005"] = {"ts": 1000.0, "level": 5.1, "state": "second", "change1": None}
        with mock.patch.object(Feed, "get", lambda feed: feed.items):
            s = hub.snapshot(internet=True, watch_rivers=True)
        self.assertEqual([(r["name"], r["state"], r["lat"] is None) for r in s["rivers"]], [("TOS01004005", "second", False)])
        self.assertEqual([(a["number"], a["limit"]) for a in s["river_alarms"]], [(2, None)])

    def test_wrong_options(self):
        for bad in ({"role": "altro"}, {"key": "corta"}, {"callsign": ""}, {"speed": 1}):
            with self.assertRaises(ValueError):
                Hub([{**board("bridge"), "options": {**board("bridge")["options"], **bad}}], Store())


if __name__ == "__main__":
    unittest.main()
