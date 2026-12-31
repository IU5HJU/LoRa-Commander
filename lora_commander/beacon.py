"""Beacon di posizione APRS con la frequenza su cui si ascolta: chi lo riceve con una radio Yaesu o Kenwood può passarci con il tasto QSY.

Il commento comincia con la frequenza, come nei beacon di un Yaesu FTM-400 ("430.237MHz Toff +160") e nella specifica
http://www.aprs.org/info/freqspec.txt: 10 caratteri di frequenza, poi tono e spostamento del ripetitore, ognuno in un posto fisso.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Optional, Tuple

DEFAULT = {"on": False, "source": "point", "lat": None, "lon": None, "every": 30, "symbol": "/-", "path": 2,
           "frequency": "", "tone": "off", "code": "", "shift": "", "text": ""}
EVERY = (10, 15, 20, 30, 60)  # minuti: più spesso si occupa solo la frequenza di tutti
SYMBOLS = ("\\o", "/-", "/r", "/;", "/>", "/k")  # centrale operativa, casa, antenna, campo, auto, furgone
PATHS = ([], ["WIDE1-1"], ["WIDE1-1", "WIDE2-1"])  # quante volte può essere ripetuto
MOST = 43  # caratteri di commento in un pacchetto di posizione
APART = 30  # secondi fra due invii: sotto, i digipeater scartano il doppione
CTCSS = {t.split(".")[0].zfill(3): t for t in (
    "67.0 69.3 71.9 74.4 77.0 79.7 82.5 85.4 88.5 91.5 94.8 97.4 100.0 103.5 107.2 110.9 114.8 118.8 123.0 127.3 131.8 136.5 141.3 146.2 151.4 "
    "156.7 159.8 162.2 165.5 167.9 171.3 173.8 177.3 179.9 183.5 186.2 189.9 192.8 196.6 199.5 203.5 206.5 210.7 218.1 225.7 229.1 233.6 241.8 250.3 254.1").split()}
DCS = set((
    "023 025 026 031 032 036 043 047 051 053 054 065 071 072 073 074 114 115 116 122 125 131 132 134 143 145 152 155 156 162 165 172 174 205 212 223 "
    "225 226 243 244 245 246 251 252 255 261 263 265 266 271 274 306 311 315 325 331 332 343 346 351 356 364 365 371 411 412 413 423 431 432 445 446 "
    "452 454 455 462 464 465 466 503 506 516 523 526 532 546 565 606 612 624 627 631 632 654 662 664 703 712 723 731 732 734 743 754").split())


def _number(text: str, what: str) -> Decimal:
    try:
        value = Decimal(text.strip().replace(",", "."))
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite():
        raise ValueError(f"{what}: scrivi un numero in MHz")
    return value


def frequency_text(chosen: dict) -> str:
    """Per esempio "430.237MHz Toff +160". Vuoto se la frequenza non è indicata."""
    if not chosen["frequency"].strip():
        return ""
    value = _number(chosen["frequency"], "frequenza")
    if not 28 <= value < 1000:
        raise ValueError("frequenza: scrivila in MHz, da 28 a 999,999")
    khz = int(value * 1000)  # 430.2375 diventa 430.237, come fanno gli Yaesu
    kind, code = chosen["tone"], chosen["code"].strip().replace(",", ".")
    if kind == "off":
        tone = "Toff"
    elif kind == "D":
        if code.zfill(3) not in DCS:
            raise ValueError("codice DCS sconosciuto: per esempio 023")
        tone = "D" + code.zfill(3)
    else:
        whole, _, rest = code.partition(".")
        tone = whole.zfill(3)
        if tone not in CTCSS or rest.rstrip("0") not in ("", CTCSS[tone].split(".")[1]):
            raise ValueError("tono CTCSS sconosciuto: per esempio 77,0 o 88,5")
        tone = kind + tone
    tens = Decimal(0)
    if chosen["shift"].strip():
        tens = _number(chosen["shift"], "spostamento") * 100
        if tens != int(tens) or abs(tens) > 990:
            raise ValueError("spostamento: da -9,90 a +9,90 MHz, a passi di 0,01")
    # Senza spostamento la radio userebbe quello abituale della banda: -000 dice che è simplex.
    return f"{khz // 1000:03d}.{khz % 1000:03d}MHz {tone} {'+' if tens > 0 else '-'}{abs(int(tens)):03d}"


def comment(chosen: dict) -> str:
    text = " ".join(x for x in (frequency_text(chosen), chosen["text"].strip()) if x)
    if len(text) > MOST:
        raise ValueError(f"testo troppo lungo: {len(text) - MOST} caratteri in più")
    return text


def _coordinate(value: float, digits: int, signs: str) -> str:
    hundredths = round(abs(value) * 6000)
    return f"{hundredths // 6000:0{digits}d}{hundredths % 6000 // 100:02d}.{hundredths % 100:02d}{signs[value < 0]}"


def info(chosen: dict, place: Tuple[float, float]) -> bytes:
    """Il pacchetto: "=" dice che la stazione riceve anche i messaggi."""
    table, symbol = chosen["symbol"]
    return f"={_coordinate(place[0], 2, 'NS')}{table}{_coordinate(place[1], 3, 'EW')}{symbol}{comment(chosen)}".encode("ascii")


def checked(data: dict) -> dict:
    """La configurazione scelta nella pagina Motore, o ValueError con una frase da mostrare."""
    new = {k: data.get(k, v) for k, v in DEFAULT.items()}
    if type(new["on"]) is not bool or new["source"] not in ("point", "meshcom") or type(new["every"]) is not int or new["every"] not in EVERY \
            or new["symbol"] not in SYMBOLS or type(new["path"]) is not int or not 0 <= new["path"] < len(PATHS) or new["tone"] not in ("off", "T", "C", "D") \
            or not all(isinstance(new[k], str) and len(new[k]) <= 60 for k in ("frequency", "code", "shift", "text")):
        raise ValueError("impostazione del beacon sconosciuta")
    if re.search(r"[^ -~]|[|~{]", new["text"]):
        raise ValueError("il testo del beacon non può contenere lettere accentate né { | ~")
    for key, most in (("lat", 90), ("lon", 180)):
        value = new[key]
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or abs(value) > most):
            raise ValueError("coordinate non valide")
    if (new["lat"] is None) != (new["lon"] is None) or new["source"] == "point" and new["lat"] is None and new["on"]:
        raise ValueError("scegli la posizione sulla mappa o scrivi le due coordinate")
    comment(new)
    return new


def load(saved: Optional[dict]) -> dict:
    try:
        return checked(saved or {})
    except (ValueError, TypeError, AttributeError):
        return dict(DEFAULT)
