"""tools/dmr-ricevi.c con una trasmissione Hytera costruita qui: radio e posizione inventate."""
import cmath
import math
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).parent.parent / "tools/dmr-ricevi.c"
RATE, PER_SYMBOL = 240000, 50


def table(name):
    text = SOURCE.read_text()
    return [int(x) for x in re.findall(r"-?\d+", text[text.index(name):].split("=", 1)[1].split("};")[0])]


def bits(data, count=8):
    return [b >> i & 1 for b in data for i in range(count - 1, -1, -1)]


def symbols(pairs):
    return [{(0, 1): 3, (0, 0): 1, (1, 0): -1, (1, 1): -3}[p] for p in zip(pairs[::2], pairs[1::2])]


def burst(serial, data):
    body, head, crc = bits(data), bits([serial], 7), 0
    for b in body + head:
        crc = ((crc << 1) ^ (0x59 if (crc >> 8 & 1) ^ b else 0)) & 0x1FF
    stream, x, y, order = head + bits([crc], 9) + body + [0, 0, 0], table("staticX["), table("staticY["), table("interleave[")
    points, state = [], 0
    for i in range(0, 147, 3):
        value = stream[i] * 4 + stream[i + 1] * 2 + stream[i + 2]
        points += [x[state * 8 + value], y[state * 8 + value]]
        state = value
    sent, golay = [points[i] for i in order], table("golay[")
    kind = [0] * 20
    for q, b in enumerate(bits([0x18])):  # codice colore 1, dati a 3/4
        kind = [k ^ (b & golay[q * 20 + j]) for j, k in enumerate(kind)]
    kind, sync = symbols(kind), symbols(bits(bytes.fromhex("DFF57D75DF5D")))
    return [1] * 12 + sent[:49] + kind[:5] + sync + kind[5:] + sent[49:]


def message(radio, gps):
    body = bytes([0, 0, 0, 1, 12]) + radio.to_bytes(3, "big") + b"\xff" * 8 + gps
    frame = b"\xc0\x03" + len(body).to_bytes(2, "big") + body
    data = bytes.fromhex("0058015F5F08") + frame + bytes([(~sum(frame) & 0xFF) + 0x33 & 0xFF, 3])
    return [data.ljust(80, b"\0")[i:i + 16] for i in range(0, 80, 16)]


def signal(sent, noise, rng):
    """Da simboli a campioni della chiavetta: il canale è 50 kHz sotto il centro."""
    shape, a = [], .2
    for i in range(-250, 251):
        t = i / PER_SYMBOL
        if i == 0:
            shape.append(1 - a + 4 * a / math.pi)
        elif abs(abs(4 * a * t) - 1) < 1e-9:
            shape.append(a / math.sqrt(2) * ((1 + 2 / math.pi) * math.sin(math.pi / 4 / a) + (1 - 2 / math.pi) * math.cos(math.pi / 4 / a)))
        else:
            shape.append((math.sin(math.pi * t * (1 - a)) + 4 * a * t * math.cos(math.pi * t * (1 + a))) / (math.pi * t * (1 - 16 * a * a * t * t)))
    wave = [0.0] * (len(sent) * PER_SYMBOL + 501)
    for k, s in enumerate(sent):
        if s:
            for i, v in enumerate(shape):
                wave[k * PER_SYMBOL + i] += s * v
    phase, out = 0.0, bytearray()
    for v in wave:
        phase += 2 * math.pi * (648 * v - 50000) / RATE
        z = 40 * cmath.exp(1j * phase)
        out += bytes(max(0, min(255, round(p + 127.4 + rng.gauss(0, noise)))) for p in (z.real, z.imag))
    return bytes(out)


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
        moving = [burst(i, d) for i, d in enumerate(message(9001, b"A120000010127N4342.6600E01054.000010.090"))]
        lost = [None if i == 2 else b for i, b in enumerate(moving)]
        fixes, said = self.receive(lost)
        self.assertEqual((fixes, "Radio" in said), ([], False))  # manca un blocco: niente posizione
        again = [None if i == 3 else b for i, b in enumerate(moving)]
        fixes, said = self.receive(lost + again + moving)  # le due metà si completano, e la ripetizione non conta due volte
        self.assertEqual(fixes, [["00009001", "43.71100", "10.90000", "19", "90"]])
        fixes, said = self.receive([burst(i, d) for i, d in enumerate(message(9002, b"V120000010127N4342.6600E01054.0000000000"))])
        self.assertEqual(fixes, [])
        self.assertRegex(said, r"Hytera LP; Radio: 9002; No valid position")


if __name__ == "__main__":
    unittest.main()
