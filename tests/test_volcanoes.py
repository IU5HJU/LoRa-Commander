"""Vulcani: il primo testo è un messaggio vero ricevuto da MeshCom; la tabella è nel formato vero dell'INGV (28/12/2026)."""
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.quakes import INTERNET, Feed
from lora_commander.storage import Store
from lora_commander.volcanoes import current, from_text, read_vona

from .test_hub import wait_for

ROME = ZoneInfo("Europe/Rome")
NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc).timestamp()
REAL = "VULCANI: STROMBOLI [ARANCIONE] 🟠 21/12/2026 20:22 ora ITA - Allerta Arancione - Attività vulcanica in aumento o cenere - INGV VONA"
ROW = ("<tr><td width='20%' bgcolor='#FFFFFF' align='center'>{}</td><td width='20%' align='center'>{}</td><td width='40%' align='center'>"
       "Aviation Color Code: {}</td><td align='center'><a target='_blank' href='../x.pdf'>DOWNLOAD PDF</a></td></tr>")
PAGE = ("<table border='1'><tr><td><font color='#FFFFFF'>VOLCANO<br/></font></td><td>DATE</td><td>DESCRIPTION</td><td>FILE TYPE</td></tr>"
        + ROW.format("STROMBOLI", "2026-12-21 19:22:46", "ORANGE") + ROW.format("STROMBOLI", "2026-12-21 08:47:44", "RED")
        + ROW.format("ETNA", "2026-11-11 09:36:19", "GREEN") + "</table>")


def read(text):
    return from_text("MeshCom", "N0CALL-1", text, NOW, ROME)


class TextTest(unittest.TestCase):
    def test_real_message(self):
        [n] = read(REAL)
        self.assertEqual((n.volcano, n.color, n.kind, n.ts, n.lat, n.time_known),
                         ("Stromboli", "orange", "aviation", datetime(2026, 12, 21, 19, 22, tzinfo=timezone.utc).timestamp(), 38.7912, True))

    def test_other_ways(self):
        for text, expected in (
                ("Protezione Civile: vulcano Etna, allerta gialla", [("Etna", "yellow", "civil")]),
                ("Vulcano Etna passa da giallo ad arancione", [("Etna", "orange", "")]),
                ("VONA ETNA Current Color Code: RED Previous Color Code: orange", [("Etna", "red", "aviation")]),
                ("VONA ETNA Previous Color Code: orange, Current Color Code: RED", [("Etna", "red", "aviation")]),
                ("VULCANI: VULCANO [GIALLO]", [("Vulcano", "yellow", "")]),
                ("VULCANI: ETNA [VERDE] STROMBOLI [ROSSO]", [("Etna", "green", ""), ("Stromboli", "red", "")]),
                ("VULCANI: SANTORINI [GIALLO]", [("Santorini", "yellow", "")])):
            self.assertEqual([(n.volcano, n.color, n.kind) for n in read(text)], expected, text)
        self.assertIsNone(read("VULCANI: SANTORINI [GIALLO]")[0].lat)
        self.assertTrue(read("ESERCITAZIONE vulcano Etna allerta rossa")[0].drill)

    def test_not_notices(self):
        for text in ("Bello il vulcano Etna col cielo rosso", "vulcano Etna allerta rossa?", "Etna allerta gialla", "Allerta meteo gialla sul vulcano Etna",
                     "Nessuna allerta rossa per il vulcano Etna", "vulcano allerta gialla", "Etna e Stromboli, vulcani in allerta gialla",
                     "TERREMOTO M 3.0 Etna - INGV", "METEO Pisa - Temp: 7"):
            self.assertEqual(read(text), [], text)


class CurrentTest(unittest.TestCase):
    def test_ingv_page(self):
        found = read_vona(PAGE)
        self.assertEqual([(n.volcano, n.color) for n in found], [("Stromboli", "orange"), ("Stromboli", "red"), ("Etna", "green")])
        for page in ("", "<html>manutenzione</html>"):
            with self.assertRaises(ValueError):
                read_vona(page)
        stromboli, etna = current(read(REAL), found)  # il messaggio radio e il VONA sono lo stesso avviso
        self.assertEqual([o["network"] for o in stromboli.origins], ["MeshCom", INTERNET])
        self.assertEqual((stromboli.color, etna.radio), ("orange", False))

    def test_kinds_and_drills_stay_apart(self):
        notices = read(REAL) + read("Protezione Civile: vulcano Stromboli allerta gialla") + read("ESERCITAZIONE VONA STROMBOLI [ROSSO]")
        self.assertEqual(sorted((n.kind, n.color, n.drill) for n in current(notices, [])),
                         [("aviation", "orange", False), ("aviation", "red", True), ("civil", "yellow", False)])

    def test_hub_restart_and_internet(self):
        now = time.time()
        day = datetime.fromtimestamp(now - 7200, timezone.utc)
        say = f"VULCANI: STROMBOLI [{{}}] {day:%d/%m/%Y %H:%M} UTC - INGV VONA"
        boards = [{"id": "a", "driver": "simulator", "options": {}, "network": "MeshCom"},
                  {"id": "b", "driver": "simulator", "options": {}, "network": "LoRa APRS"}]
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "v.db")
            store = Store(path)
            hub = Hub(boards, store)
            for board, station in (("a", "N0CALL-1"), ("a", "N0CALL-1"), ("b", "N1CALL")):
                hub.boards[board].message(Message(board, "rx", station, say.format("GIALLO"), ts=now))
            hub.boards["a"].message(Message("a", "tx", "N0CALL", say.format("ROSSO"), ts=now))  # scritto da noi: non è una fonte
            store.close()
            store = Store(path)
            hub = Hub(boards, store)
            hub.feed = Feed(lambda: [])
            newer = datetime.fromtimestamp(now - 60, timezone.utc)
            hub.vona = Feed(lambda: read_vona(ROW.format("STROMBOLI", f"{newer:%Y-%m-%d %H:%M:%S}", "RED")))
            [n] = hub.snapshot()["volcanoes"]
            self.assertEqual((n["color"], [o["network"] for o in n["origins"]]), ("yellow", ["MeshCom", "LoRa APRS"]))
            self.assertIsNone(hub.vona.time)  # senza mappa Internet non si scarica niente
            hub.snapshot(internet=True)
            wait_for(lambda: hub.vona.time)
            self.assertEqual([(n["color"], n["radio"]) for n in hub.snapshot(internet=True)["volcanoes"]], [("red", False)])
            self.assertEqual([n["color"] for n in hub.snapshot()["volcanoes"]], ["yellow"])
            store.close()


if __name__ == "__main__":
    unittest.main()
