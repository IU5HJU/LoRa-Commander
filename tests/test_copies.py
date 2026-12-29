"""Lo stesso messaggio arrivato per più strade si vede una volta sola, con tutte le provenienze."""
import io
import sqlite3
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from lora_commander.filters import Filter
from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.storage import Store

NOW = time.time()


def rx(board="vhf", ts=0.0, internet=False, text="ok ricevuto", sender="N1OP-9", to="N0ME-8", **more):
    return Message(board, "rx", sender, text, recipient=to, ts=NOW + ts, internet=internet, **more)


def tx(ts=0.0):
    return Message("vhf", "tx", "N0ME-8", "prova", recipient="N1OP-9", ts=NOW + ts, radio_id="x")


class CopiesTest(unittest.TestCase):
    def shown(self, *messages):
        store = Store()
        for m in messages:
            store.add(m)
        return [(m["text"], [(p["board_id"], bool(p["internet"])) for p in m["paths"]]) for m in store.filtered(Filter(), ["N0ME-8"], 0)["messages"]]

    def test_radio_and_internet_are_one(self):
        both = [("ok ricevuto", [("vhf", False), ("net", True)])]
        self.assertEqual(self.shown(rx(), rx("net", 0.4, True)), both)
        self.assertEqual(self.shown(rx("net", 0, True), rx(ts=120, text="ok  ricevuto ")), both)  # prima la radio, comunque sia arrivato
        self.assertEqual(self.shown(rx(), rx("net", 1, True), rx("mesh", 2)), [("ok ricevuto", [("vhf", False), ("mesh", False), ("net", True)])])
        self.assertEqual(self.shown(rx("mesh", to=None), rx("mesh", 1, True, to="*")), [("ok ricevuto", [("mesh", False), ("mesh", True)])])

    def test_different_messages_stay(self):
        for other in (rx(ts=60), rx("net", 400, True), rx("net", 1, True, text="ok"), rx("net", 1, True, sender="N1OP-7"), rx("net", 1, True, to="N3OP")):
            self.assertEqual(len(self.shown(rx(), other)), 2, other)
        twice = self.shown(rx(), rx("net", 1, True), rx(ts=100), rx("net", 101, True))
        self.assertEqual([len(paths) for _, paths in twice], [2, 2])

    def test_our_own_coming_back(self):
        self.assertEqual(self.shown(tx(), rx("net", 228, True, "prova", "N0ME-8", "N1OP-9")), [("prova", [("vhf", False), ("net", True)])])

    def test_technical_messages(self):
        parm = "PARM.RX Avg 10m,TX Avg 10m"
        hidden = [rx(text=t, sender="N3RPT", to="N3RPT") for t in (parm, "UNIT.erlang,erlang", "EQNS.0,1,0", "BITS.11111111,Prova")]
        self.assertEqual(self.shown(*hidden), [])
        shown = (rx(text=parm), rx(text=parm, to=None), rx(text="UNITI. si parte", to="N3OP"), rx(text="parm. minuscolo", to="N3OP"))
        self.assertEqual(len(self.shown(*shown)), 4)  # diretti a noi, a tutti, testo normale
        store = Store()
        for m in hidden:
            store.add(m)
        self.assertEqual((len(store.last()), store.filtered(Filter(), ["N0ME-8"], 0)["hidden"]), (4, 0))

    def test_nothing_is_lost(self):
        hub = Hub([{"id": "vhf", "driver": "simulator"}, {"id": "net", "driver": "simulator"}], Store())
        hub.change_event("open", name="Piena", calls="N1OP")
        hub.boards["net"].message(rx("net", -20, True))
        hub.boards["vhf"].message(rx(ts=-18, rssi=-90.0, snr=5.0))
        event = hub.snapshot(Filter(view="event"))
        self.assertEqual((len(event["messages"]), event["messages"][0]["rssi"]), (1, -90.0))
        self.assertEqual((event["event"]["contacts"]["N1OP"], event["event"]["online"]["N1OP"]), (NOW - 18, NOW - 20))  # contano tutte e due
        self.assertEqual(len(hub.store.last()), 2)
        sheet = zipfile.ZipFile(io.BytesIO(hub.report(hub.event.id)[1])).read("xl/worksheets/sheet3.xml").decode()
        self.assertEqual(sheet.count("ok ricevuto"), 1)
        self.assertIn("vhf, net (Internet)", sheet)

    def test_already_in_the_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "l.db")
            store = Store(path)
            for m in (rx(ts=-9000), rx(), rx("net", 1, True), rx(ts=50, text="altro")):
                store.add(m)
            store.close()
            with sqlite3.connect(path) as db:
                db.execute("DROP INDEX messages_copy")
                db.execute("ALTER TABLE messages DROP COLUMN copy_of")
            db.close()
            store = Store(path)
            self.assertEqual([m.copy_of for m in store.last()], [None, None, 2, None])
            store.close()


if __name__ == "__main__":
    unittest.main()
