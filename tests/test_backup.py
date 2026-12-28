"""Copia su chiavetta: qui la parte senza privilegi; montaggio e udev si provano a mano con un disco finto."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from lora_commander import backup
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

    def test_state_without_stick(self):
        with mock.patch.object(backup, "STATE", self.work / "stato" / "copia.json"):
            self.assertIsNone(backup.state())
            with mock.patch.object(backup, "sticks", return_value=[]):
                self.assertEqual(backup.main("manca.db"), 0)
            self.assertEqual(backup.state(), {"time": None, "result": "missing", "message": "chiavetta non inserita"})
            with mock.patch.object(backup, "sticks", side_effect=backup.Failure("rotto")):
                self.assertEqual(backup.main("manca.db"), 0)
            self.assertEqual(backup.state()["result"], "error")


if __name__ == "__main__":
    unittest.main()
