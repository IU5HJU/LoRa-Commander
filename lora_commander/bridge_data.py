"""Ponte: che cosa mettere nei bollettini. Centrale: che cosa farne. Il formato è in bulletin.py, la radio in drivers/bulletin.py."""
from __future__ import annotations

import re
import time
from types import SimpleNamespace
from typing import Dict, Optional

from . import dmr, quakes, roads, volcanoes
from .bulletin import MESSAGES, ROADS, WEATHER, Sheet
from .events import DMR, base
from .model import Message, Node, Weather
from .places import locator
from .sources import BRIDGE

# Voci che si scelgono con la spunta nella pagina Motore del ponte. Le altre stazioni sono molte e di base non partono.
CHOICES = {"event": "Evento: operatori, apparati seguiti e idrometri scelti", "operators": "Posizioni degli operatori", "dmr": "Radio DMR: ID, nome, posizione, ultime 24 ore", "messages": "Messaggi degli operatori, ultime 12 ore",
           "points": "Punti messi a mano sulla mappa", "roads": "Strade", "rivers": "Fiumi e soglie", "weather": "Meteo delle stazioni", "volcanoes": "Vulcani",
           "quakes": "Terremoti da M 2,5, ultimo giorno", "stations": "Altre stazioni sentite nell'ultima ora"}
OFF = ["stations"]
HEARD = 3 * 3600  # operatori e meteo più vecchi non servono
MESSAGES_AGE, MESSAGES_MOST = 12 * 3600, 40
RADIOS_AGE = 86400
REMOVED = 7 * 86400  # per quanto si ripete che un punto è stato tolto
STATIONS_MOST, WEATHER_MOST, ROADS_MOST, QUAKES_MOST = 150, 100, 40, 15
TECHNICAL = re.compile(r"(?:PARM|UNIT|EQNS|BITS)\.")


def checked(off) -> list:
    if not isinstance(off, list) or not all(isinstance(x, str) and x in CHOICES for x in off):
        raise ValueError("elenco delle voci non valido")
    return sorted(set(off))


def _stations(nodes, wanted, since: float) -> list:
    """(nominativo, lat, lon, sentito, ora della posizione): di ogni apparato il contatto e la posizione più recenti, da qualunque scheda."""
    found: Dict[str, list] = {}
    for n in nodes:
        if n.last_seen < since or not wanted(n):
            continue
        one = found.setdefault(n.node_id.upper(), [n.node_id.upper(), None, None, 0.0, 0.0])
        one[3] = max(one[3], n.last_seen)
        if n.lat is not None and (n.located or n.last_seen) > one[4]:
            one[1], one[2], one[4] = n.lat, n.lon, n.located or n.last_seen
    return sorted(map(tuple, found.values()), key=lambda s: -s[3])


def collect(hub, all_kinds: bool = False) -> dict:
    """Ciò che è arrivato da un altro ponte non si rimanda. Le radio DMR partono complete, ma senza frequenze."""
    now, off = time.time(), () if all_kinds else set(hub.bulletin_off)
    with hub.lock:
        event, events, nodes = hub.event, list(hub.events), [n for n in hub.nodes.values() if n.network != BRIDGE and not n.own and not dmr.is_board(n.board_id)]
        radios = [n for n in hub.nodes.values() if dmr.is_board(n.board_id) and now - n.last_seen < RADIOS_AGE]
        readings = [w for w in hub.weather.values() if w.network != BRIDGE and now - w.ts < HEARD]
        shaken, notices, streets = ([i for i in x if not any(o.get("bridge") for o in i.origins)] for x in (hub.quakes, hub.volcanoes, hub.roads))
    automatic = hub.weather_stations()
    mine = lambda n: bool(event) and hub.counts(event, n.board_id, n.node_id, automatic)
    out = {}
    def add(name, make):
        if name not in off:
            out[name] = make()
    last = event or next((e for e in events if e.closed and now - e.closed < 86400), None)
    add("event", lambda: [Sheet(last.id, last.opened, last.name, {c: list(last.devices.get(c, [])) for c in last.members}, list(hub.store.event_rivers(last.id)), last.closed is not None)] if last else [])
    add("operators", lambda: _stations(nodes, mine, now - HEARD))
    add("dmr", lambda: _radios(hub, radios, event))
    add("messages", lambda: _messages(hub, event, now) if event else [])
    add("points", lambda: [p for p in hub.store.event_points(event.id) if not p.removed or now - p.removed < REMOVED] if event else [])
    add("roads", lambda: sorted((r for r in streets if now - r.ts < roads.ON_MAP), key=lambda r: (-r.level, -r.ts))[:ROADS_MOST])
    add("rivers", hub.rivers.get)
    add("weather", lambda: _weather(hub, readings, nodes))
    add("volcanoes", lambda: volcanoes.current(notices, hub.vona.get()))
    def strong():
        found = quakes.merged(shaken, hub.feed.get())
        return [q for q in found if now - q.ts < 86400 and q.mag >= 2.5 and q.lat is not None][:QUAKES_MOST]
    add("quakes", strong)
    add("stations", lambda: _stations(nodes, lambda n: n.lat is not None and not mine(n), now - 3600)[:STATIONS_MOST])
    return out


def _radios(hub, nodes, event) -> list:
    """Le radio sentite, e quelle dell'evento che non si sono sentite: chi legge deve sapere che ci sono, e come si chiamano."""
    out, networks = {}, hub.dmr["networks"]
    for n in nodes:
        network = hub.network_of(n.board_id)
        if network:
            call = hub.device(n.board_id, n.node_id)
            out[call] = (call, n.lat, n.lon, n.last_seen, n.located or n.last_seen, network["radios"].get(n.node_id) or hub.dmr_call(network, n.node_id), network["group"])
    for call in event.members if event else ():
        found = DMR.fullmatch(call)
        network = found and call not in out and next((n for n in networks if dmr.member(n, found[1]) == call), None)
        if network:
            out[call] = (call, None, None, 0, 0, network["radios"].get(found[1], ""), network["group"])
    return sorted(out.values(), key=lambda r: -r[3])


def _messages(hub, event, now: float) -> list:
    calls = sorted({base(getattr(b.driver, "callsign", "")) for b in hub.boards.values()} - {""})
    out = []
    for m in hub.store.event_messages(event.members, calls, now - MESSAGES_AGE, now):
        ours = m["direction"] == "tx" or base(m["sender"]) in event.members or base(m["recipient"]) in event.members
        if ours and m["network"] != BRIDGE and not dmr.is_board(m["board_id"]) and not TECHNICAL.match(m["text"]):
            out.append(SimpleNamespace(ts=m["ts"], sender=m["sender"], recipient=m["recipient"], text=m["text"]))
    return out[-MESSAGES_MOST:]


def _weather(hub, readings, nodes) -> list:
    """Come nella pagina: senza una posizione una misura non serve."""
    spots, best = {n.node_id.upper(): (n.lat, n.lon) for n in nodes if n.internet and n.lat is not None}, {}
    for w in readings:
        call = w.station.upper()
        place = (spots.get(call) if w.internet else None) or hub.located.get(call) or hub.positions.get(call) or (locator(w.place) or (None, None))[:2]
        key = (call, w.place)
        if place[0] is not None and (key not in best or best[key][0].ts < w.ts):
            best[key] = (w, *place)
    return sorted(best.values(), key=lambda x: -x[0].ts)[:WEATHER_MOST]


# ---- centrale

def radio_name(call: str, radio: dict) -> str:
    """Come dmr.label."""
    return " ".join(filter(None, [radio["group"] and radio["group"] + " ·", re.sub(r".*DMR(\d+).*", r"\1", call), radio["name"]]))


def radio_key(station: str) -> str:
    """La stessa radio DMR può essere abbinata a un operatore da una parte sola: conta l'ID."""
    return re.sub(r"^.+-(?=DMR\d)", "", station.upper())


def deliver(board, central) -> None:
    """Ciò che è appena arrivato entra nel programma come se lo portasse una scheda. Fiumi, terremoti, vulcani e punti si leggono in hub.snapshot."""
    hub = board.hub
    for call, data in [*list(central.operators.items()), *list(central.stations.items()), *((c, r) for c, r in list(central.radios.items()) if r["ts"])]:
        known, located = hub.nodes.get((board.id, call, True)), data.get("located") or data["ts"]
        node = lambda ts, lat, lon: board.node(Node(board.id, call, name=radio_name(call, data) if "group" in data else call, last_seen=ts, lat=lat, lon=lon, internet=True, network=BRIDGE))
        if known and known.last_seen >= data["ts"]:
            continue
        if data["lat"] is not None and located < data["ts"]:  # la posizione è più vecchia del contatto
            if not known or (known.located or 0) < located:
                node(located, data["lat"], data["lon"])
            node(data["ts"], None, None)
        else:
            node(data["ts"], data["lat"], data["lon"])
    fresh, central.fresh = central.fresh, []
    for kind, name in fresh:
        if kind == WEATHER and name in central.weather:
            w = central.weather[name]
            board.weather(Weather(board.id, w["station"], "text" if w["place"] else "sensor", w["ts"], w["place"], internet=True, network=BRIDGE, **w["values"]))
        elif kind == MESSAGES and name in central.messages:
            m = central.messages[name]
            if not hub.store.has_message(board.id, m["sender"], m["recipient"], m["ts"]):
                hub.store.add(Message(board.id, "rx", m["sender"], m["text"], m["recipient"], m["ts"], internet=True, network=BRIDGE))
        elif kind == ROADS and name in central.roads:
            r = central.roads[name]
            road = roads.from_text(BRIDGE, central.bridge, r["text"], r["ts"], hub.zone)
            if road:
                for origin in road.origins:
                    origin["bridge"] = True
                board.road(road, internet=True)


def _origin(board_id: str, bridge: str, ts: float, who: str = "") -> list:
    return [{"network": (who + ", " if who else "") + "dal ponte " + bridge, "station": "", "ts": ts, "internet": True, "bridge": True, "board": board_id}]


def shaken(board_id: str, central, now: float) -> list:
    return [quakes.Quake(q["ts"], q["mag"], q["depth"], q["place"], q["lat"], q["lon"], drill=q.get("drill", False), time_known=q.get("time_known", True), origins=_origin(board_id, central.bridge, q["ts"]))
            for q in list(central.quakes.values()) if q["ts"] > now - quakes.SHOWN]


def notices(board_id: str, central) -> list:
    return [volcanoes.Notice(v["ts"], v["volcano"], v["color"], v["kind"], v["lat"], v["lon"], v["time_known"], v["drill"], origins=_origin(board_id, central.bridge, v["ts"]))
            for v in list(central.volcanoes.values())]


def points(central) -> list:
    """Punti dell'evento del ponte: qui si guardano, si cambiano là."""
    e = central.event
    return [{"id": f"ponte-{n[0]}.{n[1]}", "kind": p["kind"], "name": p["name"], "note": p["note"], "lat": p["lat"], "lon": p["lon"], "created": p["ts"], "changed": None, "bridge": central.bridge}
            for n, p in list(central.points.items()) if not p["removed"] and not (e and (e["closed"] or e["key"][0] != n[0]))]


def event_state(central, event, rivers: Dict[str, str]) -> Optional[dict]:
    """L'evento del ponte, e che cosa manca al nostro per essere uguale."""
    e = central.event
    if not e:
        return None
    members, codes = list(e["seen"]), list(e["rivers"])
    return {"name": e["name"], "opened": e["key"][1], "closed": e["closed"], "members": members, "rivers": len(codes), "heard": e["ts"],
            "new_members": [c for c in members if not event or c not in event.members and c not in event.blocked],
            "new_rivers": [c for c in codes if c not in rivers]}
