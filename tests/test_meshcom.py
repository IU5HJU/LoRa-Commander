"""Prove del driver MeshCom contro un nodo finto su 127.0.0.1 (formato preso dal firmware, non da un nodo vero)."""
import json
import time
import socket
import unittest
from unittest import mock

from lora_commander.hub import Hub
from lora_commander.model import Node
from lora_commander.storage import Store

from .test_hub import wait_for


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class MeshComTest(unittest.TestCase):
    def setUp(self):
        self.node = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.node.bind(("127.0.0.1", 0))
        self.node.settimeout(3)
        self.addCleanup(self.node.close)
        self.port = free_port()
        self.hub = Hub([{"id": "m", "driver": "meshcom", "options": {
            "host": "127.0.0.1", "port": self.node.getsockname()[1],
            "listen": "127.0.0.1", "listen_port": self.port}}], Store())
        self.hub.start()
        self.addCleanup(self.hub.stop)
        wait_for(lambda: self.hub.boards["m"].driver._link)

    def from_node(self, **item):
        self.node.sendto(json.dumps(item).encode(), ("127.0.0.1", self.port))

    def texts(self):
        return [(m.direction, m.sender, m.recipient, m.text) for m in self.hub.store.last()]

    def test_position_and_direct_message(self):
        self.assertEqual(self.hub.boards["m"].status, "connecting")
        self.from_node(src_type="lora", type="pos", src="N0CALL-1", msg="", lat=43.7, lat_dir="N", long=10.9,
                       long_dir="E", batt=80, rssi=-90, snr=5)
        self.from_node(src_type="lora", type="msg", src="N0CALL-1,N0CALL-9", dst="N0CALL-2", msg="ciao{123",
                       rssi=-100, snr=1)
        wait_for(self.texts)
        self.assertEqual(self.texts(), [("rx", "N0CALL-1", "N0CALL-2", "ciao")])
        node = self.hub.snapshot()["nodes"][0]
        self.assertEqual((node["lat"], node["lon"], node["battery"], node["rssi"]), (43.7, 10.9, 80, -90))
        self.assertEqual(self.hub.boards["m"].status, "online")

    def test_gateway_data_is_from_the_internet(self):
        place = dict(type="pos", msg="", lat=43.7, lat_dir="N", long=10.9, long_dir="E", batt=0, rssi=0, snr=0)
        self.hub.change_event("open", name="X", calls="N1OP N2OP")
        self.from_node(src_type="udp", src="N1OP-1", **place)  # dal server MeshCom, con il gateway acceso
        self.from_node(src_type="udp", src="N9XX-1", **place)
        self.from_node(src_type="lora", src="N2OP-1", **place)
        self.from_node(src_type="udp", src="N2OP-1", **place)
        self.from_node(src_type="udp", type="msg", src="N1OP-1", dst="*", msg="METEO Prova - Temp: 7C Umid: 91%")
        wait_for(self.texts)

        def nodes(hub, **options):
            return sorted((n["node_id"], n["internet"]) for n in hub.snapshot(**options)["nodes"])
        both = [("N1OP-1", True), ("N2OP-1", False), ("N2OP-1", True)]
        self.assertEqual(nodes(self.hub, internet=True), [*both, ("N9XX-1", True)])
        s = self.hub.snapshot()
        self.assertEqual(nodes(self.hub), both)  # gli operatori servono al pannello, gli altri no
        self.assertEqual((s["weather"], s["event"]["contacts"]["N1OP"], s["event"]["levels"]["N1OP"], s["messages"][0]["internet"]), ([], None, "ok", 1))
        self.assertTrue(s["event"]["online"]["N1OP"])
        [w] = self.hub.snapshot(internet=True)["weather"]
        self.assertEqual((w["internet"], w["network"]), (True, "MeshCom (Internet)"))
        self.assertEqual({(p["station"], p["network"]) for p in self.hub.store.event_positions(self.hub.event.id)} - {("N2OP-1", "MeshCom (Internet)")},
                         {("N1OP-1", "MeshCom (Internet)"), ("N2OP-1", "MeshCom")})
        again = Hub([{"id": "m", "driver": "meshcom", "options": {"host": "127.0.0.1"}}], self.hub.store)
        self.assertEqual(nodes(again), both)  # la provenienza resta anche dopo un riavvio
        self.assertEqual(set(again.located), {"N2OP-1"})

    def test_own_position_is_marked(self):
        self.from_node(src_type="node", type="pos", src="N0CALL-7", msg="", lat=43.7, lat_dir="N", long=10.9,
                       long_dir="W", batt=0, rssi=0, snr=0)
        wait_for(lambda: self.hub.snapshot()["nodes"])
        node = self.hub.snapshot()["nodes"][0]
        self.assertEqual((node["own"], node["lon"], node["rssi"]), (True, -10.9, None))

    def test_send_and_no_duplicate_from_echo(self):
        self.hub.send("m", "prova è")
        sent = json.loads(self.node.recv(2048))
        self.assertRegex(sent.pop("ref"), r"^[0-9a-f]{8}$")
        self.assertEqual(sent, {"type": "msg", "dst": "*", "msg": "prova è"})
        self.from_node(src_type="node", type="msg", src="N0CALL-7", dst="*", msg="prova è", rssi=0, snr=0)
        self.from_node(src_type="node", type="msg", src="N0CALL-7", dst="222", msg="dal telefono", rssi=0, snr=0)
        wait_for(lambda: len(self.texts()) == 2)
        self.assertEqual([t[3] for t in self.texts()], ["prova è", "dal telefono"])
        self.assertEqual(self.texts()[1][:3], ("tx", "N0CALL-7", "222"))

    def test_ignores_acks_garbage_and_other_addresses(self):
        self.node.sendto(b"non json", ("127.0.0.1", self.port))
        self.node.sendto(b"[1]", ("127.0.0.1", self.port))
        self.from_node(src_type="lora", type="msg", src="N0CALL-1", dst="N0CALL-2", msg="N0CALL-2 :ack123")
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as stranger:
            stranger.bind(("127.0.0.2", 0))
            stranger.sendto(b'{"type":"msg","src":"X","dst":"*","msg":"intruso"}', ("127.0.0.1", self.port))
        self.from_node(src_type="lora", type="msg", src="N0CALL-1", dst="*", msg="buono")
        wait_for(self.texts)
        self.assertEqual([t[3] for t in self.texts()], ["buono"])

    def state(self):
        m = self.hub.snapshot()["messages"][-1]
        return m["status"], m["status_by"]

    def test_delivery_states(self):
        self.hub.send("m", "ciao", "N0CALL-1")
        ref = json.loads(self.node.recv(2048))["ref"]
        self.assertEqual(self.state(), (None, None))
        self.from_node(type="ack", msg_id="FFFFFFFF", status=2)  # di un altro messaggio
        self.from_node(type="msgid", msg_id="91A435F4", dst="N0CALL-1", ref=ref)
        wait_for(lambda: self.state() == ("accepted", None))
        for status, by, expected in ((0, "N0CALL-9", "heard"), (3, "N0CALL-1", "failed"), (2, "N0CALL-1", "delivered")):
            self.from_node(type="ack", msg_id="91a435f4", status=status, **{"from": by}, via="lora")
            wait_for(lambda: self.state() == (expected, by))
        self.from_node(type="ack", msg_id="91A435F4", status=0, **{"from": "N0CALL-8"})  # non torna indietro
        self.from_node(type="ack", msg_id="91A435F4", status=9)
        self.from_node(src_type="lora", type="msg", src="N0CALL-1", dst="*", msg="fine")
        wait_for(lambda: self.texts()[-1][3] == "fine")
        first = self.hub.snapshot()["messages"][0]
        self.assertEqual((first["status"], first["status_by"]), ("delivered", "N0CALL-1"))

    def test_delivery_is_a_contact(self):
        self.hub.change_event("open", name="X", calls="N1OP N2OP")
        self.hub.event.joined = self.hub.event.added = {c: time.time() - 9000 for c in ("N1OP", "N2OP")}

        def send(to, code, *acks):
            self.hub.send("m", "ciao", to)
            ref = json.loads(self.node.recv(2048))["ref"]
            self.from_node(type="msgid", msg_id=code, dst=to, ref=ref)
            wait_for(lambda: self.state() == ("accepted", None))
            for status, by, via in acks:
                self.from_node(type="ack", msg_id=code, status=status, **{"from": by}, via=via)
                wait_for(lambda: self.state()[1] == by)
            return self.hub.snapshot()["event"]
        e = send("N1OP-1", "000000A1", (0, "N9XX-1", "lora"))  # ripetuto da un altro: non è lui
        self.assertEqual((e["levels"], e["confirmed"]), ({"N1OP": "alarm", "N2OP": "alarm"}, {}))
        e = send("N1OP-1", "000000A2", (3, "N1OP-1", "lora"))  # nessuna conferma: il nominativo c'è, ma non ha risposto
        self.assertEqual(e["levels"]["N1OP"], "alarm")
        e = send("N1OP-1", "000000A3", (2, "N1OP-1", "lora"))
        self.assertEqual((e["levels"], list(e["confirmed"]), e["online"]), ({"N1OP": "ok", "N2OP": "alarm"}, ["N1OP"], {}))
        self.assertAlmostEqual(e["contacts"]["N1OP"], time.time(), delta=5)
        self.hub.boards["m"].node(Node("m", "N1OP-1", last_seen=time.time() - 3600, lat=43.7, lon=10.9))
        self.hub.boards["m"].node(Node("m", "N1OP-2", last_seen=time.time() - 3600, lat=43.7, lon=10.9))
        nodes = {n["node_id"]: n for n in self.hub.snapshot()["nodes"]}  # sulla mappa: vale per l'apparato che ha risposto, senza ringiovanire la posizione
        self.assertAlmostEqual(nodes["N1OP-1"]["confirmed"], time.time(), delta=5)
        self.assertEqual((nodes["N1OP-2"]["confirmed"], round(time.time() - nodes["N1OP-1"]["last_seen"], -1)), (None, 3600))
        e = send("N2OP-1", "000000A4", (2, "N2OP-1", "udp"))  # arrivata da Internet: si dice
        self.assertEqual((e["levels"]["N2OP"], e["contacts"]["N2OP"], list(e["online"])), ("ok", None, ["N2OP"]))
        self.hub.store._db.execute("UPDATE messages SET status_ts = status_ts - 2880")  # conta quando è arrivata
        self.assertEqual(self.hub.snapshot()["event"]["levels"]["N1OP"], "warn")
        self.hub.change_event("device", self.hub.event.id, calls="N1OP-9")  # si segue un altro apparato: non vale
        self.assertEqual(self.hub.snapshot()["event"]["confirmed"], {"N2OP": self.hub.snapshot()["event"]["confirmed"]["N2OP"]})

    def test_delivery_of_a_message_written_on_the_node(self):
        self.from_node(src_type="node", type="msg", src="N0CALL-7", dst="N0CALL-1", msg="dal nodo", msg_id="0001A3F2")
        self.from_node(type="ack", msg_id="0001A3F2", status=3, **{"from": "N0CALL-1"})
        wait_for(lambda: self.texts() and self.state() == ("failed", "N0CALL-1"))

    def test_time_beacons_are_hidden(self):
        self.from_node(src_type="lora", type="msg", src="N0CALL-3", dst="*", msg="{CET}2026-12-27 21:20:34")
        self.from_node(src_type="lora", type="msg", src="N0CALL-1", dst="*", msg="vero")
        wait_for(self.texts)
        self.assertEqual([t[3] for t in self.texts()], ["vero"])
        with mock.patch.object(self.hub.clock, "network_time") as heard:
            self.from_node(src_type="lora", type="msg", src="N0CALL-3", dst="*", msg="{CET}2026-12-27 21:20:34")
            self.from_node(src_type="lora", type="msg", src="N0CALL-3", dst="*", msg="{CET}<")
            self.from_node(src_type="lora", type="msg", src="N0CALL-1", dst="*", msg="dopo")
            wait_for(lambda: len(self.texts()) == 2)
        heard.assert_called_once_with(1798406434.0)  # ora UTC
        self.assertEqual(len(self.hub.snapshot()["nodes"]), 2)  # la stazione però è stata sentita

    def test_telemetry(self):
        zeros = {"temp1": 0, "temp2": 0, "hum": 0, "qfe": 0, "pressure_alt": 0, "gas": 0, "co2": 0}
        self.from_node(src_type="lora", type="tele", src="N0CALL-1,N0CALL-9", batt=89, **zeros)
        self.from_node(src_type="lora", type="tele", src="N0CALL-2", batt=80, **{**zeros, "temp1": 7.5, "hum": 80})
        wait_for(lambda: self.hub.snapshot()["weather"])
        self.assertEqual([(w["station"], w["temp"], w["source"]) for w in self.hub.snapshot()["weather"]],
                         [("N0CALL-2", 7.5, "sensor")])

    def test_longest_text_still_fits(self):
        self.hub.send("m", "x" * 150, "N0CALL-12")
        self.assertIn("ref", json.loads(self.node.recv(2048)))

    def test_rejects_bad_destination_and_oversize(self):
        with self.assertRaises(ValueError):
            self.hub.send("m", "ciao", "DESTINATARIO-LUNGO")
        with self.assertRaises(ValueError):
            self.hub.send("m", '"' * 150)


if __name__ == "__main__":
    unittest.main()
