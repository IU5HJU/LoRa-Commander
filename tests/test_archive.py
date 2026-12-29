"""Archivio a giorni: nessuna posizione si perde, e senza due copie uguali non si toglie niente."""
import json
import tempfile
import time
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from lora_commander import archive, backup, report
from lora_commander.hub import Hub
from lora_commander.storage import Store

ZONE = ZoneInfo("Europe/Rome")
BOARDS = [{"id": "a", "driver": "simulator", "options": {"callsign": "N0ME-11"}}]


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.usb = self.work / "usb"
        (self.usb / backup.FOLDER).mkdir(parents=True)
        self.days = self.work / archive.FOLDER
        self.store = Store(str(self.work / "l.db"))
        self.addCleanup(self.store.close)
        self.now = time.time()
        with mock.patch("lora_commander.hub.time.time", return_value=self.now - 20 * 86400):
            self.hub = Hub(BOARDS, self.store, archive=self.days)
            self.hub.change_event("open", name="Piena", calls="N1OP N2OP")
        self.event = self.hub.event
        with self.store._db:
            self.store._db.executemany("INSERT INTO event_positions (event_id, station, ts, lat, lon, network) VALUES (?, ?, ?, ?, ?, ?)",
                                       [(self.event.id, "N1OP-7", self.now - h * 3600 - 0.123456, 43.7 + h / 1e4, 10.9, "" if h % 2 else "MeshCom") for h in range(20 * 24)]
                                       + [(self.event.id, "N2OP-7", self.now - 15 * 86400, 43.0, 10.0, None)])
        self.all = self.hub.archive.positions(self.event, 0, self.now + 1)

    def active(self):
        return len(self.store.event_positions(self.event.id))

    def rotate(self):
        good, troubles = backup.store_archive(self.days, self.usb)
        return self.hub.archive.rotate(self.hub.events, good, self.now), troubles

    def test_moves_old_days_only_when_both_copies_agree(self):
        self.assertEqual(len(self.all), 481)
        written, removed = self.hub.archive.rotate(self.hub.events, {}, self.now)
        self.assertGreaterEqual(written, 12)
        self.assertEqual((removed, self.active()), (0, 481))  # non è ancora sulla chiavetta
        self.assertEqual(self.hub.archive.rotate(self.hub.events, {}, self.now), (0, 0))  # chiavetta assente: resta tutto
        (written, removed), troubles = self.rotate()
        self.assertEqual((written, troubles, self.active()), (0, [], 481 - removed))
        limit = datetime.fromtimestamp(self.now, ZONE).date() - timedelta(days=archive.ACTIVE)
        old = [p for p in self.store.event_positions(self.event.id) if datetime.fromtimestamp(p["ts"], ZONE).date() < limit]
        self.assertEqual([p["station"] for p in old], ["N2OP-7"])  # l'ultima posizione di ognuno resta
        self.assertEqual(self.hub.archive.positions(self.event, 0, self.now + 1), self.all)
        self.assertEqual(self.rotate()[0], (0, 0))

    def test_late_position_joins_its_day(self):
        self.hub.archive.rotate(self.hub.events, {}, self.now)
        self.rotate()
        with self.store._db:
            self.store._db.execute("INSERT INTO event_positions VALUES (?, 'N1OP-9', ?, 1, 2, NULL)", (self.event.id, self.now - 12 * 86400))
            self.store._db.execute("INSERT INTO event_positions VALUES (?, 'N1OP-9', ?, 1, 2, NULL)", (self.event.id, self.now))
        (written, removed), _ = self.rotate()
        self.assertEqual((written, removed), (1, 0))  # il file è cambiato: prima deve tornare sulla chiavetta
        self.assertEqual(self.rotate()[0], (0, 1))
        self.assertEqual(len(self.hub.archive.positions(self.event, 0, self.now + 1)), 483)

    def test_damaged_files(self):
        self.hub.archive.rotate(self.hub.events, {}, self.now)
        good, _ = backup.store_archive(self.days, self.usb)
        first, second = sorted(good)[1:3]
        stick = self.usb / backup.FOLDER / archive.FOLDER
        (stick / first).write_bytes(b"rotto")  # rovinato sulla chiavetta: si riscrive
        sound = (stick / second).read_bytes()
        (self.days / second).write_bytes(sound[:50])  # rovinato sulla SD: quello buono non si tocca
        fresh, troubles = backup.store_archive(self.days, self.usb)
        self.assertEqual((stick / first).read_bytes(), (self.days / first).read_bytes())
        self.assertEqual((stick / second).read_bytes(), sound)
        self.assertNotIn(second, fresh)
        self.assertEqual(len(troubles), 1)
        with self.assertRaises((OSError, EOFError)):
            self.hub.archive.rotate(self.hub.events, good, self.now)
        day = second[-17:-7]
        self.assertTrue(any(str(datetime.fromtimestamp(p["ts"], ZONE).date()) == day for p in self.store.event_positions(self.event.id)))

    def test_state_of_the_stick(self):
        state = self.work / "copia.json"
        with mock.patch.object(backup, "STATE", state):
            self.assertEqual(backup.copied(), {})
            for result, age, expected in (("ok", 60, {"x": "1"}), ("ok", 9000, {}), ("missing", 60, {}), ("error", 60, {})):
                state.write_text(json.dumps({"result": result, "time": time.time() - age, "archive": {"x": "1"}}))
                self.assertEqual(backup.copied(), expected)
            state.write_text(json.dumps({"result": "ok", "time": time.time()}))  # scritto dalla versione precedente
            self.assertEqual(backup.copied(), {})

    def test_reports(self):
        self.hub.archive.rotate(self.hub.events, {}, self.now)
        self.rotate()
        days = self.hub.event_days(self.event)
        count = lambda data: zipfile.ZipFile(__import__("io").BytesIO(data)).read("xl/worksheets/sheet4.xml").count(b"<row ") - 1
        self.assertEqual(count(self.hub.report(self.event.id)[1]), 481)
        self.assertEqual(sum(count(self.hub.report(self.event.id, d)[1]) for d in days), len([p for p in self.all if p["ts"] >= archive.bounds(days[0], ZONE)[0]]))
        self.assertTrue(self.hub.report(self.event.id, days[3])[0].endswith(f"giorno-{days[3]}.xlsx"))
        self.assertIsNone(self.hub.report(self.event.id, days[0] - timedelta(days=1)))
        with mock.patch.object(report, "MOST", 100):
            data = self.hub.report(self.event.id)[1]
        self.assertTrue(70 < count(data) <= 100)
        self.assertIn("Le posizioni sono troppe", zipfile.ZipFile(__import__("io").BytesIO(data)).read("xl/worksheets/sheet1.xml").decode())

    def test_registers_on_the_stick(self):
        config, shelf, present = self.work / "config.json", self.work / "libri", self.usb / backup.FOLDER / backup.REPORTS
        config.write_text(json.dumps({"boards": BOARDS}))
        backup.snapshot(self.work / "l.db", self.work / "copia.db")
        def books():
            backup.shutil.rmtree(shelf, ignore_errors=True)
            shelf.mkdir()
            backup.reports(self.work / "copia.db", shelf, config, self.days, present)
            backup.store_books(shelf, self.usb)
            return len(list(shelf.rglob("*.xlsx")))
        total = len(self.hub.event_days(self.event))
        self.assertEqual(books(), total + 1)
        self.assertLessEqual(books(), 3)  # solo il generale e le giornate non ancora definitive
        self.assertEqual(len(list(present.rglob("*.xlsx"))), total + 1)

    def test_day_with_clock_change(self):
        start, end = archive.bounds(date(2027, 3, 28), ZONE)
        self.assertEqual(end - start, 23 * 3600)


if __name__ == "__main__":
    unittest.main()
