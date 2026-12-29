"""Strade: i testi della prima prova sono messaggi veri ricevuti da MeshCom (27-28/12/2026)."""
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.quakes import Feed
from lora_commander.roads import from_text, joined, same
from lora_commander.storage import Store

ROME = ZoneInfo("Europe/Rome")
NOW = datetime(2026, 12, 27, 22, 51, tzinfo=timezone.utc).timestamp()  # 23:51 in Italia
A1 = "A1 Roma-Napoli: {} dalle {} tra Ceprano e Pontecorvo dir. Napoli."


def read(text, ts=NOW):
    return from_text("MeshCom", "N0CALL-2", text, ts, ROME)


class TextTest(unittest.TestCase):
    def test_real_messages(self):
        for text, road, event, level, stretch, direction, near in (
                (A1.format("code causa incidente", "23:49"), "A1 Roma-Napoli", "code causa incidente", 2, "tra Ceprano e Pontecorvo", "Napoli", "Ceprano e Pontecorvo"),
                ("SS10 Padana Inferiore: traffico rallentato causa incidente a Incrocio Bettola Di Sarmato.", "SS10 Padana Inferiore",
                 "traffico rallentato causa incidente", 1, "a Incrocio Bettola Di Sarmato", "", "Sarmato"),
                ("A26 Genova-Gravellona Toce: incidente dalle 14:32 tra Allacciamento A10 Genova-Ventimiglia e Masone dir. Gravellona Toce.",
                 "A26 Genova-Gravellona Toce", "incidente", 2, "tra Allacciamento A10 Genova-Ventimiglia e Masone", "Gravellona Toce", "Masone"),
                ("A4 Milano-Brescia: incidente dalle 15:35 tra Cormano e Sesto San Giovanni-Viale Zara dir. Brescia.", "A4 Milano-Brescia", "incidente", 2,
                 "tra Cormano e Sesto San Giovanni-Viale Zara", "Brescia", "Cormano e Sesto San Giovanni"),
                ("SS239 Di Campiglio: code causa incidente tra Incrocio S.Antonio Di Mavignola e Incrocio Pinzolo.", "SS239 Di Campiglio",
                 "code causa incidente", 2, "tra Incrocio S.Antonio Di Mavignola e Incrocio Pinzolo", "", "Pinzolo"),
                ("SS7QuaDir Lago Patria - SS7 Quater Via Domiziana-Ischitella Lido: traffico rallentato causa incidente a Incrocio Varcaturo dir. SS7 Quater Via",
                 "SS7QuaDir Lago Patria - SS7 Quater Via Domiziana-Ischitella Lido", "traffico rallentato causa incidente", 1, "a Incrocio Varcaturo", "SS7 Quater Via", "")):
            r = read(text)
            self.assertEqual((r.road, r.event, r.level, r.stretch, r.direction, r.near), (road, event, level, stretch, direction, near), text)
            self.assertEqual(r.lat is None, not near)

    def test_time_before_midnight(self):
        after = datetime(2026, 12, 27, 23, 5, tzinfo=timezone.utc).timestamp()  # 00:05
        self.assertEqual(read(A1.format("incidente", "23:49"), after).since, datetime(2026, 12, 27, 22, 49, tzinfo=timezone.utc).timestamp())
        self.assertIsNone(read("A1 Roma-Napoli: incidente dalle 29:70 a Ceprano.").since)

    def test_other_ways(self):
        for text, road, level, near in (("SP12 chiusa per frana a Vernio", "SP12", 3, "Vernio"), ("FI-PI-LI: riaperta a Empoli", "FI-PI-LI", 0, "Empoli"),
                                        ("Viabilità: SS64 Porrettana: neve, obbligo di catene a Vernio", "SS64 Porrettana", 2, "Vernio")):
            r = read(text)
            self.assertEqual((r.road, r.level, r.near), (road, level, near), text)
        self.assertTrue(read("ESERCITAZIONE: SP12: chiusa per frana a Vernio").drill)

    def test_not_roads(self):
        for text in ("Sono in coda sulla A1", "A1 chiusa?", "A1 Roma-Napoli tutto bene", "ciao a tutti da Pisa", "A 73 de IU5XX", "METEO Pisa - Temp: 7", "",
                     "T-Beam in funzione regolare", "E22 modulo a Pisa", "S2 rapporto 59"):
            self.assertIsNone(read(text), text)

    def test_updates(self):
        first, later = read(A1.format("incidente", "23:21"), NOW), read(A1.format("code causa incidente", "23:49"), NOW + 1700)
        self.assertTrue(same(first, later))
        one = joined(first, later)
        self.assertEqual((one.event, one.ts, one.first, len(one.origins)), ("code causa incidente", NOW + 1700, NOW, 1))
        self.assertFalse(same(first, read(A1.format("incidente", "23:21").replace("dir. Napoli", "dir. Firenze"))))  # l'altra carreggiata
        self.assertFalse(same(first, read(A1.format("incidente", "04:00"), NOW + 4 * 3600)))
        self.assertFalse(same(first, read("A1 Roma-Napoli: incidente dalle 23:21 tra Valmontone e Colleferro dir. Napoli.")))


class HubTest(unittest.TestCase):
    BOARDS = [{"id": "a", "name": "A", "driver": "simulator", "options": {}}]

    def hub(self, store):
        hub = Hub(self.BOARDS, store)
        hub.feed = hub.vona = hub.rivers = Feed(lambda: [])
        return hub

    def test_from_message_to_page(self):
        now = time.time()
        with tempfile.TemporaryDirectory() as folder:
            store = Store(str(Path(folder) / "s.db"))
            hub = self.hub(store)
            say = lambda text, ago, **k: hub.boards["a"].message(Message("a", "rx", "N0CALL-2", text, ts=now - ago, **k))
            say("SP12: chiusa per frana a Vernio", 5 * 3600)
            say("A11 Firenze-Pisa: incidente tra Lucca e Altopascio dir. Firenze.", 1200)
            say("A11 Firenze-Pisa: code causa incidente tra Lucca e Altopascio dir. Firenze.", 60)
            say("SS1 Via Aurelia: incidente a Cecina.", 60, internet=True)
            self.assertEqual([(r["road"], r["level"], r["current"], r["radio"]) for r in hub.snapshot()["roads"]],
                             [("A11 Firenze-Pisa", 2, True, True), ("SP12", 3, False, True)])
            self.assertEqual(len(hub.snapshot(internet=True)["roads"]), 3)
            self.assertEqual(hub.snapshot()["roads"][0]["event"], "code causa incidente")
            self.assertEqual(len(self.hub(store).snapshot(internet=True)["roads"]), 3)  # dopo un riavvio
            with store._lock, store._db:
                store._db.execute("DELETE FROM roads")
            again = self.hub(store).snapshot(internet=True)["roads"]  # ricavati dai messaggi già in archivio
            self.assertEqual(sorted((r["road"], r["radio"]) for r in again), [("A11 Firenze-Pisa", True), ("SP12", True), ("SS1 Via Aurelia", False)])
            store.close()


if __name__ == "__main__":
    unittest.main()
