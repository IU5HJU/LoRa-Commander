"""Avvisi sui vulcani: dai testi ricevuti via radio, da qualunque rete, e dall'elenco VONA dell'INGV sulla mappa Internet.

Il colore di un VONA è il codice per l'AVIAZIONE (cenere in volo), non il livello di allerta della Protezione Civile per la
popolazione: i due possono essere diversi nello stesso momento, quindi restano separati (`kind`).
Fonte Internet: INGV Osservatorio Etneo, https://www.ct.ingv.it (Comunicati VONA, orari UTC).
"""
from __future__ import annotations

import html
import re
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone, tzinfo
from typing import List, Optional

from .places import plain
from .quakes import DRILL, INTERNET, coordinates, when

KEEP = 30 * 86400  # un avviso via radio si mostra per 30 giorni, se non ne arriva uno più recente
EVERY = 600.0
URL = "https://www.ct.ingv.it/sezioniesterne/Comunicati/ComunicatiVonaN.php"

# posizioni da GeoNames (CC BY 4.0)
PLACES = {"Etna": (37.7503, 14.9947), "Stromboli": (38.7912, 15.2140), "Vulcano": (38.4042, 14.9616), "Vesuvio": (40.8226, 14.4292),
          "Campi Flegrei": (40.8276, 14.1394), "Ischia": (40.7304, 13.8956), "Pantelleria": (36.7833, 12.0), "Colli Albani": (41.7296, 12.7027)}
# "Vulcano" da solo è quasi sempre la parola comune: vale come isola solo se è chiaro
NAMES = {"Etna": r"etna", "Stromboli": r"stromboli", "Vesuvio": r"vesuvio|vesuvius", "Campi Flegrei": r"(?:campi\s+)?flegrei", "Ischia": r"ischia",
         "Pantelleria": r"pantelleria", "Colli Albani": r"colli\s+albani", "Vulcano": r"isola\s+(?:di\s+)?vulcano|vulcano(?=\s*[\[(])"}
COLORS = {"green": r"verde|green", "yellow": r"giall[oa]|yellow", "orange": r"arancion[ei]|arancio|orange", "red": r"ross[oa]|red"}
COLOR = "(" + "|".join(COLORS.values()) + ")"
WORDS = re.compile(r"\b(?:v[uo]lcan\w*|vona|eruzion\w*|eruption)\b", re.I)
NOT_NOTICE = re.compile(r"\w\?|\bnessun\w*\s+allerta|\bnon\s+c['’]|\ballerta\s+(?:\w+\s+)?(?:meteo|idro)", re.I)
TITLE = re.compile(r"^\W*(?:vulcan[oi]|volcano(?:es)?)\s*[:-]\s*([^\[\]():\d-]{3,30}?)\s*[\[(:-]", re.I)
CHANGE = re.compile(rf"\bda\s+{COLOR}\s+ad?\s+{COLOR}\b", re.I)
BRACKET = re.compile(rf"[\[(]\s*{COLOR}\s*[\])]", re.I)
PREVIOUS = re.compile(rf"\b(?:previous|precedente)\b\W*(?:\w+\W+){{0,3}}?{COLOR}\b", re.I)
LEVEL = re.compile(rf"\b(?:allerta|alert|livello|codice|colou?r(?:\s+code)?|code|stato)\b\W*(?:\w+\W+){{0,2}}?{COLOR}\b", re.I)
AVIATION = re.compile(r"\bvona\b|\baviat|\baviazion|\baeronautic", re.I)
CIVIL = re.compile(r"\bprotezione\s+civile\b|\bDPC\b", re.I)


@dataclass
class Notice:
    ts: float
    volcano: str
    color: str  # "green", "yellow", "orange", "red"
    kind: str = ""  # "aviation" (VONA), "civil" (Protezione Civile), "" se il testo non lo dice
    lat: Optional[float] = None
    lon: Optional[float] = None
    time_known: bool = True
    drill: bool = False
    text: str = ""
    origins: List[dict] = field(default_factory=list)  # come nei terremoti
    id: Optional[int] = None

    @property
    def radio(self) -> bool:
        return any(o["network"] != INTERNET for o in self.origins)


def _color(word: str) -> str:
    return next(name for name, words in COLORS.items() if re.fullmatch(words, word, re.I))


def _found(text: str) -> List[tuple]:
    """Coppie (vulcano, colore) nel testo. Nel dubbio nessuna: il messaggio resta comunque tra i messaggi."""
    names = [name for name, words in NAMES.items() if re.search(rf"\b(?:{words})", text, re.I)]
    if len(names) > 1:  # più vulcani: ognuno deve avere accanto il suo colore
        pairs = [(name, re.search(rf"\b(?:{NAMES[name]})\s*[:-]?\s*{BRACKET.pattern}", text, re.I)) for name in names]
        return [(name, _color(match[1])) for name, match in pairs if match]
    if not names:
        title = TITLE.match(text)
        if not title:
            return []
        names = ["Vulcano" if plain(title[1]) == "vulcano" else title[1].strip().title()]
    text = PREVIOUS.sub(" ", text)
    change = CHANGE.search(text)
    match = BRACKET.search(text) or LEVEL.search(text)
    if not change and not match:
        return []
    return [(names[0], _color(change[2] if change else match[1]))]


def from_text(network: str, station: str, text: str, received: float, zone: tzinfo) -> List[Notice]:
    if not WORDS.search(text) or NOT_NOTICE.search(text):
        return []
    found = _found(text)
    if not found:
        return []
    ts, known = when(text, received, zone)
    kind = "aviation" if AVIATION.search(text) else "civil" if CIVIL.search(text) else ""
    out = []
    for name, color in found:
        lat, lon = PLACES.get(name) or coordinates(text) or (None, None)
        out.append(Notice(ts, name, color, kind, lat, lon, known, bool(DRILL.search(text)), text[:300],
                          [{"network": network, "station": station, "ts": received}]))
    return out


def same(a: Notice, b: Notice) -> bool:
    if (a.volcano, a.color, a.kind, a.drill) != (b.volcano, b.color, b.kind, b.drill):
        return False
    return abs(a.ts - b.ts) <= (120 if a.time_known and b.time_known else 86400)


def joined(a: Notice, b: Notice) -> Notice:
    """Un solo avviso con tutte le provenienze; `a` è quello già noto."""
    known = {(o["network"], o["station"]) for o in a.origins}
    out = replace(a, origins=a.origins + [o for o in b.origins if (o["network"], o["station"]) not in known], text=a.text or b.text)
    if b.time_known and not a.time_known:
        out.ts, out.time_known = b.ts, True
    return out


def current(radio: List[Notice], internet: List[Notice]) -> List[Notice]:
    """L'ultimo avviso per ogni vulcano, separando aviazione, Protezione Civile ed esercitazioni."""
    notices = list(radio)
    for notice in internet:
        for i, known in enumerate(notices):
            if known.radio and same(known, notice):
                notices[i] = joined(known, notice)
                break
        else:
            notices.append(notice)
    last = {}
    for notice in sorted(notices, key=lambda n: n.ts):
        last[notice.volcano, notice.kind, notice.drill] = notice
    return sorted(last.values(), key=lambda n: -n.ts)


ROW = re.compile(r"<tr[^>]*>(.*?)</tr>", re.I | re.S)
CELL = re.compile(r"<td[^>]*>(.*?)</td>", re.I | re.S)


def read_vona(page: str) -> List[Notice]:
    """Tabella dei VONA: vulcano, data UTC, "Aviation Color Code: ORANGE"."""
    out = []
    for row in ROW.findall(page):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in CELL.findall(row)]
        color = len(cells) >= 3 and re.search(rf"code\W+{COLOR}\b", cells[2], re.I)
        if not color:
            continue
        try:
            ts = datetime.strptime(cells[1], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
        name = cells[0].title()
        lat, lon = PLACES.get(name, (None, None))
        out.append(Notice(ts, name, _color(color[1]), "aviation", lat, lon, origins=[{"network": INTERNET, "station": "", "ts": ts}]))
    if not out:  # la pagina è cambiata: meglio dirlo che mostrare "nessun avviso"
        raise ValueError("elenco VONA non riconosciuto")
    return out


def download() -> List[Notice]:
    request = urllib.request.Request(URL, headers={"User-Agent": "LoRa-Commander"})
    with urllib.request.urlopen(request, timeout=20) as reply:
        return read_vona(reply.read(2_000_000).decode("utf-8", "replace"))
