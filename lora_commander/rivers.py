"""Livello dei fiumi dagli idrometri della Regione Toscana. Vengono da Internet: si vedono solo sulla mappa Internet.

Il Centro Funzionale non offre un servizio per programmi: i valori si leggono dalla tabella della sua pagina. Se le colonne
cambiano si rinuncia (ValueError), piuttosto che mostrare un numero al posto di un altro. Sono dati non validati.
"""
from __future__ import annotations

import html
import re
import time
import urllib.request
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

URL = "https://www.cfr.toscana.it/monitoraggio/stazioni.php?type=idro"
EVERY = 300.0  # le misure sono ogni 15 minuti
CET = timezone(timedelta(hours=1))  # la pagina usa sempre l'ora solare
ROW = re.compile(r'new Array\(((?:"[^"]*",?)+)\)')
HEADINGS = ["Codice", "Fiume", "Stazione", "Provincia", "Zona", "liv.2", "liv.1", "attuale", "attuale", "max", "Δh1", "Δh3", "Δh6", "Data"]
COLUMNS = 22
MOVING = 0.03  # metri in un'ora: da qui anche la pagina ufficiale mette la freccia


@dataclass
class River:
    code: str
    river: str
    name: str
    ts: float
    level: Optional[float]  # metri sullo zero dell'idrometro, può essere negativo
    first: Optional[float]  # le due soglie, in metri
    second: Optional[float]
    flow: Optional[float]  # m³/s
    change1: Optional[float]  # variazione in 1, 3 e 6 ore, in metri
    change3: Optional[float]
    change6: Optional[float]
    lat: Optional[float] = None
    lon: Optional[float] = None
    province: str = ""
    area: str = ""  # bacino o tratto, "-" se la pagina non lo dice
    zone: str = ""  # zona di allerta, per esempio A3
    via: str = ""  # nominativo del ponte, se la misura è arrivata via radio
    mark: str = ""  # stato detto dal ponte: serve solo finché le soglie non si conoscono

    @property
    def state(self) -> str:
        """Rispetto alle soglie: "second", "first", "below" o "" se non ci sono."""
        if self.level is None or (self.first is None and self.second is None):
            return self.mark
        if self.second is not None and self.level >= self.second:
            return "second"
        return "first" if self.first is not None and self.level >= self.first else "below"

    @property
    def trend(self) -> int:
        change = self.change1 or 0
        return 1 if change >= MOVING else -1 if change <= -MOVING else 0


def places() -> Dict[str, Tuple[float, float]]:
    lines = (Path(__file__).parent / "data" / "idrometri.csv").read_text(encoding="utf-8").splitlines()
    return {code: (float(lat), float(lon)) for code, lat, lon in (line.split(",") for line in lines if not line.startswith("#"))}


def _number(text: str) -> Optional[float]:
    return float(text) if re.fullmatch(r"-?\d{1,4}(\.\d+)?", text) and float(text) > -999 else None


def _time(text: str, now: float) -> Optional[float]:
    """"28/12 13.15", senza anno: è l'ultima volta che quella data è passata."""
    today = datetime.fromtimestamp(now + 3600, CET)  # un'ora di tolleranza sugli orologi
    for year in (today.year, today.year - 1):
        try:
            moment = datetime.strptime(f"{year}/{text}", "%Y/%d/%m %H.%M").replace(tzinfo=CET)
        except ValueError:
            continue
        if moment <= today:
            return moment.timestamp()
    return None


def read_page(page: str, now: float, where: Dict[str, Tuple[float, float]]) -> List[River]:
    headings = [html.unescape(re.sub("<[^>]*>", "", cell)).strip() for cell in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", page, re.S)]
    if not any(headings[i:i + len(HEADINGS)] == HEADINGS for i in range(len(headings))):
        raise ValueError("la pagina degli idrometri è cambiata")
    out = []
    for row in ROW.findall(page):
        cells = [html.unescape(c).strip() for c in re.findall(r'"([^"]*)"', row)]
        ts = _time(cells[13], now) if len(cells) == COLUMNS else None
        if ts is None:
            continue
        level, first, second = _number(cells[8]), _number(cells[7]), _number(cells[6])
        lat, lon = where.get(cells[0], (None, None))
        out.append(River(cells[0], cells[1], re.sub(r"\s*\((?:GPRS|RADIO)\)$", "", cells[2]), ts, level, first, second, _number(cells[9]),
                         *(_number(c) for c in cells[10:13]), lat, lon, *cells[3:6]))
    if not out:
        raise ValueError("nessun idrometro nella pagina")
    return out


def download() -> List[River]:
    with urllib.request.urlopen(URL, timeout=20) as reply:
        return read_page(reply.read(2_000_000).decode("utf-8", "replace"), time.time(), places())


def with_radio(known: List[River], central) -> List[River]:
    """Le misure arrivate dal ponte, dove sono più recenti. central: bulletin.Central."""
    if not central or not central.rivers:
        return known
    out, by_code, where = [], {r.code: r for r in known}, places()
    for code in [*by_code, *(c for c in central.rivers if c not in by_code)]:
        r, new, limit = by_code.get(code), central.rivers.get(code), central.limits.get(code, {})
        if new and (r is None or new["ts"] > r.ts):
            lat, lon = where.get(code, (None, None))
            r = r or River(code, "", code, 0, None, None, None, None, None, None, None, lat, lon)  # mai avuta Internet: il nome non si sa
            first, second = limit.get("first", r.first), limit.get("second", r.second)
            r = replace(r, ts=new["ts"], level=new["level"], change1=new["change1"], change3=None, change6=None, flow=None, first=first, second=second,
                        via=central.bridge, mark=new["state"] if first is None and second is None else "")
        out.append(r)
    return out


BACK = 0.05  # metri sotto la soglia prima di dirla finita: un livello che oscilla non deve suonare ogni volta


def alarms(rivers: List[River], held: Dict[str, int]) -> List[dict]:
    """Soglie superate, le più gravi prima: quali stazioni seguire lo sceglie ogni pagina.
    held ricorda la soglia raggiunta da ogni idrometro fra una chiamata e l'altra."""
    out = []
    for r in rivers:
        if r.level is not None:  # senza misura vale l'ultima situazione nota
            before = held.get(r.code, 0)
            held[r.code] = next((n for n, limit in ((2, r.second), (1, r.first))
                                 if limit is not None and r.level >= limit - (BACK if before >= n else 0) - 1e-9), {"first": 1, "second": 2}.get(r.state if r.mark else "", 0))
        number = held.get(r.code, 0)
        if number:
            out.append({**asdict(r), "number": number, "limit": r.second if number == 2 else r.first, "trend": r.trend, "state": r.state})
    return sorted(out, key=lambda a: (-a["number"], a["river"], a["name"]))
