"""Un pacchetto APRS come suono (AFSK 1200, Bell 202), per la prova del livello audio verso la radio. Solo libreria standard."""
from __future__ import annotations

import io
import math
import struct
import wave

RATE, BAUD, MARK, SPACE = 44100, 1200, 1200, 2200
FLAG = [0, 1, 1, 1, 1, 1, 1, 0]


def crc(data: bytes) -> int:
    value = 0xFFFF
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ (0x8408 if value & 1 else 0)
    return value ^ 0xFFFF


def bits(frame: bytes, before: int, after: int) -> list:
    """Trama fra flag, con il controllo in fondo e uno zero dopo cinque uno di fila."""
    out, ones = FLAG * before, 0
    for byte in frame + struct.pack("<H", crc(frame)):
        for n in range(8):
            bit = byte >> n & 1
            out.append(bit)
            ones = ones + 1 if bit else 0
            if ones == 5:
                out.append(0)
                ones = 0
    return out + FLAG * after


def sound(frame: bytes, before: float = 2.0) -> bytes:
    """File WAV al massimo, come fa Dire Wolf: il livello si regola solo con il volume della scheda. before: secondi di nota prima del pacchetto."""
    samples, phase, tone, position = [], 0.0, MARK, 0.0
    for bit in bits(frame, int(before * BAUD / 8), 12):
        if not bit:  # NRZI: lo zero cambia nota, l'uno la mantiene
            tone = MARK + SPACE - tone
        position += RATE / BAUD
        while len(samples) < position:
            phase += 2 * math.pi * tone / RATE
            samples.append(int(32767 * math.sin(phase)))
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return out.getvalue()
