"""Registro di un evento in un file Excel (.xlsx), scritto con la sola libreria standard."""
from __future__ import annotations

import io
import re
import time
import unicodedata
import zipfile
from datetime import date, datetime, tzinfo
from typing import Dict, Iterable, List, Optional, Tuple
from xml.sax.saxutils import escape, quoteattr

from .archive import Archive, bounds
from .events import DMR, BEFORE, base
from .points import KINDS as POINTS
from .quakes import by_radio

BAD = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")  # caratteri vietati in XML
ACTIONS = {"open": "Evento aperto", "reopen": "Evento riaperto", "close": "Evento chiuso", "add": "Aggiunti",
           "block": "Bloccati", "remove": "Tolti", "device": "Apparato seguito", "device_new": "Apparato seguito", "limits": "Minuti di preallarme e allarme",
           "send": "Messaggio agli operatori", "send_retry": "Messaggio agli operatori, ritentato",
           "send_stop": "Messaggio agli operatori fermato, non inviato a",
           "point_add": "Punto aggiunto", "point_edit": "Punto modificato", "point_remove": "Punto tolto",
           "river_add": "Idrometri seguiti, aggiunti", "river_remove": "Idrometri seguiti, tolti",
           "radio": "Radio DMR abbinata", "radio_off": "Radio DMR non più abbinata",
           "clock": "ATTENZIONE: orologio non sincronizzato, orari da verificare"}
COLORS = {"green": "verde", "yellow": "giallo", "orange": "arancione", "red": "rosso"}
KINDS = {"aviation": "codice aviazione (VONA)", "civil": "allerta Protezione Civile", "": "allerta, tipo non indicato"}
STATUS = {"accepted": "preso in carico", "heard": "ripetuto", "gateway": "arrivato a un gateway", "held": "in custodia",
          "failed": "nessuna conferma", "delivered": "consegnato"}
MOST = 30_000  # posizioni nel registro generale: oltre, è lento da creare e da aprire
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RELATIONS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
STYLES = (f'{HEAD}<styleSheet xmlns="{MAIN}"><numFmts count="1"><numFmt numFmtId="164" formatCode="dd/mm/yyyy hh:mm:ss"/>'
          '</numFmts><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/>'
          '<name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill>'
          '<patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1">'
          '<xf/></cellStyleXfs><cellXfs count="3"><xf applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
          '<xf fontId="1" applyFont="1"/><xf numFmtId="164" applyNumberFormat="1" applyAlignment="1">'
          '<alignment vertical="top" horizontal="left"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/>'
          '</cellStyles></styleSheet>')


def _cell(name: str, value, style: int) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):  # già nell'ora locale
        days = (value.replace(tzinfo=None) - datetime(1899, 12, 30)).total_seconds() / 86400
        return f'<c r="{name}" s="2"><v>{days:.8f}</v></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{name}" s="{style}"><v>{value}</v></c>'
    # Sempre testo: un messaggio che comincia con "=" non diventa una formula.
    text = escape(BAD.sub("", str(value))[:32000])
    return f'<c r="{name}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet(widths: List[int], rows: List[list]) -> str:
    """La prima riga è l'intestazione: grassetto, ferma in alto, con i filtri."""
    columns = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, 1))
    lines = []
    for number, row in enumerate(rows, 1):
        cells = "".join(_cell(f"{chr(65 + i)}{number}", v, 1 if number == 1 else 0) for i, v in enumerate(row))
        lines.append(f'<row r="{number}">{cells}</row>')
    area = f"A1:{chr(64 + len(widths))}{len(rows)}"
    return (f'{HEAD}<worksheet xmlns="{MAIN}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2"'
            f' activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{columns}</cols>'
            f'<sheetData>{"".join(lines)}</sheetData><autoFilter ref="{area}"/></worksheet>')


def workbook(sheets: List[Tuple[str, List[int], List[list]]]) -> bytes:
    numbers = range(1, len(sheets) + 1)
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", f'{HEAD}<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels"'
                   ' ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml"'
                   f' ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="{kind}.sheet.main+xml"/>'
                   f'<Override PartName="/xl/styles.xml" ContentType="{kind}.styles+xml"/>' + "".join(
                       f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{kind}.worksheet+xml"/>'
                       for i in numbers) + "</Types>")
        z.writestr("_rels/.rels", f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="rId1"'
                   f' Type="{RELATIONS}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", f'{HEAD}<workbook xmlns="{MAIN}" xmlns:r="{RELATIONS}"><sheets>' + "".join(
            f'<sheet name={quoteattr(s[0])} sheetId="{i}" r:id="rId{i}"/>' for i, s in zip(numbers, sheets))
            + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships">' + "".join(
            f'<Relationship Id="rId{i}" Type="{RELATIONS}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in numbers)
            + f'<Relationship Id="rId{len(sheets) + 1}" Type="{RELATIONS}/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", STYLES)
        for i, (_, widths, rows) in zip(numbers, sheets):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet(widths, rows))
    return out.getvalue()


def _natural(store, since: float, until: float, local, note) -> List[list]:
    """Terremoti e avvisi sui vulcani ricevuti via radio nel periodo, nell'ordine di arrivo."""
    rows = []
    for item in [*store.quakes_since(0), *store.volcanoes_since(0)]:
        heard = sorted((o for o in item.origins if by_radio(o) and since <= o["ts"] <= until), key=lambda o: o["ts"])
        if not heard:
            continue
        first, volcano = heard[0]["ts"], hasattr(item, "volcano")
        where = ("sconosciuta" if item.lat is None else "del vulcano" if volcano else
                 "ricavata dal nome del luogo" if item.approx else "trasmessa")
        rows.append([local(first), "vulcano" if volcano else "terremoto", local(item.ts) if item.time_known else "non indicato",
                     item.volcano if volcano else item.place, None if volcano else item.mag, None if volcano else item.depth,
                     f"{COLORS[item.color]}, {KINDS[item.kind]}" if volcano else "", item.lat, item.lon, where,
                     "; ".join(f"{o['network']} {o['station']} ({local(o['ts']):%d/%m %H:%M:%S})" for o in heard), item.text,
                     ", ".join(filter(None, ["ESERCITAZIONE" if item.drill else "", note(first)]))])
    return sorted(rows, key=lambda row: row[0])


def event_report(store, event, own: Iterable[str], boards: Dict[str, str], zone: tzinfo, radios: Optional[Dict[str, str]] = None,
                 groups: Optional[Dict[str, str]] = None,
                 archive: Optional[Archive] = None, day: Optional[date] = None) -> Tuple[str, bytes]:
    """Nome del file e contenuto, di tutto l'evento o di una giornata. Comprende anche chi è stato tolto o bloccato durante l'evento."""
    def local(ts: float) -> datetime:
        return datetime.fromtimestamp(ts, zone)

    now = time.time()
    own = sorted({base(c) for c in own if c})
    steps = store.event_steps(event.id)
    ever = list(dict.fromkeys([*event.members, *(c for s in steps if s["action"] in ("open", "add")
                                                 for c in map(base, s["calls"].split()))]))
    since, until = event.opened - BEFORE, event.closed or now
    start = None
    if day:
        first, end = bounds(day, zone)
        if day == local(event.opened).date():  # la prima giornata comprende le 24 ore prima dell'apertura
            first = since
        since, until = max(since, first), min(until, end - 0.001)
        steps = [s for s in steps if since <= s["ts"] <= until]
        positions = archive.positions(event, since, until + 0.001) if archive else store.positions_between(event.id, since, until + 0.001)
    else:
        positions, start = archive.recent(event, MOST) if archive else (store.event_positions(event.id), None)
    messages = store.event_messages([*ever, *own], own, since, until)

    def role(call: str) -> str:
        if DMR.fullmatch(call) and call not in event.blocked:
            return " ".join(filter(None, ["radio DMR", (groups or {}).get((DMR.fullmatch(call)[2] or "G1")[1:]), (radios or {}).get(call), "" if call in event.members else "(tolta)"]))
        return ("nostra stazione" if call in own else "operatore" if call in event.members else
                "bloccato" if call in event.blocked else "operatore tolto" if call in ever else "esterno")

    def note(ts: float) -> str:
        return "prima dell'apertura" if ts < event.opened else ""

    natural = _natural(store, since, until, local, note)
    summary = [["Voce", "Valore"], ["Evento", event.name], ["Aperto", local(event.opened)],
               ["Chiuso", local(event.closed) if event.closed else "ancora aperto"], ["Registro creato", local(now)],
               *([["Giornata", f"{day:%d/%m/%Y}"]] if day else []),
               ["Operatori", ", ".join(event.members)], ["Bloccati", ", ".join(event.blocked)],
               ["Messaggi", len(messages)], ["Posizioni", len(positions)],
               ["Terremoti e vulcani", len(natural)],
               ["Nota", f"Orari: {zone}. Li dà l'orologio del Raspberry. I nominativi ricevuti via radio non sono verificati. Ci sono i messaggi delle"
                        " 24 ore prima dell'apertura. Non ci sono i messaggi fra estranei all'evento."],
               ["Nota", "Terremoti e vulcani: solo quelli ricevuti via radio, non sono dati ufficiali. Il codice aviazione (VONA) di un"
                        " vulcano non è l'allerta per la popolazione."]]
    if start:
        summary.append(["Nota", f"Le posizioni sono troppe per un solo file: qui ci sono tutte dal {start:%d/%m/%Y}, e di prima solo l'ultima di ogni stazione."
                                " Le altre sono nei registri di ogni giornata."])
    people = [["Nominativo", "Ruolo", "Apparati seguiti", "Messaggi", "Ultimo messaggio", "Ultima posizione", "Apparato", "Latitudine", "Longitudine", "Provenienza posizione"]]
    for call in [*ever, *(c for c in event.blocked if c not in ever)]:
        sent = [m["ts"] for m in messages if base(m["sender"]) == call]
        last = max((p for p in positions if base(p["station"]) == call and (call not in event.members or event.follows(p["station"]))), key=lambda p: p["ts"], default=None)
        people.append([call, role(call), ", ".join(event.devices.get(call, ["tutti"])) if call in event.members else "", len(sent), local(max(sent)) if sent else "mai",
                       *([local(last["ts"]), last["station"], last["lat"], last["lon"], last["network"]] if last else ["sconosciuta"])])
    def via(m: dict) -> str:
        names = [boards.get(p["board_id"], p["board_id"]) + (" · " + p["network"] if p["network"] else "") + (" (Internet)" if p["internet"] else "") for p in m["paths"]]
        return names[0] + ("; risentito da " if m["direction"] == "tx" else ", ") + ", ".join(names[1:]) if names[1:] else names[0]

    log = [["Orario", "Verso", "Da", "A", "Testo", "Ruolo di chi scrive", "Esito", "Scheda", "RSSI dBm", "SNR dB", "Nota"]]
    for m in messages:
        result = STATUS.get(m["status"] or "", "") + (f" ({m['status_by']})" if m["status_by"] else "")
        if m["status"] == "delivered" and m["status_ts"]:
            result += local(m["status_ts"]).strftime(", confermato alle %H:%M:%S")
        if (m["times"] or 0) > 1:
            result += f", trasmesso {m['times']} volte"
        log.append([local(m["ts"]), "inviato" if m["direction"] == "tx" else "ricevuto", m["sender"], m["recipient"] or "tutti",
                    m["text"], role(base(m["sender"])), result, via(m), m["rssi"], m["snr"],
                    ", ".join(filter(None, ["invio agli operatori" if m["sending"] else "", note(m["ts"])]))])
    track = [["Orario", "Stazione", "Latitudine", "Longitudine", "Provenienza", "Nota"]]
    track += [[local(p["ts"]), p["station"], p["lat"], p["lon"], p["network"], note(p["ts"])] for p in positions]
    natural.insert(0, ["Ricevuto", "Tipo", "Avvenuto o emesso", "Luogo", "Magnitudo", "Profondità km", "Livello", "Latitudine", "Longitudine",
                       "Posizione", "Provenienza", "Testo ricevuto", "Nota"])
    history = [["Orario", "Operazione", "Nominativi"]]
    history += [[local(s["ts"]), ACTIONS.get(s["action"], s["action"]), s["calls"] if s["action"].startswith("point_") else s["calls"].replace(" ", ", ")] for s in steps]
    points = [["Tipo", "Nome", "Nota", "Latitudine", "Longitudine", "Messo", "Modificato", "Tolto"]]
    points += [[POINTS[p.kind], p.name, p.note, p.lat, p.lon, *(local(t) if t else "" for t in (p.created, p.changed, p.removed))] for p in store.event_points(event.id)]
    plain = unicodedata.normalize("NFKD", event.name).encode("ascii", "ignore").decode().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "evento"
    name = f"registro-{slug}-{f'giorno-{day}' if day else f'{local(event.opened):%Y-%m-%d}'}.xlsx"
    return name, workbook([("Evento", [22, 80], summary), ("Operatori", [14, 18, 20, 10, 20, 20, 14, 12, 12, 24], people),
                           ("Messaggi", [20, 10, 13, 13, 70, 20, 28, 34, 10, 9, 20], log),
                           ("Posizioni", [20, 14, 12, 12, 24, 20], track),
                           ("Terremoti e vulcani", [20, 11, 20, 30, 11, 14, 34, 12, 12, 26, 44, 70, 26], natural), ("Operazioni", [20, 32, 60], history),
                           ("Punti", [26, 34, 50, 12, 12, 20, 20, 20], points)])
