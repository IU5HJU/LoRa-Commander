"""Archivio su SQLite: messaggi, misure meteo e ultima posizione delle stazioni."""
from __future__ import annotations

import json
import random
import sqlite3
import threading
import time
from datetime import date, datetime
from dataclasses import asdict, fields
from typing import Dict, Iterable, List, Optional

from .bulletin import _word
from .events import RECIPIENT, SENDER, Event, base as base_call, places, read_devices
from .filters import DIRECT, TO_GROUP, Filter, TECHNICAL
from .model import DELIVERY, Message, Node, Weather
from .points import Point
from .quakes import Quake
from .roads import Road
from .volcanoes import Notice

FIELDS = ("board_id", "direction", "sender", "recipient", "text", "ts", "rssi", "snr", "radio_id", "status", "status_by", "internet", "network", "sending", "copy_of")
WEATHER_FIELDS = tuple(f.name for f in fields(Weather) if f.name not in ("internet", "network"))
STATION_FIELDS = ("board_id", "node_id", "name", "last_seen", "lat", "lon", "battery", "own", "network")
STATUS_AGE = 2 * 86400  # i codici delle schede si ripetono: una conferma non riguarda messaggi più vecchi

NET = " (Internet)"  # si aggiunge alla scheda delle stazioni che non arrivano via radio
SEARCHED = 5000  # i filtri guardano solo i messaggi più recenti, per restare veloci
COPY_SECONDS, ECHO_SECONDS = 300, 600  # entro quanto un messaggio arrivato per un'altra strada è lo stesso; uno nostro può essere ritrasmesso


def _path(m) -> tuple:
    return m["board_id"], bool(m["internet"])


class Copies:
    """Riconosce lo stesso messaggio arrivato per più strade: via radio e da Internet, o da due reti. Vale anche per i nostri che tornano indietro.

    La stessa strada due volte invece sono due messaggi: chi scrive "ok" due volte lo ha scritto due volte."""
    def __init__(self):
        self._known: Dict[tuple, list] = {}

    def original(self, m) -> Optional[int]:
        """Id del messaggio di cui questo è una copia, None se è nuovo. m va poi segnato con add."""
        if m["direction"] != "rx":
            return None
        for first in reversed(self._known.get(self._key(m), [])):
            if abs(m["ts"] - first["ts"]) <= (ECHO_SECONDS if first["direction"] == "tx" else COPY_SECONDS) and _path(m) not in first["paths"]:
                return first["id"]
        return None

    def add(self, m) -> None:
        same = self._known.setdefault(self._key(m), [])
        if m["copy_of"] is None:
            same.append({"id": m["id"], "ts": m["ts"], "direction": m["direction"], "paths": {_path(m)}})
        for first in same:
            if first["id"] == m["copy_of"]:
                first["paths"].add(_path(m))

    @staticmethod
    def _key(m) -> tuple:
        recipient = (m["recipient"] or "").upper()
        return m["sender"].upper(), "" if recipient == "*" else recipient, _word(m["text"])  # nei bollettini gli accenti si perdono


class Store:
    _tracks_new = False  # percorsi da ricavare dalle posizioni già annotate negli eventi

    def __init__(self, path: str = ":memory:"):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, board_id TEXT, direction TEXT,"
                " sender TEXT, recipient TEXT, text TEXT, ts REAL, rssi REAL, snr REAL)")
            texts = ("board_id", "station", "source", "place")
            self._db.execute("CREATE TABLE IF NOT EXISTS weather (id INTEGER PRIMARY KEY, " + ", ".join(
                f"{f} {'TEXT' if f in texts else 'REAL'}" for f in WEATHER_FIELDS) + ")")
            if "wind_dir" not in {row["name"] for row in self._db.execute("PRAGMA table_info(weather)")}:
                self._db.execute("ALTER TABLE weather ADD COLUMN wind_dir REAL")
            self._db.execute("CREATE INDEX IF NOT EXISTS weather_ts ON weather (ts)")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS stations (board_id TEXT, node_id TEXT, name TEXT, last_seen REAL,"
                " lat REAL, lon REAL, battery INTEGER, own INTEGER, PRIMARY KEY (board_id, node_id))")
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, name TEXT, opened REAL, closed REAL,"
                " members TEXT, blocked TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS event_steps (id INTEGER PRIMARY KEY, event_id INTEGER, ts REAL,"
                             " action TEXT, calls TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS event_positions (event_id INTEGER, station TEXT, ts REAL, lat REAL,"
                             " lon REAL, PRIMARY KEY (event_id, station, ts))")
            if not self._db.execute("SELECT 1 FROM sqlite_master WHERE name = 'tracks'").fetchone():
                self._db.execute("CREATE TABLE tracks (station TEXT, internet INTEGER, ts REAL, until REAL, lat REAL, lon REAL, PRIMARY KEY (station, internet, ts))")
                self._db.execute("CREATE INDEX tracks_until ON tracks (until)")
                self._tracks_new = True
            self._db.execute("CREATE TABLE IF NOT EXISTS event_points (id INTEGER PRIMARY KEY, event_id INTEGER, kind TEXT, name TEXT,"
                             " lat REAL, lon REAL, note TEXT, created REAL, changed REAL, removed REAL)")
            # Lo scambio con l'altra postazione (hub.join_event): con che numero e che ora di apertura conosce l'evento, e il numero dei punti uguale dappertutto.
            self._db.execute("CREATE TABLE IF NOT EXISTS event_shared (event_id INTEGER, number INTEGER, opened INTEGER, PRIMARY KEY (event_id, number, opened))")
            self._db.execute("CREATE TABLE IF NOT EXISTS point_shared (point_id INTEGER PRIMARY KEY, uid INTEGER UNIQUE, by TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS event_rivers (event_id INTEGER, code TEXT, name TEXT, PRIMARY KEY (event_id, code))")
            self._db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS last_known (name TEXT PRIMARY KEY, data TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS quakes (id INTEGER PRIMARY KEY, ts REAL, data TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS volcanoes (id INTEGER PRIMARY KEY, ts REAL, data TEXT)")
            self._db.execute("CREATE TABLE IF NOT EXISTS roads (id INTEGER PRIMARY KEY, ts REAL, data TEXT)")
            present = {row["name"] for row in self._db.execute("PRAGMA table_info(messages)")}
            for column in ("radio_id", "status", "status_by"):  # archivi creati prima delle conferme
                if column not in present:
                    self._db.execute(f"ALTER TABLE messages ADD COLUMN {column} TEXT")
            if "internet" not in present:
                self._db.execute("ALTER TABLE messages ADD COLUMN internet INTEGER")
            for column, kind in (("status_ts", "REAL"), ("status_net", "INTEGER")):  # quando è arrivata la conferma, e se da Internet
                if column not in present:
                    self._db.execute(f"ALTER TABLE messages ADD COLUMN {column} {kind}")
            if "times" not in present:
                self._db.execute("ALTER TABLE messages ADD COLUMN times INTEGER")
            if "sending" not in present:
                self._db.execute("ALTER TABLE messages ADD COLUMN sending INTEGER")
            if "copy_of" not in present:
                self._db.execute("ALTER TABLE messages ADD COLUMN copy_of INTEGER")
                copies = Copies()  # anche i doppioni già in archivio
                for m in map(dict, self._db.execute("SELECT * FROM messages ORDER BY ts, id").fetchall()):
                    m["copy_of"] = copies.original(m)
                    copies.add(m)
                    if m["copy_of"] is not None:
                        self._db.execute("UPDATE messages SET copy_of = ? WHERE id = ?", (m["copy_of"], m["id"]))
            self._db.execute("CREATE INDEX IF NOT EXISTS messages_copy ON messages (copy_of) WHERE copy_of IS NOT NULL")
            self._db.execute("CREATE INDEX IF NOT EXISTS messages_sending ON messages (sending) WHERE sending IS NOT NULL")
            self._db.execute("CREATE TABLE IF NOT EXISTS sendings (id INTEGER PRIMARY KEY, event_id INTEGER, board_id TEXT,"
                             " ts REAL, text TEXT, targets TEXT, note TEXT, boards TEXT)")
            if "boards" not in {row["name"] for row in self._db.execute("PRAGMA table_info(sendings)")}:
                self._db.execute("ALTER TABLE sendings ADD COLUMN boards TEXT")  # prima un invio usava una scheda sola
            for table in ("messages", "stations"):
                if "network" not in {row["name"] for row in self._db.execute(f"PRAGMA table_info({table})")}:
                    self._db.execute(f"ALTER TABLE {table} ADD COLUMN network TEXT")
            if "network" not in {row["name"] for row in self._db.execute("PRAGMA table_info(event_positions)")}:
                self._db.execute("ALTER TABLE event_positions ADD COLUMN network TEXT")  # manca nei registri più vecchi
            if "devices" not in {row["name"] for row in self._db.execute("PRAGMA table_info(events)")}:
                self._db.execute("ALTER TABLE events ADD COLUMN devices TEXT")

    def add(self, message: Message) -> None:
        """Se è già arrivato per un'altra strada resta in archivio come copia: message.copy_of dice di quale."""
        with self._lock, self._db:
            copies = Copies()
            for m in self._db.execute("SELECT * FROM messages WHERE id > (SELECT max(id) FROM messages) - 2000 AND ts >= ? AND upper(sender) = ? ORDER BY ts, id",
                                      (message.ts - ECHO_SECONDS, message.sender.upper())):
                copies.add(m)
            data = asdict(message)
            data["copy_of"] = message.copy_of = copies.original(data)
            cur = self._db.execute(
                f"INSERT INTO messages ({', '.join(FIELDS)}) VALUES ({', '.join('?' * len(FIELDS))})",
                [data[f] for f in FIELDS])
            message.id = cur.lastrowid

    def delivery(self, board_id: str, radio_id: str, status: str, by: Optional[str] = None,
                 new_id: Optional[str] = None, internet: bool = False) -> bool:
        """Aggiorna lo stato di un messaggio inviato; False se non lo conosce o se lo stato non avanza."""
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT id, ts, status FROM messages WHERE board_id = ? AND direction = 'tx' AND radio_id = ?"
                " ORDER BY id DESC LIMIT 1", (board_id, radio_id)).fetchone()
            if row is None or time.time() - row["ts"] > STATUS_AGE:
                return False
            if row["status"] and DELIVERY.index(status) <= DELIVERY.index(row["status"]):
                return False
            self._db.execute("UPDATE messages SET radio_id = ?, status = ?, status_by = ?, status_ts = ?, status_net = ? WHERE id = ?",
                             (new_id or radio_id, status, by, time.time(), internet, row["id"]))
            return True

    def transmitted(self, board_id: str, radio_id: str, times: int) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE messages SET times = ? WHERE id = (SELECT max(id) FROM messages WHERE board_id = ? AND direction = 'tx' AND radio_id = ?)",
                             (times, board_id, radio_id))

    def new_sending(self, event_id: int, text: str, routes: Dict[str, str]) -> dict:
        """routes: apparato -> scheda."""
        with self._lock, self._db:
            number = self._db.execute("INSERT INTO sendings (event_id, board_id, ts, text, targets, note, boards) VALUES (?, ?, ?, ?, ?, '', ?)",
                                      (event_id, next(iter(routes.values())), time.time(), text, json.dumps(list(routes)), json.dumps(list(routes.values())))).lastrowid
        return self.sendings([number])[number]

    def drop_sending(self, number: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM sendings WHERE id = ?", (number,))

    def note_sending(self, number: int, note: str) -> None:
        with self._lock, self._db:
            self._db.execute("UPDATE sendings SET note = ? WHERE id = ?", (note, number))

    def sendings(self, numbers: List[int]) -> dict:
        with self._lock:
            rows = self._db.execute(f"SELECT * FROM sendings WHERE id IN {places(numbers)}", numbers).fetchall()
        out = {}
        for r in rows:
            targets = json.loads(r["targets"])
            out[r["id"]] = {**{k: r[k] for k in ("id", "event_id", "text", "note")}, "routes": dict(zip(targets, json.loads(r["boards"]) if r["boards"] else [r["board_id"]] * len(targets)))}
        return out

    def sent(self, numbers: List[int]) -> List[dict]:
        """I messaggi partiti per questi invii, dal primo all'ultimo."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT id, sending, board_id, recipient, status, status_by, times, ts FROM messages"
                                                      f" WHERE sending IN {places(numbers)} ORDER BY id", numbers)]

    def heard(self, members: List[str]) -> List[dict]:
        """Apparati degli operatori che hanno scritto, per scheda e provenienza."""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                f"SELECT board_id, upper(sender) AS id, max(ts) AS ts, ifnull(internet, 0) AS internet FROM (SELECT * FROM messages"
                f" ORDER BY id DESC LIMIT {SEARCHED}) WHERE direction = 'rx' AND {SENDER} IN {places(members)} GROUP BY 1, 2, 4", members)]

    def last(self, limit: int = 100) -> List[Message]:
        """Gli ultimi messaggi, dal più vecchio al più recente."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [Message(**dict(r)) for r in reversed(rows)]

    def filtered(self, chosen: Filter, calls: Iterable[str], since: float, limit: int = 100,
                 event: Optional[Event] = None) -> dict:
        """Ultimi messaggi ammessi dai filtri, quanti ne nascondono da `since` e i gruppi sentiti di recente."""
        own = sorted({base_call(call) for call in calls if call})
        base, args, view, view_args = chosen.sql(own)
        if event and chosen.view == "event":  # qui valgono gli operatori dell'evento, non gli altri filtri
            base, args = event.sql(own)
        ask, ask_args = event.pending(own) if event else ("0", [])
        # di un invio agli operatori si prende solo il primo messaggio: nella pagina è uno solo
        recent = ("(SELECT * FROM messages WHERE sending IS NULL OR id IN (SELECT min(id) FROM messages WHERE sending IS NOT NULL"
                  f" GROUP BY sending) ORDER BY id DESC LIMIT {SEARCHED})")
        first = recent.replace("WHERE sending IS NULL OR", f"WHERE copy_of IS NULL AND NOT ({TECHNICAL} AND {RECIPIENT} NOT IN {places(own)}) AND (sending IS NULL OR").replace(" ORDER BY id DESC", ") ORDER BY id DESC")  # senza i doppioni e i messaggi tecnici
        with self._lock:
            rows = self._db.execute(f"SELECT *, {ask} AS ask FROM {first} WHERE {base} AND {view} ORDER BY id DESC"
                                    " LIMIT ?", (*ask_args, *own, *args, *view_args, limit)).fetchall()
            hidden = self._db.execute(f"SELECT count(*) FROM {first} WHERE ts >= ? AND NOT {base}",
                                      (*own, since, *args)).fetchone()[0]
            groups = self._db.execute(f"SELECT recipient FROM {first} WHERE {TO_GROUP} GROUP BY recipient"
                                      " ORDER BY count(*) DESC LIMIT 30", own).fetchall()
            contacts = dict(self._db.execute(f"SELECT upper(sender) || iif(internet, ' net', '') AS device, max(ts) FROM {recent} WHERE {SENDER} IN"
                                             f" {places(event.members)} GROUP BY device", event.members)) if event else {}
            # la conferma di consegna la manda l'apparato del destinatario: è un contatto, anche se non dice che il messaggio è stato letto
            confirmed = dict(self._db.execute("SELECT upper(recipient) || iif(status_net, ' net', '') AS device, max(status_ts) FROM messages WHERE direction = 'tx'"
                                              " AND status = 'delivered' AND upper(status_by) = upper(recipient) AND status_ts IS NOT NULL AND ts >= ?"
                                              " GROUP BY device", (since - STATUS_AGE,))) if event else {}
            senders = self._db.execute(f"SELECT DISTINCT sender FROM {first} WHERE {ask}", (*own, *ask_args)).fetchall()
        for device, ts in confirmed.items():
            contacts[device] = max(ts, contacts.get(device, 0))
        messages = [dict(r) for r in reversed(rows)]
        for m in messages:
            m["ask"] = bool(m["ask"])
        self._paths(messages)
        return {"messages": messages, "hidden": hidden, "pending": len({base_call(r[0]) for r in senders}),
                "contacts": {c: ts for c, ts in contacts.items() if " " not in c},
                "contacts_net": {c.split()[0]: ts for c, ts in contacts.items() if " " in c},
                "confirmed": {c.split()[0]: ts for c, ts in sorted(confirmed.items(), key=lambda x: x[1])},
                "groups": [r[0] for r in groups]}

    # Terremoti e avvisi sui vulcani: stesso trattamento, una tabella ciascuno con i dati in JSON.
    # Non si cancellano: servono al registro degli eventi, anche mesi dopo.
    def save_quake(self, quake: Quake) -> None:
        self._save_item("quakes", quake)

    def quakes_since(self, ts: float) -> List[Quake]:
        return self._items_since("quakes", Quake, ts)

    def save_volcano(self, notice: Notice) -> None:
        self._save_item("volcanoes", notice)

    def volcanoes_since(self, ts: float) -> List[Notice]:
        return self._items_since("volcanoes", Notice, ts)

    def save_road(self, road: Road) -> None:
        self._save_item("roads", road)

    def roads_since(self, ts: float) -> List[Road]:
        return self._items_since("roads", Road, ts)

    def received_since(self, ts: float) -> list:
        """Messaggi ricevuti: per ricavarne ciò che una versione precedente non riconosceva."""
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT board_id, sender, text, ts, internet FROM messages WHERE direction = 'rx' AND ts >= ? ORDER BY ts", (ts,))]

    def _save_item(self, table: str, item) -> None:
        data = asdict(item)
        number = data.pop("id")
        with self._lock, self._db:
            if number is None:
                item.id = self._db.execute(f"INSERT INTO {table} (ts, data) VALUES (?, ?)", (item.ts, json.dumps(data))).lastrowid
            else:
                self._db.execute(f"UPDATE {table} SET ts = ?, data = ? WHERE id = ?", (item.ts, json.dumps(data), number))

    def _items_since(self, table: str, kind, ts: float) -> list:
        with self._lock:
            rows = self._db.execute(f"SELECT * FROM {table} WHERE ts >= ? ORDER BY ts", (ts,)).fetchall()
        return [kind(**json.loads(r["data"]), id=r["id"]) for r in rows]

    def save_event(self, event: Event) -> None:
        values = (event.name, event.opened, event.closed, json.dumps(event.members), json.dumps(event.blocked),
                  json.dumps(event.devices))
        with self._lock, self._db:
            if event.id is None:
                event.id = self._db.execute("INSERT INTO events (name, opened, closed, members, blocked, devices)"
                                            " VALUES (?, ?, ?, ?, ?, ?)", values).lastrowid
            else:
                self._db.execute("UPDATE events SET name = ?, opened = ?, closed = ?, members = ?, blocked = ?, devices = ?"
                                 " WHERE id = ?", (*values, event.id))

    def event_step(self, event_id: int, action: str, calls: Iterable[str]) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO event_steps (event_id, ts, action, calls) VALUES (?, ?, ?, ?)",
                             (event_id, time.time(), action, " ".join(calls)))

    def event_position(self, event_id: int, station: str, ts: float, lat: float, lon: float, network: str) -> None:
        with self._lock, self._db:  # la stessa posizione sentita da due schede conta una volta
            self._db.execute("INSERT OR IGNORE INTO event_positions (event_id, station, ts, lat, lon, network)"
                             " VALUES (?, ?, ?, ?, ?, ?)", (event_id, station, ts, lat, lon, network))

    def save_track(self, station: str, internet: bool, point) -> None:
        self.save_tracks([(station, internet, point)])

    def save_tracks(self, rows: List[tuple]) -> None:
        """Tutti in una volta: una scrittura per punto sulla scheda SD è lenta."""
        with self._lock, self._db:
            self._db.executemany("INSERT OR REPLACE INTO tracks (station, internet, ts, until, lat, lon) VALUES (?, ?, ?, ?, ?, ?)",
                             [(s, int(net), p.ts, p.until, p.lat, p.lon) for s, net, p in rows])

    def track_points(self, since: float) -> List[tuple]:
        with self._lock:
            return [tuple(r) for r in self._db.execute("SELECT station, internet, ts, until, lat, lon FROM tracks WHERE until >= ? ORDER BY ts", (since,))]

    def old_positions(self, since: float) -> List[tuple]:
        """Solo la prima volta, quando i percorsi non esistono ancora: le posizioni già nel registro degli eventi."""
        if not self._tracks_new:
            return []
        self._tracks_new = False
        with self._lock:
            return [tuple(r) for r in self._db.execute("SELECT station, network, ts, lat, lon FROM event_positions WHERE ts >= ? ORDER BY ts", (since,))]

    def event_steps(self, event_id: int) -> List[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute("SELECT * FROM event_steps WHERE event_id = ? ORDER BY id", (event_id,))]

    def event_positions(self, event_id: int) -> List[dict]:
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT * FROM event_positions WHERE event_id = ? ORDER BY ts, station", (event_id,))]

    def positions_between(self, event_id: int, since: float, until: float) -> List[dict]:
        with self._lock:
            return [{**dict(r), "network": r["network"] or None} for r in self._db.execute("SELECT station, ts, lat, lon, network FROM event_positions WHERE event_id = ? AND ts >= ? AND ts < ?"
                                                      " ORDER BY ts, station", (event_id, since, until))]

    def position_days(self, event_id: int, zone) -> List[date]:
        """Giornate con posizioni nell'archivio attivo."""
        with self._lock:
            hours = self._db.execute("SELECT DISTINCT CAST(ts / 900 AS INTEGER) FROM event_positions WHERE event_id = ?", (event_id,)).fetchall()
        return sorted({datetime.fromtimestamp(r[0] * 900, zone).date() for r in hours})

    def last_positions(self, event_id: int) -> set:
        with self._lock:
            return {tuple(r) for r in self._db.execute("SELECT station, max(ts) FROM event_positions WHERE event_id = ? GROUP BY station", (event_id,))}

    def drop_positions(self, event_id: int, keys: List[tuple]) -> int:
        """Solo quelle già nell'archivio a giorni: vedi archive.py."""
        with self._lock, self._db:
            self._db.executemany("DELETE FROM event_positions WHERE event_id = ? AND station = ? AND ts = ?", [(event_id, *k) for k in keys])
        return len(keys)

    def save_point(self, point: Point) -> None:
        data = asdict(point)
        with self._lock, self._db:
            cur = self._db.execute(f"INSERT OR REPLACE INTO event_points ({', '.join(data)}) VALUES ({', '.join('?' * len(data))})", list(data.values()))
            point.id = cur.lastrowid

    def event_points(self, event_id: int) -> List[Point]:
        """Anche quelli tolti dalla mappa."""
        with self._lock:
            return [Point(**dict(r)) for r in self._db.execute("SELECT * FROM event_points WHERE event_id = ? ORDER BY id", (event_id,))]

    def shared_points(self, event_id: int) -> Dict[int, tuple]:
        """Per ogni punto: (numero uguale su tutte le postazioni, chi l'ha cambiato per ultimo, "" = da qui). Il numero nasce a caso la prima volta che serve."""
        with self._lock, self._db:
            rows = self._db.execute("SELECT p.id, s.uid, s.by FROM event_points p LEFT JOIN point_shared s ON s.point_id = p.id WHERE p.event_id = ?", (event_id,)).fetchall()
            out = {r[0]: (r[1] or random.randrange(36 ** 5, 36 ** 6), r[2] or "") for r in rows}
            self._db.executemany("INSERT INTO point_shared (point_id, uid, by) VALUES (?, ?, '')", [(r[0], out[r[0]][0]) for r in rows if r[1] is None])
        return out

    def share_point(self, point_id: int, uid: int, by: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO point_shared (point_id, uid, by) VALUES (?, ?, ?)", (point_id, uid, by))

    def event_keys(self, event: Event) -> List[tuple]:
        """Come si chiama l'evento qui e, dopo, sulle altre postazioni: (numero, ora di apertura)."""
        with self._lock:
            return [(event.id, int(event.opened)), *(tuple(r) for r in self._db.execute("SELECT number, opened FROM event_shared WHERE event_id = ? ORDER BY rowid", (event.id,)))]

    def share_event(self, event_id: int, key: tuple) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR IGNORE INTO event_shared (event_id, number, opened) VALUES (?, ?, ?)", (event_id, *key))

    def event_rivers(self, event_id: int) -> Dict[str, str]:
        """Idrometri seguiti da tutte le postazioni: codice e nome."""
        with self._lock:
            return {r["code"]: r["name"] for r in self._db.execute("SELECT code, name FROM event_rivers WHERE event_id = ? ORDER BY name, code", (event_id,))}

    def add_rivers(self, event_id: int, names: Dict[str, str]) -> None:
        with self._lock, self._db:
            self._db.executemany("INSERT OR IGNORE INTO event_rivers VALUES (?, ?, ?)", [(event_id, code, name) for code, name in names.items()])

    def remove_rivers(self, event_id: int, codes: Iterable[str]) -> None:
        with self._lock, self._db:
            self._db.executemany("DELETE FROM event_rivers WHERE event_id = ? AND code = ?", [(event_id, code) for code in codes])

    def has_message(self, board_id: str, sender: str, recipient: Optional[str], ts: float) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM messages WHERE ts = ? AND board_id = ? AND sender = ? AND coalesce(recipient, '') = ? LIMIT 1",
                                    (ts, board_id, sender, recipient or "")).fetchone() is not None

    def has_longer(self, sender: str, ts: float, start: str) -> bool:
        with self._lock:
            rows = self._db.execute("SELECT text FROM messages WHERE ts BETWEEN ? AND ? AND upper(sender) = ?", (ts - COPY_SECONDS, ts + COPY_SECONDS, sender.upper())).fetchall()
        return any(len(r[0]) > len(start) and _word(r[0]).startswith(_word(start)) for r in rows)

    def event_messages(self, senders: List[str], own: List[str], since: float, until: float) -> List[dict]:
        """Per il registro: senza limite di numero e con i diretti a noi di chiunque, anche bloccato."""
        with self._lock:
            messages = [dict(r) for r in self._db.execute(
                f"SELECT * FROM messages WHERE copy_of IS NULL AND ts BETWEEN ? AND ? AND (direction = 'tx' OR {SENDER} IN {places(senders)}"
                f" OR ({DIRECT} AND {RECIPIENT} IN {places(own)})) ORDER BY ts, id", (since, until, *senders, *own))]
        self._paths(messages)
        return messages

    def _paths(self, messages: List[dict]) -> None:
        """Aggiunge a ogni messaggio da dove è arrivato: prima via radio, poi da Internet. Segnale: quello della prima strada che lo dà."""
        by_id = {m["id"]: m for m in messages}
        for m in messages:
            m["paths"] = [{k: m[k] for k in ("board_id", "internet", "network", "ts", "rssi", "snr")}]
        numbers = list(by_id)
        with self._lock:
            for start in range(0, len(numbers), 500):
                some = numbers[start:start + 500]
                for r in self._db.execute(f"SELECT copy_of, board_id, internet, network, ts, rssi, snr FROM messages WHERE copy_of IN {places(some)} ORDER BY id", some):
                    path = dict(r)
                    by_id[path.pop("copy_of")]["paths"].append(path)
        for m in messages:
            ours = m["direction"] == "tx"  # la prima strada di un nostro messaggio è quella da cui è partito
            m["paths"][ours:] = sorted(m["paths"][ours:], key=lambda p: (bool(p["internet"]), p["ts"]))
            if not ours:
                m["rssi"], m["snr"] = next(((p["rssi"], p["snr"]) for p in m["paths"] if p["rssi"] is not None), (None, None))

    def events(self) -> List[Event]:
        """Tutti gli eventi, dal più recente."""
        with self._lock:
            rows = self._db.execute("SELECT * FROM events ORDER BY id DESC").fetchall()
            steps = self._db.execute("SELECT * FROM event_steps ORDER BY id").fetchall()
        events = [Event(**{**dict(r), "members": json.loads(r["members"]), "blocked": json.loads(r["blocked"]),
                           "devices": json.loads(r["devices"] or "{}")}) for r in rows]
        by_id = {e.id: e for e in events}
        for step in steps:
            if step["event_id"] in by_id and step["action"] in ("open", "add", "remove", "block", "device_new", "reopen"):
                by_id[step["event_id"]].start(step["action"], read_devices(step["calls"]), step["ts"])
        return events

    def settings(self) -> dict:
        with self._lock:
            return {r["key"]: json.loads(r["value"]) for r in self._db.execute("SELECT * FROM settings")}

    def last_known(self, name: str):
        """Ultimi dati presi da Internet: dopo un riavvio Internet può non esserci."""
        with self._lock:
            row = self._db.execute("SELECT data FROM last_known WHERE name = ?", (name,)).fetchone()
        return json.loads(row["data"]) if row else None

    def keep_known(self, name: str, data) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO last_known (name, data) VALUES (?, ?)", (name, json.dumps(data)))

    def save_settings(self, values: dict) -> None:
        with self._lock, self._db:
            self._db.executemany("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", [(k, json.dumps(v)) for k, v in values.items()])

    def add_weather(self, reading: Weather) -> None:
        data = asdict(reading)
        with self._lock, self._db:
            self._db.execute(f"INSERT INTO weather ({', '.join(WEATHER_FIELDS)}) VALUES"
                             f" ({', '.join('?' * len(WEATHER_FIELDS))})", [data[f] for f in WEATHER_FIELDS])

    def weather_since(self, ts: float) -> List[Weather]:
        with self._lock:
            rows = self._db.execute(f"SELECT {', '.join(WEATHER_FIELDS)} FROM weather WHERE ts >= ? ORDER BY ts",
                                    (ts,)).fetchall()
        return [Weather(**dict(r)) for r in rows]

    def forget_weather(self, before: float) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM weather WHERE ts < ?", (before,))

    def save_station(self, node: Node) -> None:
        data = asdict(node)
        if node.internet:  # la stessa stazione può arrivare dalla stessa scheda anche via radio: sono due righe
            data["board_id"] += NET
        with self._lock, self._db:
            self._db.execute(f"INSERT OR REPLACE INTO stations ({', '.join(STATION_FIELDS)}) VALUES"
                             f" ({', '.join('?' * len(STATION_FIELDS))})", [data[f] for f in STATION_FIELDS])

    def stations_since(self, ts: float) -> List[Node]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM stations WHERE last_seen >= ?", (ts,)).fetchall()
        return [Node(**{**dict(r), "board_id": r["board_id"].removesuffix(NET), "internet": r["board_id"].endswith(NET),
                        "own": bool(r["own"]), "located": r["last_seen"]}) for r in rows]

    def mark_internet(self, board_ids: Iterable[str]) -> None:
        """Dati scritti prima che si annotasse la provenienza: per queste schede vengono tutti da Internet."""
        with self._lock, self._db:
            for board_id in board_ids:
                self._db.execute("UPDATE messages SET internet = 1 WHERE board_id = ? AND internet IS NULL", (board_id,))
                self._db.execute("UPDATE OR REPLACE stations SET board_id = ? WHERE board_id = ?", (board_id + NET, board_id))

    def close(self) -> None:
        with self._lock:
            self._db.close()
