"""tools/dmr-ricevi.c con le trasmissioni inventate di tools/hytera_prova.py."""
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).parent.parent / "tools"
sys.path.insert(0, str(TOOLS))
from hytera_prova import data_block, message, signal  # noqa: E402

SOURCE = TOOLS / "dmr-ricevi.c"


@unittest.skipUnless(shutil.which("gcc"), "serve gcc")
class ReceiveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.program = Path(cls.folder.name) / "dmr-ricevi"
        subprocess.run(["gcc", "-O2", "-ffast-math", "-Wall", "-Wextra", "-Werror", "-o", cls.program, SOURCE, "-lm"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def receive(self, bursts, noise=30.0):
        """bursts: i pacchetti di uno slot, None = perso. L'altro slot tace."""
        sent = [0] * 20
        for b in bursts:
            sent += (b or [0] * 144) + [0] * 144
        path = Path(self.folder.name) / "posizioni"
        path.unlink(missing_ok=True)
        run = subprocess.run([self.program, "-L", path], input=signal(sent + [0] * 400, noise, random.Random(1)), capture_output=True, timeout=60)
        self.assertGreater(len(run.stdout), 1000)
        return [line.split("\t")[2:7] for line in path.read_text().splitlines()] if path.exists() else [], run.stderr.decode()

    def test_position_repetition_and_no_gps(self):
        moving = [data_block(i, d) for i, d in enumerate(message(9001, b"A120000010127N4342.6600E01054.000010.090"))]
        lost = [None if i == 2 else b for i, b in enumerate(moving)]
        fixes, said = self.receive(lost)
        self.assertEqual((fixes, "Radio" in said), ([], False))  # manca un blocco: niente posizione
        again = [None if i == 3 else b for i, b in enumerate(moving)]
        fixes, said = self.receive(lost + again + moving)  # le due metà si completano, e la ripetizione non conta due volte
        self.assertEqual(fixes, [["00009001", "43.71100", "10.90000", "19", "90"]])
        fixes, said = self.receive([data_block(i, d) for i, d in enumerate(message(9002, b"V120000010127N4342.6600E01054.0000000000"))])
        self.assertEqual(fixes, [])
        self.assertRegex(said, r"Hytera LP; Radio: 9002; No valid position")
        fixes, said = self.receive([data_block(i, d) for i, d in enumerate(message(9003, b"A120000010127N4343.2000E01055.50000.0\0\0\0", 0xA002))])  # il rapporto standard
        self.assertEqual(fixes, [["00009003", "43.72000", "10.92500", "0", "0"]])


if __name__ == "__main__":
    unittest.main()
