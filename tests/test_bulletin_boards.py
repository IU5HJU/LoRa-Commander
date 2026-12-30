"""Ponte e centrale, due programmi veri collegati da un finto modem KISS: nessuna radio."""
import random
import socket
import threading
import time
import unittest
from unittest import mock

from lora_commander.drivers import bulletin as driver
from lora_commander.hub import Board, Hub
from lora_commander.drivers.simulator import SimulatorDriver
from lora_commander.model import Message, Node, Weather
from lora_commander.quakes import Feed, Quake
from lora_commander.rivers import River
from lora_commander.storage import Store
from lora_commander.volcanoes import Notice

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
        chance = random.Random(3)
        air = Air(lambda n: chance.random() < 1 / 3)  # un pacchetto su tre si perde, e la centrale non può chiedere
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
        self.assertEqual([(r["name"], r["state"], r["lat"] is None) for r in s["rivers"]], [("Carrara", "second", False)])
        self.assertEqual([(a["number"], a["limit"]) for a in s["river_alarms"]], [(2, None)])

    def test_a_command_post_with_bulletins_only(self):
        """Tutto quello che il ponte sa arriva a un computer appena installato, che non ha altro."""
        air = Air()
        self.addCleanup(air.close)
        for p in (mock.patch.object(Feed, "get", lambda feed: feed.items), mock.patch.object(driver, "CHECK", 0.1)):
            p.start()
            self.addCleanup(p.stop)
        now = time.time()
        bridge = Hub([board("bridge", air.port, tx=True), {"id": "x", "driver": "simulator"}, {"id": "a", "driver": "simulator"}], Store(), first_delay=.1)
        central_store = Store()
        central = Hub([board("central", air.port)], central_store, first_delay=.1)
        for hub in (bridge, central):
            self.addCleanup(hub.stop)
        bridge.change_event("open", name="Piena dell'Arno", calls="N1OP N2OP-7 N3OP")
        code = "TOS01004005"
        bridge.rivers.items = [River(code, "Carrione", "Carrara", now - 600, 1.0, 1.8, 2.5, None, 0.1, None, None)]
        bridge.change_rivers("add", bridge.event.id, [code])
        bridge.change_point("add", bridge.event.id, None, {"kind": "closed", "name": "Ponte alla Navetta", "note": "c'è acqua", "lat": 43.7, "lon": 10.9})
        bridge.change_point("add", bridge.event.id, None, {"kind": "flood", "name": "Via Roma", "note": "", "lat": 43.71, "lon": 10.9})
        bridge.change_point("remove", bridge.event.id, bridge.store.event_points(bridge.event.id)[1].id, {})
        bridge.boards["x"].node(Node("x", "N1OP-9", last_seen=now - 60, lat=43.72, lon=10.89))
        bridge.boards["x"].node(Node("x", "N3OP-1", last_seen=now - 60))  # sentito, ma non si sa dov'è
        bridge.boards["x"].node(Node("x", "N7QRM-9", last_seen=now - 60, lat=43.72, lon=10.8))
        bridge.boards["x"].message(Message("x", "rx", "N2OP-7", "Argine a posto, perché l'acqua scende", "N0PNT-1", now - 50))
        bridge.boards["x"].message(Message("x", "rx", "N7QRM-9", "A1 Firenze-Roma: code causa incidente a Firenze Sud", None, now - 40))
        bridge.boards["x"].message(Message("x", "rx", "N7QRM-9", "Terremoto M 4.5 lat 43.70 lon 10.80 prof 8 km", None, now - 30))
        bridge.volcanoes.append(Notice(now - 3000, "Stromboli", "orange", "aviation", 38.79, 15.21, origins=[{"network": "MeshCom", "station": "N7QRM-9", "ts": now}]))
        bridge.boards["x"].weather(Weather("x", "N7QRM-9", "sensor", now - 20, temp=-3.5, wind=75.0, wind_dir=270.0))
        central.start()
        self.wait(lambda: central.boards["central"].status == "online")
        bridge.start()
        self.wait(lambda: len(central.central.points) == 2 and central.central.quakes and central.central.volcanoes and central.central.limits)
        s = central.snapshot()  # la mappa di zona: senza Internet è quella che si usa
        self.assertEqual({n["node_id"]: (n["bridge"], n["lat"] is None) for n in s["nodes"]}, {"N1OP-9": (True, False), "N3OP-1": (True, True)})
        self.assertEqual([(m["sender"], m["recipient"], m["text"], m["network"]) for m in s["messages"]], [("N2OP-7", "N0PNT-1", "Argine a posto, perche l'acqua scende", "ponte")])
        self.assertEqual([(r["road"], r["level"], r["lat"] is None, r["bridge"], r["radio"]) for r in s["roads"]], [("A1 Firenze-Roma", 2, False, True, False)])
        self.assertEqual([(q["mag"], q["depth"], q["bridge"]) for q in s["quakes"]], [(4.5, 8, True)])
        self.assertEqual([(v["volcano"], v["color"], v["kind"], v["bridge"]) for v in s["volcanoes"]], [("Stromboli", "orange", "aviation", True)])
        w = s["weather"][0]
        self.assertEqual((w["station"], w["temp"], w["wind"], w["wind_dir"], w["alert"]["level"], round(w["lat"], 3), w["network"]), ("N7QRM-9", -3.5, 75, 270, 2, 43.72, "dal ponte N0PNT-1"))
        self.assertEqual([(r["name"], r["river"], r["level"], r["second"]) for r in s["rivers"]], [("Carrara", "Carrione", 1.0, 2.5)])
        self.assertEqual([(p["name"], p["note"], p["kind"]) for p in s["bridge"]["points"]], [("Ponte alla Navetta", "c'e acqua", "closed")])
        # l'evento del ponte si apre anche qui con un tocco: operatori, apparati scelti e idrometri
        e = s["bridge"]["event"]
        self.assertEqual((e["name"], e["new_members"], e["new_rivers"], s["event"]), ("Piena dell'Arno", ["N1OP", "N2OP", "N3OP"], [code], None))
        central.follow_bridge()
        s = central.snapshot()
        self.assertEqual((s["event"]["name"], s["event"]["members"], s["event"]["devices"], s["event"]["rivers"]), ("Piena dell'Arno", ["N1OP", "N2OP", "N3OP"], {"N2OP": ["N2OP-7"]}, {code: "Carrione · Carrara"}))
        self.assertEqual((s["event"]["levels"], s["bridge"]["event"]["new_members"]), ({"N1OP": "ok", "N2OP": "ok", "N3OP": "ok"}, []))
        self.assertEqual([(q["km"], q["from_operators"]) for q in s["quake_alarms"]], [(8, True)])  # la distanza si conta dagli operatori
        # dopo un riavvio c'è ancora tutto, e i messaggi non raddoppiano
        self.wait(lambda: central_store.last_known("bollettini") and len(central_store.last_known("bollettini")["points"]) == 2 and central_store.last_known("bollettini")["volcanoes"])
        central.stop()
        again = Hub([board("central", air.port)], central_store).snapshot()
        for name in ("nodes", "weather", "roads", "quakes", "volcanoes", "rivers", "messages"):
            self.assertEqual(len(again[name]), len(s[name]), name)
        self.assertEqual(len(again["bridge"]["points"]), 1)

    def test_group_radios_reach_the_command_post(self):
        air = Air()
        self.addCleanup(air.close)
        for p in (mock.patch.object(Feed, "get", lambda feed: feed.items), mock.patch.object(driver, "CHECK", 0.1)):
            p.start()
            self.addCleanup(p.stop)
        now, store = time.time(), Store()
        store.save_settings({"dmr": {"on": False, "networks": [{"id": 1, "group": "GRUPPO 1", "kind": "civil", "frequency": 161.2345, "on": True, "priority": False, "radios": {"9001": "Alfa", "9002": "N1OP", "9003": "Bravo"}}]}})
        bridge = Hub([board("bridge", air.port, tx=True)], store, first_delay=.1)
        central = Hub([board("central", air.port)], Store(), first_delay=.1)
        for hub in (bridge, central):
            self.addCleanup(hub.stop)
        bridge.boards["dmr"] = Board(bridge, "dmr", "DMR", SimulatorDriver("dmr", {}))
        bridge.change_event("open", name="Piena", calls="N1OP DMR9001 DMR9003")
        for radio, lat, ago in (("9001", 43.70, 60), ("9002", 43.71, 60), ("9009", 43.72, 20000)):  # l'ultima tace da ore, ma si vede ancora
            bridge.boards["dmr"].node(Node("dmr", radio, last_seen=now - ago, lat=lat, lon=10.9))
        central.start()
        self.wait(lambda: central.boards["central"].status == "online")
        bridge._start_bulletins()  # solo questi: niente chiavette
        self.wait(lambda: len(central.central.radios) == 4 and central.central.event)
        central.follow_bridge()
        s = central.snapshot()
        self.assertEqual({n["node_id"]: (n["name"], n["bridge"], n["operator"]) for n in s["nodes"]}, {"DMR9001": ("GRUPPO 1 · 9001 Alfa", True, True), "N1OP-DMR9002": ("GRUPPO 1 · 9002 N1OP", True, True), "DMR9009": ("GRUPPO 1 · 9009", True, False)})
        self.assertEqual(s["event"]["levels"], {"N1OP": "ok", "DMR9001": "ok", "DMR9003": "wait"})
        self.assertEqual((s["dmr"]["names"]["DMR9001"], s["dmr"]["names"]["DMR9003"], s["dmr"]["groups"]["1"], s["event"]["heard"]), ("Alfa", "Bravo", "GRUPPO 1", {}))
        self.assertFalse(any(b"161" in f and b"2345" in f for f in air.said))  # la frequenza non parte mai
        bridge.change_bulletin_content(["dmr"])
        self.assertNotIn("dmr", bridge.bulletin_data())

    def test_a_tick_for_every_source(self):
        hub = Hub([board("central"), {"id": "x", "driver": "simulator", "name": "MeshCom"}], Store())
        c, now = hub.central, time.time()
        c.bridge, c.heard = "N0PNT-1", now
        c.rivers["TOS01004005"] = {"ts": now - 60, "level": 2.6, "state": "second", "change1": None}
        c.points[1, 1] = {"ts": now, "lat": 43.7, "lon": 10.9, "kind": "flood", "removed": False, "name": "Via Roma", "note": ""}
        c.quakes[1] = {"ts": now - 60, "lat": 43.7, "lon": 10.9, "mag": 3.0, "depth": 8, "place": "Empoli"}
        hub.boards["x"].node(Node("x", "N1OP-9", last_seen=now, lat=43.7, lon=10.9))
        hub.boards["x"].message(Message("x", "rx", "N1OP-9", "Terremoto M 3.0 lat 43.70 lon 10.90 prof 8 km", None, now - 30))
        hub.change_event("open", name="P", calls="N1OP")
        hub.rivers.items = [River("TOS01004005", "Carrione", "Carrara", now - 9000, 1.0, 1.8, 2.5, None, 0.1, None, None)]
        with mock.patch.object(Feed, "get", lambda feed: feed.items):
            def look(*off, internet=True):
                hub.change_sources(list(off))
                s = hub.snapshot(internet=internet)
                return s, [r["level"] for r in s["rivers"]], [[o["network"] for o in q["origins"]] for q in s["quakes"]], len(s["bridge"]["points"]), [n["off"] for n in s["nodes"]]
            self.assertEqual((look()[1], look()[3:]), ([2.6], (1, [False])))
            self.assertEqual([len(q) for q in look()[2]], [2])  # lo stesso terremoto da due fonti
            self.assertEqual(look("rivers net:cfr")[1], [2.6])
            self.assertEqual(look("rivers central")[1], [1.0])
            self.assertEqual(look("rivers central", internet=False)[1], [])  # la misura da Internet non va sulle mappe solo radio
            self.assertEqual(look("rivers central", "rivers net:cfr")[1], [])
            self.assertEqual([len(q) for q in look("quakes x")[2]], [1])
            self.assertEqual(look("quakes x", "quakes central")[2], [])
            self.assertEqual(look("points central")[3], 0)
            s = look("stations x", "rivers central", "rivers net:cfr")[0]
            self.assertEqual([n["off"] for n in s["nodes"]], [True])
            self.assertEqual((s["event"]["levels"], [a["level"] for a in s["river_alarms"]]), ({"N1OP": "ok"}, [2.6]))  # contatti e avvisi non dipendono dalle spunte
        self.assertEqual(Hub([board("central")], hub.store).sources_off, sorted(["stations x", "rivers central", "rivers net:cfr"]))
        for bad in ("x", ["altro x"], ["rivers"], [3], ["rivers " + "x" * 200]):
            with self.assertRaises(ValueError):
                hub.change_sources(bad)
        ids = {x["id"]: x["layers"] for x in s["sources"]["list"]}
        self.assertEqual((ids["net:cfr"], len(ids["central"]), "points" in ids["x"]), (["rivers"], 7, False))

    def test_what_the_bridge_sends(self):
        hub = Hub([board("bridge"), {"id": "x", "driver": "simulator"}], Store())
        hub.change_event("open", name="P", calls="N1OP")
        now = time.time()
        hub.boards["x"].node(Node("x", "N1OP-9", last_seen=now, lat=43.7, lon=10.9))
        hub.boards["x"].node(Node("x", "N7QRM-9", last_seen=now, lat=43.7, lon=10.9))
        with mock.patch.object(Feed, "get", lambda feed: feed.items):
            self.assertNotIn("stations", hub.bulletin_data())
            hub.change_bulletin_content(["operators"])
            data = hub.bulletin_data()
            self.assertEqual(("operators" in data, [s[0] for s in data["stations"]]), (False, ["N7QRM-9"]))
            found = {c["id"]: (c["on"], c["items"]) for c in hub.bulletin_content()["choices"]}
        self.assertEqual((found["operators"], found["stations"], found["event"]), ((False, 1), (True, 1), (True, 1)))
        self.assertEqual(Hub([board("bridge")], hub.store).bulletin_off, ["operators"])
        with self.assertRaises(ValueError):
            hub.change_bulletin_content(["frequenze"])

    def test_wrong_options(self):
        for bad in ({"role": "altro"}, {"key": "corta"}, {"callsign": ""}, {"speed": 1}):
            with self.assertRaises(ValueError):
                Hub([{**board("bridge"), "options": {**board("bridge")["options"], **bad}}], Store())


if __name__ == "__main__":
    unittest.main()
