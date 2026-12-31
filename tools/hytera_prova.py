#!/usr/bin/env python3
# Copyright (c) 2026 IU5HJU Michele
# SPDX-License-Identifier: ISC
"""Costruisce una trasmissione DMR di ripetitore con posizioni Hytera inventate, per provare la patch di dsd-fme e dmr-ricevi senza una radio.
Builds a synthetic DMR repeater transmission carrying invented Hytera positions, to test the dsd-fme patch and dmr-ricevi without a radio.

    python3 hytera_prova.py prova.wav        # 48 kHz, per / for:  dsd-fme -fs -i prova.wav -o null -V 0 -L posizioni.txt
    python3 hytera_prova.py prova.iq 25      # 240 kS/s, con rumore / with noise, per / for:  dmr-ricevi -L posizioni.txt < prova.iq > /dev/null
"""
import cmath
import math
import random
import re
import sys
import wave
from pathlib import Path

SOURCE = Path(__file__).with_name("dmr-ricevi.c")
RATE = 240000
IDLE = bytes.fromhex("FF83DF1732094ED1E7CD8A91")
COLOR = 1


def table(name):
    """Una tabella di dmr-ricevi.c."""
    text = SOURCE.read_text()
    return [int(x) for x in re.findall(r"-?\d+", text[text.index(name):].split("=", 1)[1].split("};")[0])]


INTERLEAVE, POINTS_X, POINTS_Y, GOLAY = table("interleave["), table("staticX["), table("staticY["), table("golay[")


def bits(data, count=8):
    return [b >> i & 1 for b in data for i in range(count - 1, -1, -1)]


def symbols(pairs):
    return [{(0, 1): 3, (0, 0): 1, (1, 0): -1, (1, 1): -3}[p] for p in zip(pairs[::2], pairs[1::2])]


def crc(stream, poly, size):
    r = 0
    for b in stream:
        r = ((r << 1) ^ (poly if (r >> (size - 1) & 1) ^ b else 0)) & ((1 << size) - 1)
    return r


def parity(d, *rows):
    return d + [sum(d[i] for i in row) & 1 for row in rows]


def bptc(data):
    """BPTC (196,96)."""
    stream, rows = [0, 0, 0] + bits(data), []
    for r in range(9):
        rows.append(parity(stream[r * 11:r * 11 + 11], (0, 1, 2, 3, 5, 7, 8), (1, 2, 3, 4, 6, 8, 9), (2, 3, 4, 5, 7, 9, 10), (0, 1, 2, 4, 6, 7, 10)))
    columns = [parity([row[c] for row in rows], (0, 1, 3, 5, 6), (0, 1, 2, 4, 6, 7), (0, 1, 2, 3, 5, 7, 8), (0, 2, 4, 5, 8)) for c in range(15)]
    flat, sent = [0] + [columns[c][r] for r in range(13) for c in range(15)], [0] * 196
    for i, b in enumerate(flat):
        sent[i * 181 % 196] = b
    return symbols(sent)


def trellis(serial, data):
    """Blocco a 3/4 con conferma: numero, CRC a 9 bit, 16 byte."""
    body, head = bits(data), bits([serial], 7)
    stream, points, state = head + bits([crc(body + head, 0x59, 9)], 9) + body + [0, 0, 0], [], 0
    for i in range(0, 147, 3):
        value = stream[i] * 4 + stream[i + 1] * 2 + stream[i + 2]
        points += [POINTS_X[state * 8 + value], POINTS_Y[state * 8 + value]]
        state = value
    return [points[i] for i in INTERLEAVE]


def burst(kind, payload, slot=0):
    """30 ms: CACH, dati, tipo e sincronismo."""
    tact = [1, slot, 0, 0]
    tact = parity(tact, (0, 1, 2), (1, 2, 3), (0, 1, 3))
    cach = [0] * 24
    for place, bit in zip((0, 4, 8, 12, 14, 18, 22), tact):
        cach[place] = bit
    code = [0] * 20
    for q, b in enumerate(bits([COLOR << 4 | kind])):
        code = [k ^ (b & GOLAY[q * 20 + j]) for j, k in enumerate(code)]
    code, sync = symbols(code), symbols(bits(bytes.fromhex("DFF57D75DF5D")))
    return symbols(cach) + payload[:49] + code[:5] + sync + code[5:] + payload[49:]


def data_block(serial, data, slot=0):
    return burst(8, trellis(serial, data), slot)


def message(radio, gps, opcode=0xC003):
    """I blocchi da 16 byte di un rapporto di posizione, con intestazione UDP compressa, riempimento e CRC a 32 bit."""
    body = bytes([0, 0, 0, 1, 12]) + radio.to_bytes(3, "big") + (b"\xff" * 8 if opcode == 0xC003 else b"\0\0") + gps
    frame = opcode.to_bytes(2, "big") + len(body).to_bytes(2, "big") + body
    data = bytes.fromhex("0058015F5F08") + frame + bytes([(~sum(frame) & 0xFF) + 0x33 & 0xFF, 3])
    data = data.ljust(-(-(len(data) + 4) // 16) * 16 - 4, b"\0")
    swapped = bytes(b for i in range(0, len(data), 2) for b in (data[i + 1], data[i]))
    data += crc(bits(swapped), 0x04C11DB7, 32).to_bytes(4, "little")
    return [data[i:i + 16] for i in range(0, len(data), 16)]


def header(radio, target, blocks):
    head = bytes([0x43, 0x38]) + target.to_bytes(3, "big") + radio.to_bytes(3, "big") + bytes([0x80 | blocks, 0x08])
    return burst(6, bptc(head + (crc(bits(head), 0x1021, 16) ^ 0xFFFF ^ 0xCCCC).to_bytes(2, "big")))


def transmission(radio, gps, opcode=0xC003, target=9990):
    """Intestazione e blocchi nello slot 1, slot 2 a riposo."""
    blocks, idle, out = message(radio, gps, opcode), burst(9, bptc(IDLE), 1), []
    for part in [header(radio, target, len(blocks))] + [data_block(i, b) for i, b in enumerate(blocks)]:
        out += part + idle
    return out


def shaped(sent, per_symbol):
    """Coseno rialzato in radice, alfa 0,2."""
    shape, a = [], .2
    for i in range(-5 * per_symbol, 5 * per_symbol + 1):
        t = i / per_symbol
        if i == 0:
            shape.append(1 - a + 4 * a / math.pi)
        elif abs(abs(4 * a * t) - 1) < 1e-9:
            shape.append(a / math.sqrt(2) * ((1 + 2 / math.pi) * math.sin(math.pi / 4 / a) + (1 - 2 / math.pi) * math.cos(math.pi / 4 / a)))
        else:
            shape.append((math.sin(math.pi * t * (1 - a)) + 4 * a * t * math.cos(math.pi * t * (1 + a))) / (math.pi * t * (1 - 16 * a * a * t * t)))
    out = [0.0] * (len(sent) * per_symbol + len(shape))
    for k, s in enumerate(sent):
        if s:
            for i, v in enumerate(shape):
                out[k * per_symbol + i] += s * v
    return out


def signal(sent, noise=0.0, rng=random):
    """Da simboli a campioni della chiavetta: il canale è 50 kHz sotto il centro."""
    phase, out = 0.0, bytearray()
    for v in shaped(sent, RATE // 4800):
        phase += 2 * math.pi * (648 * v - 50000) / RATE
        z = 40 * cmath.exp(1j * phase)
        out += bytes(max(0, min(255, round(p + 127.4 + rng.gauss(0, noise)))) for p in (z.real, z.imag))
    return bytes(out)


def main():
    idle = burst(9, bptc(IDLE)) + burst(9, bptc(IDLE), 1)
    sent = [0] * 100 + idle * 4
    for radio, gps, opcode in ((9001, b"A120000010127N4342.6600E01054.000010.090", 0xC003), (9002, b"A120002010127N4343.2000E01055.50000.0\0\0\0", 0xA002),
                               (9003, b"V120004010127N4342.6600E01054.0000000000", 0xC003)):
        sent += transmission(radio, gps, opcode) + idle * 4
    if sys.argv[1].endswith(".wav"):
        with wave.open(sys.argv[1], "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(48000)
            w.writeframes(b"".join(int(1500 * v).to_bytes(2, "little", signed=True) for v in shaped(sent, 10)))
    else:
        Path(sys.argv[1]).write_bytes(signal(sent + [0] * 200, float(sys.argv[2]) if len(sys.argv) > 2 else 0.0))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main()
