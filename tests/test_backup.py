"""Copia su chiavetta: qui la parte senza privilegi; montaggio e udev si provano a mano con un disco finto."""
import json
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from lora_commander import backup
from lora_commander.hub import Hub
from lora_commander.model import Message
from lora_commander.storage import Store

DAY = datetime(2026, 12, 28, 3, 15)


class BackupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.root = self.work / "usb"
        self.root.mkdir()
        self.folder = self.root / backup.FOLDER

    def names(self):
        return sorted(p.name for p in self.folder.glob("*.db*"))

    def test_copy_while_open(self):
        store = Store(str(self.work / "a b.db"))
        store.add(Message("a", "rx", "N1OP", "ciao", ts=1))
        backup.snapshot(self.work / "a b.db", self.work / "copia.db")
        store.add(Message("a", "rx", "N1OP", "dopo", ts=2))
        store.close()
        path = backup.store_copy(self.work / "copia.db", self.root, DAY)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT text FROM messages").fetchall(), [("ciao",)])
        self.assertTrue((self.folder / "LEGGIMI.txt").exists())
        self.assertRaises(sqlite3.Error, backup.snapshot, self.work / "manca.db", self.work / "x.db")

    def test_keeps_two_weeks_and_other_files(self):
        source = self.work / "s.db"
        source.write_bytes(b"x" * 100)
        self.folder.mkdir()
        (self.folder / "mio.db").write_bytes(b"")
        (self.folder / "lora-commander-2026-01-01-000000.db.parziale").write_bytes(b"")
        for i in range(16):
            backup.store_copy(source, self.root, DAY + timedelta(days=i))
        names = self.names()
        self.assertEqual((len(names), names[0], names[-1]), (15, "lora-commander-2026-12-30-031500.db", "mio.db"))

    def test_empty_archive_does_not_replace_the_good_one(self):
        good, empty = self.work / "g.db", self.work / "e.db"
        good.write_bytes(b"x" * 100)
        empty.write_bytes(b"x")
        for hour, source in enumerate((good, empty, empty)):
            backup.store_copy(source, self.root, DAY + timedelta(hours=hour))
        self.assertEqual(self.names(), ["lora-commander-2026-12-28-031500.db", "lora-commander-2026-12-28-051500.db"])

    def test_bad_or_full_stick_keeps_old_copies(self):
        source = self.work / "s.db"
        source.write_bytes(b"x")
        backup.store_copy(source, self.root, DAY)
        with mock.patch.object(backup, "_digest", side_effect=["a", "b"]), self.assertRaises(backup.Failure):
            backup.store_copy(source, self.root, DAY + timedelta(days=1))
        with mock.patch.object(backup.shutil, "disk_usage", return_value=mock.Mock(free=10)), self.assertRaises(backup.Failure):
            backup.store_copy(source, self.root, DAY + timedelta(days=1))
        self.assertEqual(self.names(), ["lora-commander-2026-12-28-031500.db"])

    def test_reports_of_all_events(self):
        database, config, books = self.work / "l.db", self.work / "config.json", self.work / "libri"
        boards = [{"id": "a", "driver": "simulator", "options": {"callsign": "N0ME-11"}}]
        config.write_text(json.dumps({"boards": boards}))
        books.mkdir()
        store = Store(str(database))
        hub = Hub(boards, store)
        for _ in range(2):  # stesso nome, stesso giorno: due file
            hub.change_event("open", name="Piena", calls="N1OP")
            hub.change_event("close", hub.events[0].id)
        store.close()
        before = database.read_bytes()
        backup.reports(database, books, config)
        found = sorted(books.glob("*.xlsx"))
        self.assertEqual([p.name[-8:] for p in found], ["-n1.xlsx", "-n2.xlsx"])
        self.assertEqual(database.read_bytes(), before)
        for _ in range(2):  # la seconda volta si riscrivono
            backup.store_books(books, self.root)
        self.assertEqual(sorted(p.name for p in (self.folder / backup.REPORTS).glob("*.xlsx")), [p.name for p in found])
        self.assertTrue(zipfile.is_zipfile(self.folder / backup.REPORTS / found[0].name))

    def test_stick_that_does_not_unmount_is_never_emptied(self):
        """Se lo smontaggio fallisce la chiavetta è ancora lì: la pulizia della cartella di lavoro non deve cancellarla."""
        places = []

        def run(*command):
            if command[0] == "mount":
                places.append(Path(command[-1]))
                (places[-1] / "foto.jpg").write_text("di altri")
            elif command[0] == "umount":
                raise backup.Failure("target is busy")
            return ""
        with closing(sqlite3.connect(self.work / "l.db")) as db:
            db.execute("CREATE TABLE prova (x)")
        stick = {"path": "/dev/finta", "fstype": "vfat", "uuid": "A"}
        with mock.patch.object(backup, "sticks", return_value=[stick]), mock.patch.object(backup, "_run", side_effect=run), mock.patch.object(backup, "reports"):
            result = backup.copy_all(self.work / "l.db", self.work / "manca.json", None, timezone.utc)
        self.assertEqual("error", result[0])
        self.assertTrue((places[0] / "foto.jpg").exists())
        self.assertTrue(list((places[0] / backup.FOLDER).glob("*.db")))
        shutil.rmtree(places[0])

    def test_broken_reports_do_not_stop_the_copy(self):
        Store(str(self.work / "l.db")).close()
        stick = {"path": "/dev/finta", "fstype": "vfat", "uuid": "U"}
        with mock.patch.object(backup, "sticks", return_value=[stick]), mock.patch.object(backup, "_run"), \
                mock.patch.object(backup, "store_copy") as written:
            result = backup.copy_all(self.work / "l.db", self.work / "manca.json", None, timezone.utc)
        self.assertEqual((result[0], result[2], written.call_count), ("ok", "U", 1))
        self.assertIn("registri Excel non aggiornati", result[1])

    def test_state_without_stick(self):
        with mock.patch.object(backup, "STATE", self.work / "stato" / "copia.json"):
            self.assertIsNone(backup.state())
            with mock.patch.object(backup, "sticks", return_value=[]):
                self.assertEqual(backup.main("manca.db", "manca.json"), 0)
            self.assertEqual(backup.state(), {"time": None, "result": "missing", "message": "chiavetta non inserita"})
            with mock.patch.object(backup, "sticks", side_effect=backup.Failure("rotto")):
                self.assertEqual(backup.main("manca.db", "manca.json"), 0)
            self.assertEqual(backup.state()["result"], "error")


if __name__ == "__main__":
    unittest.main()
