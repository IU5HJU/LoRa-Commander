import json
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from lora_commander import airband
from lora_commander.hub import Hub
from lora_commander.model import Node
from lora_commander.storage import Store


def report(ago=600):
    return "METAR LIRQ " + datetime.fromtimestamp(time.time() - ago, timezone.utc).strftime("%d%H%MZ") + " 12004KT CAVOK 08/01 Q1018="


def vdl(kind, text=""):
    return json.dumps({"vdl2": {"freq": 136975000, "avlc": {"src": {"addr": "000001", "type": kind}, "acars": {"msg_text": text}}}})


class AirbandTest(unittest.TestCase):
    def test_parse(self):
        found, rest = airband.parse("vdl2", vdl("Aircraft") + "\nrotto\n" + vdl("Ground station", report()) + "\n{\"vdl2\"")
        self.assertEqual(([m[:2] for m in found], rest), ([(False, "136.975"), (True, "136.975")], "{\"vdl2\""))
        self.assertIn("LIRQ", found[1][2])
        block = "[#2 (F:131.725 L:-20/-46 E:0) ---\nMode : X Label : Q0 Id : {} Nak\n{}\n\n"
        found, rest = airband.parse("acars", block.format("0", "") + block.format("B", report()) + "[#2 (F:131.825 L:-20/-46 E:0) ---\nMode : 2 Label : SQ \n00XS\n\n" + block.format("1", ""))
        self.assertEqual([m[:2] for m in found], [(False, "131.725"), (True, "131.725"), (True, "131.825")])  # l'annuncio SQ viene da terra
        self.assertTrue(rest.startswith("[#2"))

    def listen(self, hub, script, choice=("136.975", "136.725")):
        with mock.patch.object(airband, "plugged", return_value=1), mock.patch.object(airband, "program", return_value="x"), \
                mock.patch.object(airband, "command", lambda system, output, channels: ["sh", "-c", script, "x", output]), mock.patch.object(airband, "MINUTES", (1,)):
            hub.airband.start(list(choice), 1)
            with self.assertRaisesRegex(ValueError, "già in corso"):
                hub.airband.start(list(choice), 1)
            limit = time.time() + 10
            while hub.airband.running and not hub.airband._state["metars"] and time.time() < limit:
                time.sleep(0.05)
            hub.airband.stop(10)
        self.assertFalse(hub.airband.running)
        return hub.airband.state()

    def test_listen(self):
        hub = Hub([], Store())
        text = vdl("Aircraft") + "\n" + vdl("Ground station", report()) + "\n" + vdl("Ground station", report()) + "\n"
        with mock.patch.object(hub, "_lend_dongle") as lend, mock.patch.object(hub, "_return_dongle") as back:
            hub.airband.pause, hub.airband.resume = lend, back
            state = self.listen(hub, f"cat > \"$1\" <<'X'\n{text}X\nsleep 60")
            self.assertEqual((lend.call_count, back.call_count), (1, 1))
        self.assertEqual((state["aircraft"], state["ground"], len(state["metars"]), state["error"]), (1, 2, 1, ""))
        self.assertEqual(state["channels"], {"136.725": [0, 0, 0], "136.975": [1, 2, 1]})
        found = hub.snapshot()
        self.assertEqual([(w["station"], w["network"], w["lat"] is not None, w["temp"]) for w in found["weather"]], [("LIRQ", airband.NETWORK, True, 8)])
        self.assertEqual(next(x["layers"] for x in found["sources"]["list"] if x["id"] == "metar"), ["weather", "field"])
        again = Hub([], hub.store)  # dopo un riavvio
        self.assertEqual([w["lat"] is not None for w in again.snapshot()["weather"]], [True])
        self.assertTrue(again.weather_map(False)["fields"]["temp"]["used"])
        again.change_sources(["field metar"])
        self.assertFalse(again.weather_map(False)["fields"]["temp"]["used"])
        self.assertFalse(again.snapshot()["weather"][0]["off"])  # la spunta della mappa meteo non toglie l'etichetta

    def test_atis_in_pieces(self):
        """Un messaggio lungo arriva più volte, sempre più completo: vale il più completo, e conta una volta."""
        hub = Hub([], Store())
        start = "/X.TI2/LIRQ ARR ATIS K\n" + time.strftime("%H%MZ", time.gmtime(time.time() - 600)) + "\nWIND 180/13KT\nT11 DP09\n"
        hub.airband._take([(True, "131.725", start), (True, "131.725", start + "QNH 1000HPA"), (True, "131.725", start), (False, "131.725", "Label : B9\n/LIRQ.TI2/024LIRQA"), (True, "131.725", "LOADSHEET")])
        state = hub.airband.state()
        self.assertEqual((state["ground"], state["weather"], state["asked"], [m[::2] for m in state["metars"]]), (4, 3, 1, [["LIRQ", "atis"]]))
        self.assertEqual([(w["source"], w["temp"], w["pressure"]) for w in hub.snapshot()["weather"]], [("atis", 11, 1000)])

    def test_failure_gives_dongle_back(self):
        hub = Hub([], Store())
        back = hub.airband.resume = mock.Mock()
        state = self.listen(hub, "echo 'No device' ; exit 1")
        self.assertIn("No device", state["error"])
        back.assert_called_once()

    def test_bad_requests(self):
        hub = Hub([], Store())
        with mock.patch.object(airband, "plugged", return_value=1), mock.patch.object(airband, "program", return_value=None):
            for choice, minutes in (("136.975", 5), (["137.000"], 5), ([["136.975"]], 5), ([], 5), (["136.975"], 7), (["136.975"], "5"), (None, 5), (["136.975"], 5)):
                with self.assertRaises(ValueError):
                    hub.airband.start(choice, minutes)
        self.assertFalse(hub.airband.running)

    def test_turns(self):
        listener = airband.Listener(mock.Mock(), mock.Mock(), mock.Mock())
        with mock.patch.object(airband, "plugged", return_value=1), mock.patch.object(airband, "program", return_value="x"), mock.patch.object(listener, "_listen") as listen:
            for channels in (["131.825", "131.725"], ["131.725", "136.975"]):
                listener.start(channels, 15)
                listener.thread.join(5)
            self.assertEqual([c.args for c in listen.call_args_list], [("acars", ["131.725", "131.825"], 900), ("vdl2", ["136.975"], 450), ("acars", ["131.725"], 450)])
            self.assertEqual([airband.command(s, "f", ["131.725"])[-1] for s in airband.SYSTEMS], ["131.725M", "131.725"])

    def test_dmr_pauses(self):
        hub = Hub([], Store())
        board = mock.Mock(id="dmr", status="offline", error="x")
        hub.boards = {"dmr": board}
        with mock.patch("lora_commander.hub.Tuner") as tuner:
            hub.airband._state["running"] = True
            hub._lend_dongle()
            self.assertEqual((tuner.call_count, board.status, board.error), (0, "online", ""))
            hub.airband._state["running"] = False
            hub._return_dongle()
            self.assertEqual(tuner.call_count, 1)

    def test_internet_stations(self):
        hub = Hub([{"id": "x", "driver": "simulator"}], Store())
        from lora_commander.model import Weather
        for i in range(3):
            hub.boards["x"].node(Node("x", f"N{i}CALL", last_seen=time.time(), lat=43.7 + i / 50, lon=11.0, internet=i == 2))
            hub.boards["x"].weather(Weather("x", f"N{i}CALL", "sensor", time.time(), temp=9.0, humidity=80.0, internet=i == 2))
        self.assertEqual([len(hub.weather_map(net)["fields"]["temp"]["used"]) for net in (False, True)], [2, 3])


if __name__ == "__main__":
    unittest.main()
