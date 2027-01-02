"""Nucleo: tiene le schede, le riconnette se cadono, raccoglie nodi e messaggi."""
from __future__ import annotations

import json
import logging
import re
import secrets
import shutil
import threading
import time
from dataclasses import asdict, fields, replace
from datetime import date
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

from .drivers import DRIVERS, Driver
from .model import Message, Node, Weather
from .storage import Store
from .cat import Cat
from .drivers.aprs import DESTINATION, AprsDriver
from .drivers.base import NotConnected
from .drivers.bulletin import ROLES, BulletinDriver
from . import bulletin_radio
from .drivers.dmr import DmrDriver, Tuner
from .clock import Clock
from .events import DMR, Event, base, read_devices
from .archive import Archive, days
from .report import event_report
from .filters import Filter
from .bulletin import KINDS, LIMITS, RIVERS, WEATHER
from .multisend import MultiSend, recipients
from .internet import AGAIN, EVERY, Link
from . import afsk, airband, aprs, backup, beacon, bridge_data, correction, direwolf, dmr, metar, points, quakes, radio, rivers, roads, settings, ships, sources, tracks, volcanoes, weathermap
from .places import locator
from .sources import BRIDGE
from .radioid import RadioId
from .weather import alert, from_text

STATION_AGE = 7 * 86400  # stazioni che si ritrovano dopo un riavvio
WEATHER_AGE = 86400  # misure meteo più vecchie non si mostrano
WEATHER_KEEP = 30 * 86400  # e dopo questo tempo si cancellano dall'archivio
POSITION_KEEP = 90 * 86400  # una posizione vale per il meteo anche se la stazione non la ripete da tempo
NEWER = 300  # secondi: sotto, la posizione via radio e quella da Internet sono lo stesso annuncio
INTERNET_AGE = 3 * 3600  # le stazioni sentite da Internet sono molte: si tengono poco e solo in memoria
COVERED = 2400  # un operatore di cui l'altra postazione parla da meno di così è seguito: i bollettini sono ogni 15 minuti
SAVE_SECONDS = 600  # la posizione di una stazione ferma si riscrive al massimo ogni 10 minuti

log = logging.getLogger("lora_commander")


def bridged(item) -> bool:
    """Terremoto, avviso o strada arrivati anche con i bollettini."""
    return any(o.get("bridge") for o in item.origins)


class Board:
    def __init__(self, hub: "Hub", board_id: str, name: str, driver: Driver):
        self.hub, self.id, self.name, self.driver = hub, board_id, name, driver
        self.status, self.error = "connecting", ""
        self.last_contact: Optional[float] = None
        self.sending = threading.Lock()  # la conferma può arrivare prima che il messaggio sia nell'archivio

    def network(self, internet: bool, name: Optional[str] = None) -> str:
        """Provenienza da mostrare; name è la rete di chi trasmette, se il dato la dice."""
        return (name or self.driver.network) + (" (Internet)" if internet and (name or not self.driver.internet) else "")

    # Sink usato dal driver
    def online(self) -> None:
        self.status, self.error = "online", ""
        self.last_contact = time.time()

    def node(self, node: Node) -> None:
        with self.hub.lock:
            node.internet = node.internet or self.driver.internet
            key = (node.board_id, node.node_id, node.internet)
            previous = self.hub.nodes.get(key)
            node.located = node.last_seen if node.lat is not None else None
            if previous:  # un messaggio non porta la posizione: si tiene quella già nota
                for f in fields(Node):
                    if getattr(node, f.name) is None:
                        setattr(node, f.name, getattr(previous, f.name))
            self.hub.nodes[key] = node
            self.hub.name_radio(node)
            event = self.hub.event
            operator = event and self.hub.counts(event, node.board_id, node.node_id)
            # Da Internet contano solo gli operatori dell'evento: le altre stazioni non vanno in archivio.
            if node.lat is not None and node.located == node.last_seen:  # la posizione è arrivata adesso, non è quella di prima
                self.hub.tracks.add(self.hub.device(node.board_id, node.node_id), node.internet and node.network != BRIDGE, node.located, node.lat, node.lon, keep=bool(not node.internet or operator))
            if node.lat is None or (node.internet and not operator):
                return
            if not node.internet:
                self.hub.located[node.node_id.upper()] = (node.lat, node.lon)
            saved = self.hub.saved.get(key)
            if saved and saved[:2] == (node.lat, node.lon) and node.last_seen - saved[2] < SAVE_SECONDS:
                return
            self.hub.saved[key] = (node.lat, node.lon, node.last_seen)
            if operator:
                self.hub.keep_position(event, node)
        self.hub.store.save_station(node)

    def message(self, message: Message) -> None:
        message.ts = message.ts or time.time()
        message.internet = bool(message.internet or self.driver.internet)
        network = self.network(message.internet, message.network)
        self.hub.store.add(message)
        if message.direction == "rx":
            reading = from_text(message.board_id, message.sender, message.text, message.ts)
            if reading:
                reading.internet, reading.network = message.internet, message.network
                self.weather(reading)
            quake = quakes.from_text(network, message.sender, message.text, message.ts, self.hub.zone)
            if quake:
                self.quake(quake, message.internet)
            for notice in volcanoes.from_text(network, message.sender, message.text, message.ts, self.hub.zone):
                self.volcano(notice, message.internet)
            road = roads.from_text(network, message.sender, message.text, message.ts, self.hub.zone)
            if road:
                self.road(road, message.internet)

    def quake(self, quake: quakes.Quake, internet: bool = False) -> None:
        self._natural(quakes, self.hub.quakes, quake, self.hub.store.save_quake, internet)

    def volcano(self, notice: volcanoes.Notice, internet: bool = False) -> None:
        self._natural(volcanoes, self.hub.volcanoes, notice, self.hub.store.save_volcano, internet)

    def road(self, road: roads.Road, internet: bool = False) -> None:
        self._natural(roads, self.hub.roads, road, self.hub.store.save_road, internet)

    def _natural(self, kind, items: list, item, save, internet: bool) -> None:
        for origin in item.origins:
            origin["board"] = self.id
            if internet or self.driver.internet:
                origin["internet"] = True
        with self.hub.lock:
            for i, known in enumerate(items):
                if known.radio == item.radio and kind.same(known, item):  # già segnalato: si aggiunge solo la provenienza
                    item = items[i] = kind.joined(known, item)
                    break
            else:
                items.append(item)
            save(item)

    def bulletin(self, central, complete: bool = False) -> None:
        bridge_data.deliver(self, central)
        self.hub.merge_points()
        self.hub.keep_bulletins(self.driver, complete)

    def network_time(self, ts: float) -> None:
        self.hub.clock.network_time(ts)

    def weather(self, reading: Weather) -> None:
        reading.internet = reading.internet or self.driver.internet
        key = (reading.board_id, reading.station, reading.source, reading.place, reading.internet)
        with self.hub.lock:
            self.hub.weather[key] = reading
        if reading.internet:
            return
        self.hub.store.add_weather(reading)
        if reading.ts - self.hub.cleaned > 86400:
            self.hub.cleaned = reading.ts
            self.hub.store.forget_weather(reading.ts - WEATHER_KEEP)

    def delivery(self, radio_id: str, status: str, by: Optional[str] = None, new_id: Optional[str] = None,
                 internet: bool = False) -> None:
        with self.sending:
            self.hub.store.delivery(self.id, radio_id, status, by, new_id, internet or self.driver.internet)

    def transmitted(self, radio_id: str, times: int) -> None:
        with self.sending:
            self.hub.store.transmitted(self.id, radio_id, times)

    def supervise(self, stop: threading.Event, first_delay: float, max_delay: float) -> None:
        delay = first_delay
        while not stop.is_set():
            self.status = "connecting"
            started = time.monotonic()
            try:
                self.driver.run(self, stop)
                reason = "collegamento chiuso"
            except Exception as exc:  # un driver guasto non deve fermare le altre schede
                reason = str(exc) or type(exc).__name__
                log.warning("scheda %s: %s", self.id, reason)
            if stop.is_set():
                break
            self.status, self.error = "offline", reason
            if time.monotonic() - started > max_delay:
                delay = first_delay
            stop.wait(delay)
            delay = min(delay * 2, max_delay)
        self.status = "offline"


class Hub:
    def __init__(self, boards: Iterable[dict], store: Store, first_delay: float = 1.0, max_delay: float = 60.0,
                 positions: Optional[dict] = None, zone: str = "Europe/Rome", radio_file: Optional[Path] = None,
                 radioid_file: Optional[Path] = None, archive: Optional[Path] = None, probe=None):
        self.store = store
        self.lock, self.ptt_test = threading.Lock(), threading.Lock()
        self.nodes: Dict[Tuple[str, str, bool], Node] = {}
        self.boards: Dict[str, Board] = {}
        self.saved: Dict[Tuple[str, str, bool], tuple] = {}
        self.weather: Dict[tuple, Weather] = {}
        self.cleaned = 0.0
        self.located: Dict[str, tuple] = {}  # ultima posizione di ogni nominativo, da qualunque scheda
        self.positions = {}  # messe a mano nel config, per chi non trasmette la sua
        for call, place in (positions or {}).items():
            lat, lon = map(float, place)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError(f"posizione di {call} non valida")
            self.positions[call.upper()] = (lat, lon)
        self.events = store.events()
        self.tracks = tracks.Tracks(store, time.time())
        old = store.old_positions(time.time() - tracks.KEEP)
        for station, network, ts, lat, lon in old:
            self.tracks.add(station, not network or network.endswith("(Internet)"), ts, lat, lon, keep=False)  # provenienza non annotata: non si dice "via radio"
        if old:
            store.save_tracks([(*key, p) for key, found in self.tracks.points.items() for p in found])
        self.multi = MultiSend(self)
        self.settings = {**settings.DEFAULTS, **{k: v for k, v in store.settings().items() if k in settings.DEFAULTS}}
        self.radio = {**radio.DEFAULT, **(store.settings().get("radio") or {})}
        self.radio_file, self.cards = radio_file, radio.cards
        self.cat = Cat(store.settings().get("cat"), self.save_cat, ptt=lambda: self.radio["port"])
        self.dmr = dmr.load(store.settings().get("dmr"))
        self.beacon, self.beacon_last = beacon.load(store.settings().get("beacon")), store.settings().get("beacon_last") or 0.0
        self.beacon_next, self.beacon_error, self.beacon_by = self.beacon_last + self.beacon["every"] * 60, "", []
        self.radioid = RadioId(radioid_file)
        self.dmr_lock, self.tuner = threading.Lock(), None
        self.airband = airband.Listener(self.metar, self._lend_dongle, self._return_dongle, self._ship, self._keep_ships)
        self._fields: Dict[tuple, dict] = {}  # mappe meteo già calcolate
        self.clock = Clock()
        self.quakes = store.quakes_since(time.time() - quakes.SHOWN)
        self.feed = quakes.Feed(keep=self._keeper("terremoti"))
        self.volcanoes = store.volcanoes_since(time.time() - volcanoes.KEEP)
        self.roads = store.roads_since(time.time() - roads.KEEP)
        self.vona = quakes.Feed(volcanoes.download, volcanoes.EVERY, self._keeper("vulcani"))
        self.rivers = quakes.Feed(rivers.download, rivers.EVERY, self._keeper("fiumi"))
        self.metars = quakes.Feed(correction.download, correction.EVERY, self._keeper("metar"))
        self.errors, self.learned = correction.Errors(), None  # learned: l'ora dei METAR già usati
        try:
            self.errors = correction.Errors(store.last_known("errori"))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            log.warning("errori delle stazioni non leggibili: %s", error)
        self.fleet, self.fleet_saved = ships.Fleet(), time.time()
        try:
            self.fleet = ships.Fleet(store.last_known("navi"))
        except (ValueError, TypeError, KeyError, AttributeError) as error:
            log.warning("navi non leggibili: %s", error)
        for feed, name, kind in ((self.feed, "terremoti", quakes.Quake), (self.vona, "vulcani", volcanoes.Notice), (self.rivers, "fiumi", rivers.River), (self.metars, "metar", Weather)):
            try:
                saved = store.last_known(name)
                if saved:
                    feed.items, feed.time = [kind(**item) for item in saved["items"]], saved["time"]
            except (ValueError, TypeError, KeyError) as error:  # salvati da un'altra versione
                log.warning("%s salvati non leggibili: %s", name, error)
        self.sources_off, self.bulletin_off = list(store.settings().get("sources_off") or []), list(store.settings().get("bulletin_off", bridge_data.OFF))
        self.bulletins_live, self.bulletins_kept = store.settings().get("bulletins_live") is True, 0.0
        self.probe, self.link = probe, Link(store.last_known("internet"))  # probe() dice se c'è Internet; senza, non si controlla
        self.river_held: Dict[str, int] = {}
        self.zone = ZoneInfo(zone)  # per gli orari del registro: quella del Raspberry può essere un'altra
        self.archive = Archive(archive, store, self.zone) if archive else None
        self.archive_error = ""
        self._delays = (first_delay, max_delay)
        self._stop, self.started = threading.Event(), False
        self._threads = []
        for cfg in boards:
            if cfg.get("enabled") is False:  # preparata nel config ma non ancora in uso
                continue
            board_id = str(cfg.get("id", ""))
            if not board_id or board_id in self.boards or dmr.is_board(board_id):
                raise ValueError(f"id di scheda mancante, ripetuto o riservato: {board_id!r}")
            if cfg.get("driver") not in DRIVERS:
                raise ValueError(f"scheda {board_id}: driver sconosciuto {cfg.get('driver')!r}")
            driver = DRIVERS[cfg["driver"]](board_id, cfg.get("options", {}))
            if cfg.get("network"):  # per esempio "LoRa APRS" per una scheda collegata con lo stesso driver
                driver.network = str(cfg["network"])
            self.boards[board_id] = Board(self, board_id, str(cfg.get("name", board_id)), driver)
        self.boards.update(self._dmr_boards({}))
        try:
            self.apply_radio()
        except (ValueError, OSError) as exc:  # una radio sbagliata non deve fermare tutto il resto
            log.warning("radio: %s; resta in sola ricezione", exc)
            self.radio = {**self.radio, "tx": False}
        if not self.roads:  # avvisi arrivati prima che il programma li riconoscesse
            for m in store.received_since(time.time() - roads.KEEP):
                board = self.boards.get(m["board_id"])
                road = board and roads.from_text(board.network(bool(m["internet"])), m["sender"], m["text"], m["ts"], self.zone)
                if road:
                    board.road(road, bool(m["internet"]))
        self.bulletin_lock, self.bulletin_stop, self.bulletin_thread = threading.Lock(), threading.Event(), None
        self.bulletin_file = radio_file.with_name(bulletin_radio.FILE) if radio_file else None
        known = next((b for b in self.boards.values() if isinstance(b.driver, BulletinDriver)), None)
        self.bulletin_id = known.id if known else "bollettini"
        self.bulletin_radio = bulletin_radio.from_options(known.driver.options) if known else dict(bulletin_radio.DEFAULT)
        try:
            saved = bulletin_radio.load(self.bulletin_file) if self.bulletin_file else None
            if saved:  # la pagina Motore vale più del config.json
                self.boards.pop(self.bulletin_id, None)
                self.bulletin_radio = saved
                if saved["role"] != "off":
                    self.boards[self.bulletin_id] = self._bulletin_board(saved)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:  # non deve fermare tutto il resto
            log.warning("radio dei bollettini spenta: %s", error)
            self.bulletin_radio = {**bulletin_radio.DEFAULT}
        self._link_bulletins()
        aprs_boards = [b.driver for b in self.boards.values() if isinstance(b.driver, AprsDriver)]
        for driver in aprs_boards:
            driver.peers = aprs_boards
            if driver.options.get("audio"):
                driver.beacon, driver.beacon_heard = self._beacon_due, self._beacon_heard
        store.mark_internet([b.id for b in self.boards.values() if b.driver.internet])
        now = time.time()
        for node in sorted(store.stations_since(now - POSITION_KEEP), key=lambda n: n.last_seen):
            if not node.internet:
                self.located[node.node_id.upper()] = (node.lat, node.lon)
            if node.board_id in self.boards and now - node.last_seen < STATION_AGE:
                self.nodes[node.board_id, node.node_id, node.internet] = node
        self._name_dmr()
        for w in store.weather_since(now - WEATHER_AGE):
            if w.board_id == airband.BOARD:
                self._airport(w.station)
            if w.board_id in self.boards or w.board_id == airband.BOARD:
                self.weather[w.board_id, w.station, w.source, w.place, False] = w
        for board in self.boards.values():  # ciò che era già arrivato si rivede subito, senza aspettare il prossimo bollettino
            if getattr(board.driver, "central", None):
                bridge_data.deliver(board, board.driver.central)

    def apply_radio(self) -> None:
        """La radio scelta vale per la scheda con l'audio; Dire Wolf la legge da radio.json e si riavvia da solo."""
        tx = False
        for board in self.boards.values():
            if board.driver.options.get("audio"):
                board.driver.use(self.radio["tx"])
                tx = self.radio["tx"]
        self.cat.lend(tx and self.radio["ptt"] == "CAT")
        if self.radio_file:
            text = json.dumps({**self.radio, "cat": self.cat.config})
            if not self.radio_file.exists() or self.radio_file.read_text(encoding="utf-8") != text:
                new = self.radio_file.with_suffix(".new")
                new.write_text(text, encoding="utf-8")
                new.replace(self.radio_file)

    def network_of(self, board_id: str) -> Optional[dict]:
        """La rete DMR di una scheda; None per le altre schede e per le reti tolte."""
        return next((n for n in self.dmr["networks"] if dmr.board_id(n) == board_id), None) if dmr.is_board(board_id) else None

    def _name_dmr(self) -> None:
        """Gruppo e nomi possono cambiare: vale anche per le radio già sentite."""
        for node in self.nodes.values():
            self.name_radio(node)

    def name_radio(self, node: Node) -> None:
        network = self.network_of(node.board_id)
        if network:
            node.name = dmr.label(network, node.node_id, self.dmr_call(network, node.node_id))

    def dmr_call(self, network: dict, radio: str) -> str:
        """Di quale radioamatore è la radio. Su una rete civile lo dice solo il nome scritto a mano: gli ID possono coincidere per caso."""
        return dmr.call_of(network["radios"].get(radio, "")) or (self.radioid.call(radio) if network["kind"] == "ham" else "")

    def device(self, board_id: str, node_id: str, event: Optional[Event] = None) -> str:
        """Il nome con cui una stazione conta nell'evento. Una radio DMR conta con il suo ID (DMR1234); solo se è di un radioamatore
        vale come suo apparato (N0CALL-DMR1234), a meno che non sia già nell'evento da sola."""
        network = self.network_of(board_id)
        if not network:
            return node_id
        alone, event = dmr.member(network, node_id), event or self.event
        call = self.dmr_call(network, node_id)
        return f"{call}-{alone}" if call and not (event and alone in event.members) else alone

    def change_dmr(self, data: dict) -> None:
        """Le reti da ricevere. Chi manca dall'elenco si toglie. Le radio di una rete che si spegne escono dalla mappa e dall'evento."""
        with self.dmr_lock:
            old, new = self.dmr, dmr.checked(self.dmr, data)
            if new["on"] and not dmr.program():
                raise ValueError("dsd-fme non è installato: le istruzioni sono in docs/dmr.md")
            if new["on"] and any(n["on"] and n["weak"] for n in new["networks"]) and not dmr.program("dmr-ricevi"):
                raise ValueError("per il segnale debole serve dmr-ricevi: le istruzioni sono in docs/dmr.md")
            self.store.save_settings({"dmr": new})
            heard = [[(n["id"], n["frequency"], n["weak"]) for n in s["networks"] if s["on"] and n["on"]] for s in (old, new)]
            if heard[0] == heard[1]:  # solo nomi, o reti che non si ricevono: la ricezione non si interrompe
                with self.lock:
                    self.dmr = new
                    self._name_dmr()
                return
            self._stop_dmr()
            with self.lock:
                self.dmr = new
                kept = self._dmr_boards({k: b for k, b in self.boards.items() if dmr.is_board(k)})
                self.boards = {**{k: b for k, b in self.boards.items() if not dmr.is_board(k)}, **kept}  # un dizionario nuovo: gli altri thread possono scorrere quello vecchio
                for key in [k for k in self.nodes if dmr.is_board(k[0]) and k[0] not in kept]:
                    del self.nodes[key]
                for node in self.store.stations_since(time.time() - STATION_AGE):
                    if node.board_id in kept:
                        self.nodes.setdefault((node.board_id, node.node_id, node.internet), node)
                self._name_dmr()
            self._start_dmr()
            still = {n["id"] for n in new["networks"] if new["on"] and n["on"]}
            self._dmr_out([n for n in old["networks"] if old["on"] and n["on"] and n["id"] not in still])

    def _dmr_out(self, networks: List[dict]) -> None:
        """Toglie dall'evento le radio di queste reti. Restano i radioamatori, che si sentono anche in altri modi, e le radio che riceve l'altra postazione."""
        with self.lock:
            event = self.event
            told = {bridge_data.radio_key(n.node_id) for n in self.nodes.values() if n.network == BRIDGE}
            found = [(c, DMR.fullmatch(c)) for c in event.members] if event else []
            calls = [c for c, radio in found if radio and c not in told and any(dmr.member(n, radio[1]) == c for n in networks)]
        if calls:
            self.change_event("remove", event.id, calls=" ".join(calls))

    def _dmr_boards(self, present: Dict[str, Board]) -> Dict[str, Board]:
        """Una scheda per ogni rete da ricevere; quelle rimaste uguali conservano i loro conteggi."""
        out = {}
        for network in self.dmr["networks"] if self.dmr["on"] else ():
            if network["on"]:
                key = dmr.board_id(network)
                board = present.get(key)
                if board is None or (board.driver.frequency, board.driver.weak) != (network["frequency"], network["weak"]):
                    board = Board(self, key, "", DmrDriver(key, {"frequency": network["frequency"], "weak": network["weak"], "doubt": self.dmr_doubt}))
                board.name = "DMR " + network["group"]
                out[key] = board
        return out

    def dmr_doubt(self, board_id: str, radio: str, place: tuple, now: float) -> str:
        """Perché una posizione appena ricevuta va confermata, o ""."""
        with self.lock:
            network, last = self.network_of(board_id), self.nodes.get((board_id, radio, False))
            if not network:
                return ""
            others = [(n.lat, n.lon) for n in self.nodes.values() if n.board_id == board_id and n.node_id != radio and n.lat is not None and now - n.last_seen < 86400]
            known = radio in network["radios"] or bool(self.event and dmr.member(network, radio) in self.event.members)
            return dmr.doubt(place, now, (last.lat, last.lon, last.last_seen) if last and last.lat is not None else None, others, known)

    def _dmr_network(self, number) -> dict:
        network = next((n for n in self.dmr["networks"] if n["id"] == number), None)
        if network is None:
            raise ValueError("questa frequenza DMR non c'è più")
        return network

    def dmr_priority(self, number: Optional[int]) -> None:
        """La rete da cui si ripassa a ogni salto; None = nessuna. Non interrompe l'ascolto in corso."""
        with self.dmr_lock, self.lock:
            if number is not None:
                self._dmr_network(number)
            self.dmr = {**self.dmr, "networks": [{**n, "priority": n["id"] == number} for n in self.dmr["networks"]]}
            self.store.save_settings({"dmr": self.dmr})
            if self.tuner:
                self.tuner.priority = self._dmr_first()

    def _dmr_first(self) -> Optional[str]:
        return next((dmr.board_id(n) for n in self.dmr["networks"] if n["priority"] and n["on"]), None)

    def change_dmr_name(self, number: int, radio: str, name: str) -> None:
        """Nome di una radio. Se è il nominativo di un radioamatore la radio diventa sua; se era nell'evento con l'ID, ci entra lui."""
        radio = dmr.number(radio)
        with self.dmr_lock:
            with self.lock:
                network = self._dmr_network(number)
                event, alone, before = self.event, dmr.member(network, radio), self.dmr_call(network, radio)
                network = {**network, "radios": dmr.named(network["radios"], radio, name)}
                self.dmr = {**self.dmr, "networks": [network if n["id"] == number else n for n in self.dmr["networks"]]}
                self.store.save_settings({"dmr": self.dmr})
                self._name_dmr()
                call = self.dmr_call(network, radio)
                if not event or call == before:
                    return
                inside = alone in event.members
                if before in event.members or call in event.members or call and inside:
                    self.store.event_step(event.id, "radio" if call else "radio_off", [f"{call or before}-{alone}"])
            if inside and call:
                self.change_event("remove", event.id, calls=alone)
                if call not in event.members:
                    self.change_event("add", event.id, calls=call)
            with self.lock:
                node = self.nodes.get((dmr.board_id(network), radio, False))
                if node and node.lat is not None and call and event.follows(self.device(node.board_id, radio)):
                    self.keep_position(event, node)

    def dmr_in_event(self, number: int, radio: str, inside: bool) -> None:
        """Mette o toglie dall'evento una radio: con il suo ID, oppure con il suo operatore se è di un radioamatore."""
        if type(inside) is not bool:
            raise ValueError("richiesta non valida")
        network, radio, event = self._dmr_network(number), dmr.number(radio), self.event
        if not event:
            raise ValueError("apri prima un evento")
        call = self.dmr_call(network, radio)
        if call and not inside:
            raise ValueError(f"la radio vale per {call}: per toglierlo dall'evento usa la pagina principale")
        self.change_event("add" if inside else "remove", event.id, calls=call or dmr.member(network, radio))

    def dmr_all_in_event(self) -> int:
        """Tutte le radio delle reti civili sentite nelle ultime 24 ore. Su quelle radioamatoriali no: ci sono anche gli estranei."""
        with self.lock:
            event, since = self.event, time.time() - 86400
            if not event:
                raise ValueError("apri prima un evento")
            heard = [(self.network_of(n.board_id), n.node_id) for n in self.nodes.values() if dmr.is_board(n.board_id) and n.last_seen > since]
            heard = sorted(((n, r) for n, r in heard if n and n["kind"] == "civil"), key=lambda x: (x[0]["id"], int(x[1])))
            calls = list(dict.fromkeys(self.dmr_call(n, r) or dmr.member(n, r) for n, r in heard))
            calls = [c for c in calls if c not in event.members]
        if not calls:
            raise ValueError("nessuna radio delle reti civili da aggiungere: nelle ultime 24 ore non se ne sono ricevute, o sono già nell'evento. Quelle radioamatoriali si aggiungono una per una")
        self.change_event("add", event.id, calls=" ".join(calls))
        return len(calls)

    def _dmr_owner(self, member: str) -> str:
        """Il radioamatore a cui è abbinata una radio scritta come DMR1234 o DMR1234G2, se c'è."""
        found = DMR.fullmatch(member)
        network = found and next((n for n in self.dmr["networks"] if dmr.member(n, found[1]) == member), None)
        return self.dmr_call(network, found[1]) if network else ""

    def dmr_names(self) -> Dict[str, str]:
        """Come si chiama nell'evento ogni radio con un nome: DMR1234 -> Alfa."""
        told = {bridge_data.radio_key(c): r["name"] for c, r in list(self.central.radios.items()) if r["name"]} if self.central else {}
        return {**told, **{dmr.member(n, r): name for n in self.dmr["networks"] for r, name in n["radios"].items()}}

    def dmr_groups(self) -> Dict[str, str]:
        """Numero della rete -> nome del gruppo; anche quelli detti dall'altra postazione."""
        told = {(DMR.fullmatch(bridge_data.radio_key(c))[2] or "G1")[1:]: r["group"] for c, r in list(self.central.radios.items()) if r["group"]} if self.central else {}
        own = {str(n["id"]): n["group"] for n in self.dmr["networks"]}
        return {**told, **own} if self.dmr["on"] else {**own, **told}  # chi non riceve il DMR ha solo il nome di partenza

    def _radioid_changed(self) -> None:
        with self.lock:
            self._name_dmr()

    def _start_dmr(self) -> None:
        boards = [b for b in self.boards.values() if dmr.is_board(b.id)]
        if self.airband.running:  # la chiavetta è occupata: si riparte alla fine dell'ascolto
            for board in boards:
                board.status, board.error = "online", ""
        elif boards and not self._stop.is_set():
            self.tuner = Tuner(boards, self._dmr_first())
            self.tuner.start()

    def _stop_dmr(self) -> None:
        if self.tuner:
            self.tuner.stop()
            self.tuner = None

    def _lend_dongle(self) -> None:
        """Ferma la ricezione DMR per un ascolto dei METAR. Le radio restano sulla mappa, e le schede non sono guaste."""
        with self.dmr_lock:
            self._stop_dmr()
            self._start_dmr()

    def _return_dongle(self) -> None:
        with self.dmr_lock:
            if not self.tuner:
                self._start_dmr()

    def _airport(self, code: str) -> None:
        airport = metar.airports().get(code)
        if airport:
            self.located[code] = (airport.lat, airport.lon)

    def metar(self, reading: Weather) -> None:
        """Un METAR o un ATIS ricevuto via radio. Lo stesso arriva più volte, a ogni aereo che lo chiede: conta una volta sola, o di nuovo se è più completo."""
        key = (reading.board_id, reading.station, reading.source, reading.place, False)
        with self.lock:
            known = self.weather.get(key)
            if known and (known.ts, metar.richness(known)) >= (reading.ts, metar.richness(reading)):
                return
            self._airport(reading.station)
            self.weather[key] = reading
        self.store.add_weather(reading)

    def _ship(self, line: str) -> None:
        self.fleet.read(line)
        if time.time() - self.fleet_saved > 300:  # un ascolto può durare un'ora: se manca la corrente si perde poco
            self._keep_ships()

    def _keep_ships(self) -> None:
        self.fleet_saved = time.time()
        self.store.keep_known("navi", self.fleet.saved(self.fleet_saved))

    def weather_map(self, internet: bool) -> dict:
        """La mappa meteo, con le fonti accese per quello strato. internet: anche le stazioni ricevute dalla rete."""
        now, off = time.time(), set(self.sources_off)
        key = (internet, tuple(sorted(x for x in off if x.startswith("field "))))
        done = self._fields.get(key)
        if done and 0 <= now - done["ts"] < 30:
            return done
        rows = self._readings(now, internet, off, self._spots(), "field")
        if internet:
            rows = rows + [m for m in self._airports(now, off, rows, "field") if not m["off"]]
        done = weathermap.build(rows, now, self.errors.of)
        self._fields = {**{k: f for k, f in self._fields.items() if 0 <= now - f["ts"] < 30}, key: done}
        return done

    def _airports(self, now: float, off: set, rows: List[dict], layer: str) -> List[dict]:
        """I METAR da Internet degli aeroporti vicini alle stazioni in rows. Niente soglie: non fanno scattare avvisi."""
        known = metar.airports()
        found = [{**asdict(m), "lat": known[m.station].lat, "lon": known[m.station].lon, "internet": True, "network": correction.NETWORK, "alert": alert({}),
                  "bridge": False, "approx": False, "off": f"{layer} {correction.BOARD}" in off} for m in self.metars.items if m.station in known and now - m.ts < WEATHER_AGE]
        return weathermap.around(found, rows)

    def _spots(self) -> dict:
        with self.lock:
            return {n.node_id.upper(): (n.lat, n.lon) for n in self.nodes.values() if n.internet and n.lat is not None}

    def _learn(self) -> None:
        """A ogni scaricamento dei METAR misura l'errore delle stazioni: servirà quando Internet manca."""
        items, at = self.metars.get(), self.metars.time
        if at is None or at == self.learned or time.time() - at > correction.EVERY:
            return
        self.learned = at
        if self.errors.learn(self._readings(time.time(), True, set(), self._spots(), "field"), items):
            self.store.keep_known("errori", self.errors.stations)

    def _readings(self, now: float, internet: bool, off: set, spots: dict, layer: str) -> List[dict]:
        """Le misure meteo con la loro posizione. spots: posizioni arrivate da Internet; off e layer: le fonti spente per quello strato."""
        central = self.central
        with self.lock:
            weather = sorted((asdict(w) for w in self.weather.values() if now - w.ts < WEATHER_AGE and (internet or not w.internet or w.network == BRIDGE)),
                             key=lambda w: -w["ts"])
        heard_here = {w["station"].upper(): w["ts"] for w in reversed(weather) if not w["internet"]}  # l'ultima, sono in ordine
        weather = [w for w in weather if w["network"] != BRIDGE or heard_here.get(w["station"].upper(), 0) < w["ts"] - NEWER]  # la stessa misura, sentita anche da qui
        for w in weather:  # il meteo vale solo con una posizione: quella trasmessa o, se manca, quella del config
            call = w["station"].upper()
            w["alert"] = alert(w)
            place = spots.get(call) if w["internet"] else self.located.get(call) or self.positions.get(call)
            w["bridge"], w["off"] = w["network"] == BRIDGE, f"{layer} {w['board_id']}" in off
            if w["bridge"]:
                sent = central and central.weather.get((w["station"], w["place"])) or {}
                place = (sent["lat"], sent["lon"]) if sent.get("lat") is not None else None
            w["approx"] = not place and bool(locator(w["place"]))  # in mancanza d'altro, il locatore scritto nel testo
            w["lat"], w["lon"] = place or (locator(w["place"]) or (None, None))[:2]
            w["network"] = central.origin + " " + central.bridge if w["bridge"] and central else airband.NETWORK if w["board_id"] == airband.BOARD else self.boards[w["board_id"]].network(w["internet"], w["network"])
        return weather

    def dmr_state(self) -> dict:
        networks, tuner = [], self.tuner
        for n in self.dmr["networks"]:
            key = dmr.board_id(n)
            board = self.boards.get(key)
            with self.lock:
                listed = {x.node_id for x in self.nodes.values() if x.board_id == key} | set(n["radios"])
            networks.append({**n, "board": key, "radios": {r: {"name": n["radios"].get(r, ""), "call": self.dmr_call(n, r), "radioid": self.radioid.call(r), "member": dmr.member(n, r)} for r in listed},
                             "status": board and board.status, "error": board and board.error,
                             **{f: getattr(board.driver, f) or None if board else None for f in ("heard", "asked", "listening", "fixes", "discarded", "blank", "unread", "visits", "rounds", "held", "signal", "level")}})
        return {"on": self.dmr["on"], "networks": networks, "names": self.dmr_names(), "groups": self.dmr_groups(),
                "dongles": tuner.dongles if tuner else None, "radioid": self.radioid.state(), "installed": bool(dmr.program())}

    def _volume(self) -> Optional[dict]:
        try:
            return radio.volume(self._radio_board()[1])
        except ValueError:
            return None

    def save_cat(self, config: Optional[dict]) -> None:
        if self.radio["ptt"] == "CAT":
            raise ValueError("il PTT passa dal CAT: prima scegli un altro PTT")
        self._not_of_bulletins(None, config and config["port"])
        self.store.save_settings({"cat": config})

    def _not_of_bulletins(self, card: Optional[str], port: Optional[str]) -> None:
        r = self.bulletin_radio
        if r["role"] != "off" and (card and card == r["audio"] or port and port == r["serial"]):
            raise ValueError("questa scheda audio o questa porta è della radio dei bollettini: scegline un'altra")

    def change_radio(self, data: dict) -> None:
        with self.lock:
            self._not_of_bulletins(data.get("audio"), data.get("port"))
            new = radio.checked({"volume": self.radio["volume"], **data}, self.cards(), self.cat.ports(), self.cat.config)
            old, self.radio = self.radio, new
            try:
                self.apply_radio()
            except (ValueError, OSError) as exc:
                self.radio = old
                self.apply_radio()
                raise ValueError(f"radio non cambiata: {exc}")
            self.store.save_settings({"radio": new})

    def test_ptt(self) -> None:
        """Manda in trasmissione per un secondo: solo su richiesta esplicita dalla pagina."""
        with self.ptt_test:
            if self.radio["ptt"] not in radio.SERIAL:
                raise ValueError("la prova c'è solo per il PTT su RTS o DTR: prima salva la radio")
            try:
                radio.key(self.radio["port"], self.radio["ptt"])
            except OSError as exc:
                raise ValueError(f"prova non riuscita: {exc.strerror}")

    def _radio_board(self) -> Tuple[Board, str]:
        board = next((b for b in self.boards.values() if b.driver.options.get("audio")), None)
        if board is None:
            raise ValueError("nel config.json non c'è una radio con scheda audio")
        return board, self.radio["audio"] or board.driver.options["audio"]

    def _own_meshcom(self) -> Optional[Node]:
        """La nostra scheda MeshCom, se ha detto dov'è."""
        own = [n for n in list(self.nodes.values()) if n.own and not n.internet and n.lat is not None and n.board_id in self.boards and self.boards[n.board_id].driver.network == "MeshCom"]
        return max(own, key=lambda n: n.last_seen, default=None)

    def _beacon_info(self) -> bytes:
        chosen = self.beacon
        if chosen["source"] == "meshcom":
            node = self._own_meshcom()
            if node is None:
                raise ValueError("la scheda MeshCom non ha ancora detto la sua posizione")
            return beacon.info(chosen, (node.lat, node.lon))
        if chosen["lat"] is None:
            raise ValueError("scegli la posizione sulla mappa o scrivi le due coordinate")
        return beacon.info(chosen, (chosen["lat"], chosen["lon"]))

    def change_beacon(self, data: dict) -> None:
        """Se è acceso, quello nuovo parte subito: chi ascolta deve sapere della frequenza cambiata."""
        with self.lock:
            new = beacon.checked(data)
            self.store.save_settings({"beacon": new})
            self.beacon, self.beacon_error = new, ""
            now = time.time()
            self.beacon_next = max(now, self.beacon_last + beacon.APART) if self.beacon_last <= now else now

    def _beacon_due(self, now: float) -> None:
        """Lo chiama di continuo la scheda della radio."""
        every = self.beacon["every"] * 60
        if not self.beacon["on"] or not self._radio_board()[0].driver.tx or 0 < self.beacon_next - now <= every:  # oltre: l'orologio è tornato indietro
            return
        try:
            self._send_beacon(now)
        except (NotConnected, ValueError) as exc:
            log.warning("beacon non trasmesso: %s", exc)

    def _send_beacon(self, now: float) -> None:
        with self.lock:
            self.beacon_next = now + 60  # se non riesce si riprova fra un minuto
            try:
                self._radio_board()[0].driver.send_beacon(self._beacon_info(), beacon.PATHS[self.beacon["path"]])
            except (NotConnected, ValueError) as exc:
                self.beacon_error = str(exc)
                raise
            self.beacon_last, self.beacon_next, self.beacon_error, self.beacon_by = now, now + self.beacon["every"] * 60, "", []
            self.store.save_settings({"beacon_last": now})

    def beacon_now(self) -> None:
        """Dalla pagina, anche a beacon spento: serve per provarlo."""
        now = time.time()
        if 0 <= now - self.beacon_last < beacon.APART:
            raise ValueError("appena trasmesso: aspetta mezzo minuto, i ripetitori scartano i doppioni")
        try:
            self._send_beacon(now)
        except NotConnected as exc:
            raise ValueError(f"non trasmesso: {exc}")

    def _beacon_heard(self, by: str) -> None:
        if time.time() - self.beacon_last < 60 and by not in self.beacon_by:
            self.beacon_by = [*self.beacon_by, by]

    def beacon_state(self) -> dict:
        try:
            packet, missing = self._beacon_info().decode("ascii"), ""
        except ValueError as exc:
            packet, missing = "", str(exc)
        mesh = self._own_meshcom()
        return {**self.beacon, "last": self.beacon_last or None, "next": self.beacon_next, "error": self.beacon_error, "by": self.beacon_by, "packet": packet, "missing": missing,
                "meshcom": mesh and {"call": mesh.node_id, "lat": mesh.lat, "lon": mesh.lon, "ts": mesh.located or mesh.last_seen}}

    def change_volume(self, percent: int) -> None:
        """Livello audio verso la radio."""
        with self.lock:
            radio.set_volume(self._radio_board()[1], percent)
            self.radio = {**self.radio, "volume": percent}
            self.apply_radio()
            self.store.save_settings({"radio": self.radio})

    def test_packet(self) -> List[str]:
        """Trasmette due secondi di nota e un pacchetto con il nominativo; ritorna i ripetitori da cui lo si risente."""
        with self.ptt_test:
            board, card = self._radio_board()
            method = self.radio["ptt"]
            if self.radio["tx"]:
                raise ValueError("con la trasmissione accesa la scheda audio è occupata: spegnila per la prova, poi riaccendila")
            if method not in radio.SERIAL and method != "VOX":
                raise ValueError("la prova c'è solo per il PTT su RTS o DTR e per il VOX: prima salva la radio")
            mark = "prova " + secrets.token_hex(2)
            wav = afsk.sound(aprs.build_frame(board.driver.callsign, DESTINATION, board.driver.path, f">LoRa-Commander {mark}".encode()))
            limit = time.monotonic() + 6
            while (direwolf.levels() or {}).get("live", 0) >= 20:  # frequenza occupata: si aspetta
                if time.monotonic() > limit:
                    raise ValueError("la frequenza è occupata: riprova fra poco")
                time.sleep(0.5)
            try:
                if method == "VOX":
                    radio.play(card, wav)
                else:
                    radio.key(self.radio["port"], method, lambda: radio.play(card, wav))
            except OSError as exc:
                raise ValueError(f"prova non riuscita: {exc.strerror}")
            return self._repeated(board.driver.callsign, mark)

    def _repeated(self, callsign: str, mark: str, seconds: float = 12.0) -> List[str]:
        """Chi ha ripetuto il pacchetto di prova: nel percorso l'asterisco segna l'ultimo che l'ha ripetuto, e prima ci sono gli altri. WIDE1 e simili non sono stazioni."""
        found: List[str] = []
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            for line in (direwolf.levels() or {}).get("log", []):
                heard = re.match(r"\[[\d.]+\] " + re.escape(callsign) + r">([^:]+):", line)
                if heard and mark in line:
                    used, star, _ = heard[1].partition("*")
                    for call in used.split(",")[1:] if star else []:
                        if call not in found and not re.fullmatch(r"(?:WIDE|TRACE)\d(?:-\d)?", call):
                            found.append(call)
            if found:
                limit = min(limit, time.monotonic() + 3)  # ancora un momento per gli altri
            if self._stop.wait(0.5):
                break
        return found

    def radio_state(self) -> dict:
        """Per la taratura nella pagina Motore: livelli audio, porte seriali e CAT."""
        cards = [{"board": b.name, "callsign": b.driver.callsign, "card": self.radio["audio"] or b.driver.options["audio"], "status": b.status} for b in self.boards.values() if b.driver.options.get("audio")]
        return {"now": time.time(), "cards": cards, "audio": direwolf.levels() if cards else None, "ports": self.cat.ports(), "cat": self.cat.state(),
                "volume": self._volume(), "radio": self.radio, "beacon": self.beacon_state(), "inputs": [c["id"] for c in self.cards()]}

    def start(self) -> None:
        self.started = True
        self.cat.start()
        self._start_dmr()
        self._start_bulletins()
        self.radioid.start(self._stop, self._radioid_changed)
        if self.archive:
            threading.Thread(target=self._rotate, name="archivio", daemon=True).start()
        if self.probe:
            threading.Thread(target=self._watch, name="internet", daemon=True).start()
        for board in self.boards.values():
            if dmr.is_board(board.id) or board.id == self.bulletin_id:
                continue
            thread = threading.Thread(target=board.supervise, args=(self._stop, *self._delays),
                                      name=f"board-{board.id}", daemon=True)
            self._threads.append(thread)
            thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.airband.stop(15)  # prima della ricezione DMR, a cui restituisce la chiavetta
        self.cat.stop()
        with self.dmr_lock:
            self._stop_dmr()
        with self.bulletin_lock:
            self._stop_bulletins()
        for thread in [*self._threads, *(x.thread for x in (self.multi, self.feed, self.vona, self.rivers, self.metars, self.cat, self.radioid) if x.thread)]:  # chiudere a metà di uno scaricamento fa cadere Python
            thread.join(timeout=5)

    def send(self, board_id: str, text: str, to: Optional[str] = None, sending: Optional[int] = None) -> Message:
        board = self.boards.get(board_id)
        if board is None:
            raise ValueError("scheda sconosciuta")
        limit = board.driver.max_text_bytes
        text = text.strip()
        if not text:
            raise ValueError("testo vuoto")
        if not limit:
            raise ValueError("questa scheda non invia testo")
        if len(text.encode("utf-8")) > limit:
            raise ValueError(f"testo troppo lungo (massimo {limit} byte)")
        ref = secrets.token_hex(4)
        with board.sending:
            sender = board.driver.send_text(text, to, ref)
            message = Message(board_id, "tx", sender, text, recipient=to, ts=time.time(), radio_id=ref, sending=sending)
            self.store.add(message)
        return message

    def weather_stations(self) -> set:
        """Scheda e nominativo delle stazioni meteo APRS: trasmettono da sole, anche se l'operatore non c'è, e di solito non ricevono messaggi.
        I nodi MeshCom con un sensore no: sono apparati come gli altri."""
        boards = [b.id for b in self.boards.values() if isinstance(b.driver, AprsDriver)]
        found = {(board, w.station.upper()) for w in list(self.weather.values()) if w.board_id in boards for board in boards}
        if self.beacon["on"]:  # anche il nostro beacon parte da solo: non dice che l'operatore c'è
            found |= {(board, b.driver.callsign) for b in self.boards.values() if b.driver.options.get("audio") and isinstance(b.driver, AprsDriver) for board in boards}
        return found

    def counts(self, event: Event, board_id: str, node_id: str, automatic: Optional[set] = None) -> bool:
        """Sentire questo apparato è un contatto con il suo operatore? Una stazione meteo solo se è stata scelta nell'evento."""
        station = self.device(board_id, node_id, event)
        automatic = self.weather_stations() if automatic is None else automatic
        return event.follows(station) and ((board_id, node_id.upper()) not in automatic or node_id.upper() in event.devices.get(base(node_id), []))

    def recipients(self, event: Event, stations: Iterable[dict]) -> List[dict]:
        """Con quale scheda e a quale apparato scrivere a ogni operatore. Conta ciò che ha sentito ogni scheda che trasmette."""
        boards = {b.id: b for b in self.boards.values() if b.driver.max_text_bytes}
        seen = [{"board": n["board_id"], "id": n["node_id"].upper(), "ts": n["last_seen"], "internet": n["internet"]} for n in stations]
        seen += [{**d, "board": d.pop("board_id")} for d in self.store.heard(event.members)]
        heard: Dict[tuple, dict] = {}
        for d in seen:  # via radio vince su Internet, poi conta il più recente
            key, old = (d["board"], d["id"]), heard.get((d["board"], d["id"]))
            if d["board"] in boards and (not old or (not d["internet"], d["ts"]) > (not old["internet"], old["ts"])):
                heard[key] = {**d, "internet": bool(d["internet"])}
        automatic = self.weather_stations()
        for key, d in heard.items():
            d["weather"] = key in automatic
        return recipients(event, heard.values(), [getattr(b.driver, "callsign", "") for b in self.boards.values()], [k for k, b in boards.items() if b.status == "online"])

    @property
    def event(self) -> Optional[Event]:
        """L'evento aperto: uno solo alla volta."""
        return next((e for e in self.events if e.closed is None), None)

    def change_event(self, action: str, event_id: Optional[int] = None, name: str = "", calls: str = "") -> None:
        fresh = ()
        if action == "device" and self.event:  # prima del cambio: chi è già in preallarme o in allarme ci resta
            fresh = {c for c, level in self.snapshot()["event"]["levels"].items() if level in ("ok", "wait")}
        with self.lock:
            active = self.event
            if action in ("open", "reopen"):
                if active:
                    raise ValueError(f"c'è già un evento aperto: {active.name}")
                if action == "open":
                    self._free_radios(action, calls)
                    event = Event.create(name, calls)
                else:
                    event = next((e for e in self.events if e.id == event_id), None)
                    if event is None:
                        raise ValueError("evento sconosciuto")
                    event.closed = None
                    event.start(action, {}, time.time())
            elif not active or active.id != event_id:  # chiuso o cambiato da un'altra postazione
                raise ValueError("questo evento non è più aperto")
            elif action == "close":
                event = active
                event.closed = time.time()
            elif action in ("add", "block", "remove", "device"):
                event = active
                self._free_radios(action, calls)
                event.change(action, calls, fresh)
            else:
                raise ValueError("azione sconosciuta")
            self.store.save_event(event)
            if action == "open":
                self.events.insert(0, event)
            devices = read_devices(calls) if action in ("open", "add", "block", "remove", "device") else {}
            touched = event.members if action == "reopen" else devices if action in ("open", "add", "device") else ()
            groups = {action: devices} if action != "device" else {"device_new": {c: d for c, d in devices.items() if c in fresh}, "device": {c: d for c, d in devices.items() if c not in fresh}}
            for step, chosen_by in groups.items():
                if chosen_by or action != "device":
                    self.store.event_step(event.id, step, [d for call, chosen in chosen_by.items() for d in (touched and chosen or [call])])
            if action in ("open", "reopen", "close") and not self.clock.state()["ok"]:
                self.store.event_step(event.id, "clock", [])
            for node in self.nodes.values():  # da dove parte ogni operatore
                if node.lat is not None and base(self.device(node.board_id, node.node_id, event)) in touched and self.counts(event, node.board_id, node.node_id):
                    self.keep_position(event, node)

    def _free_radios(self, action: str, calls: str) -> None:
        """Una radio già abbinata a un operatore non entra anche da sola: i suoi contatti non andrebbero più a lui."""
        for call in read_devices(calls) if action in ("open", "add") else ():
            owner = self._dmr_owner(call)
            if owner:
                raise ValueError(f"la radio {call} è di {owner}: aggiungi {owner} all'evento")

    def change_point(self, action: str, event_id: int, point_id: Optional[int], data: dict) -> None:
        """Punti messi a mano sulla mappa dell'evento: add, edit, remove."""
        with self.lock:
            if not self.event or self.event.id != event_id:
                raise ValueError("questo evento non è più aperto")
            present, now = {p.id: p for p in self.store.event_points(event_id) if p.removed is None}, time.time()
            if action == "add":
                if len(present) >= points.MAX_POINTS:
                    raise ValueError(f"troppi punti (massimo {points.MAX_POINTS})")
                point = points.Point(event_id, created=now, **points.checked(data))
            elif action not in ("edit", "remove"):
                raise ValueError("azione sconosciuta")
            elif point_id not in present:
                raise ValueError("questo punto è già stato tolto")
            elif action == "edit":
                point = replace(present[point_id], changed=max(now, int(points.point_time(present[point_id])) + 1), **points.checked(data))  # sempre dopo la modifica di prima, di chiunque fosse
            else:
                point = replace(present[point_id], removed=max(now, int(points.point_time(present[point_id])) + 1))
            self.store.save_point(point)
            self.store.share_point(point.id, self.store.shared_points(event_id)[point.id][0], "")
            self.store.event_step(event_id, "point_" + action, [points.describe(point)])

    def change_rivers(self, action: str, event_id: int, codes: List[str]) -> None:
        """Idrometri seguiti nell'evento: add, remove. Si mandano solo le differenze: due postazioni possono scegliere insieme."""
        with self.lock:
            if not self.event or self.event.id != event_id:
                raise ValueError("questo evento non è più aperto")
            present, unknown = self.store.event_rivers(event_id), []
            if action == "add":
                known = {r.code: (r.river + " · " if r.river else "") + r.name for r in rivers.with_radio(self.rivers.get(), self.central) if r.first is not None or r.second is not None}
                if not known:
                    raise ValueError("i livelli dei fiumi non sono ancora arrivati: riprova fra poco")
                names = {c: known[c] for c in codes if c in known and c not in present}
                unknown = [c for c in codes if c not in known and c not in present]
                self.store.add_rivers(event_id, names)
            elif action == "remove":
                names = {c: present[c] for c in codes if c in present}
                self.store.remove_rivers(event_id, names)
            else:
                raise ValueError("azione sconosciuta")
            if names:
                self.store.event_step(event_id, "river_" + action, [", ".join(sorted(names.values()))])
            if unknown:
                raise ValueError("stazioni senza soglie o sconosciute, non aggiunte: " + ", ".join(unknown[:5]))

    def change_settings(self, changes: dict) -> None:
        with self.lock:
            new = settings.checked(self.settings, changes)
            if self.event and any(new[k] != self.settings[k] for k in ("silence_warn", "silence_alarm")):
                self.store.event_step(self.event.id, "limits", [str(new["silence_warn"]), str(new["silence_alarm"])])
            self.store.save_settings(new)
            self.settings = new

    def keep_position(self, event: Event, node: Node) -> None:
        self.store.event_position(event.id, self.device(node.board_id, node.node_id), node.located or node.last_seen, node.lat, node.lon,
                                  self.boards[node.board_id].network(node.internet, node.network))

    def track_state(self, seconds: float, internet: bool) -> dict:
        """I percorsi per la mappa. Si guarda indietro al massimo tracks.KEEP."""
        now = time.time()
        with self.lock:
            self.tracks.prune(now)
            first = {s for s, _ in self.tracks.points if self.event.follows(s)} if self.event else ()
            return {"now": now, **self.tracks.state(now, min(seconds, tracks.KEEP), internet, first)}

    def report(self, event_id: int, day: Optional[date] = None) -> Optional[Tuple[str, bytes]]:
        with self.lock:
            event = next((replace(e) for e in self.events if e.id == event_id), None)
        if event is None or day and day not in self.event_days(event):
            return None
        calls = [getattr(b.driver, "callsign", "") for b in self.boards.values()]
        return event_report(self.store, event, calls, {b.id: b.name for b in self.boards.values()}, self.zone,
                            self.dmr_names(), self.dmr_groups(), self.archive, day)

    def event_days(self, event: Event) -> List[date]:
        return days(event.opened, event.closed or time.time(), self.zone)

    # ---- bollettini via radio, per quando Internet non c'è (bulletin.py)
    def _bulletins(self) -> list:
        return [b.driver for b in self.boards.values() if isinstance(b.driver, BulletinDriver)]

    @property
    def central(self):
        """Ciò che è arrivato con i bollettini: c'è in tutte e due le configurazioni."""
        return next((d.central for d in self._bulletins()), None)

    def _bulletin_board(self, chosen: dict) -> Board:
        return Board(self, self.bulletin_id, "Bollettini: " + ROLES[chosen["role"]][0].lower(), BulletinDriver(self.bulletin_id, bulletin_radio.options(chosen)))

    def _link_bulletins(self) -> None:
        for driver in self._bulletins():
            try:  # ciò che l'altro ha già: dopo un riavvio non si rimanda tutto
                driver.bridge.load((self.store.last_known("bollettini") or {}).get("sent"))
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                log.warning("riassunto dei bollettini non leggibile: %s", error)
            driver.source, driver.told, driver.live = self.bulletin_data, (lambda data, c=driver.central: bridge_data.told(data, c)), lambda: self.bulletins_live
        if self.central:
            try:
                self.central.load(self.store.last_known("bollettini"))
                self.central.fresh = [(WEATHER, name) for name in self.central.weather]  # il meteo sta solo in memoria, il resto è già in archivio
            except (KeyError, TypeError, ValueError, AttributeError) as error:
                log.warning("bollettini salvati non leggibili: %s", error)

    def _start_bulletins(self) -> None:
        board = self.boards.get(self.bulletin_id)
        if board and not self._stop.is_set():
            self.bulletin_stop = threading.Event()
            self.bulletin_thread = threading.Thread(target=board.supervise, args=(self.bulletin_stop, *self._delays), name="bollettini", daemon=True)
            self.bulletin_thread.start()

    def _stop_bulletins(self) -> None:
        self.bulletin_stop.set()
        if self.bulletin_thread:
            self.bulletin_thread.join(timeout=8)
            self.bulletin_thread = None

    def _aprs_radio(self) -> Tuple[Optional[str], Dict[str, str]]:
        """Scheda audio e porte seriali della radio APRS: i bollettini non le possono usare, e viceversa."""
        try:
            card = self._radio_board()[1]
        except ValueError:
            card = None
        ports = {self.radio["port"]: "il PTT della radio APRS"} if self.radio["port"] else {}
        if self.cat.config:
            ports[self.cat.config["port"]] = "il CAT"
        device = lambda path: re.sub(r"-if\d+(-port\d+)?$", "", path)  # le due porte di una stessa interfaccia: anche l'altra comanda la radio APRS
        taken = {device(p) for p in ports}
        for p in self.cat.ports():
            if p["path"] not in ports and device(p["path"]) in taken:
                ports[p["path"]] = "la radio APRS"
        return card, ports

    def change_bulletin_radio(self, data: dict) -> None:
        with self.bulletin_lock:
            others = [b for b in self.boards.values() if b.id != self.bulletin_id]
            calls = {b.driver.callsign: b.name for b in others if getattr(b.driver, "callsign", "")}
            modems = {b.driver.port: b.name for b in others if isinstance(b.driver, AprsDriver) and bulletin_radio.is_local(b.driver.host)}
            new = bulletin_radio.checked(self.bulletin_radio, data, self.cards(), self.cat.ports(), calls, *self._aprs_radio(), modems)
            board = self._bulletin_board(new) if new["role"] != "off" else None
            running, old = self.bulletin_thread is not None, self.central
            self._save_bulletin_radio(new)  # prima il modem: senza "tx" smette subito di poter trasmettere
            self._stop_bulletins()
            with self.lock:
                self.boards = {**{k: b for k, b in self.boards.items() if k != self.bulletin_id}, **({board.id: board} if board else {})}
                if new["role"] == "off":
                    self.nodes = {k: n for k, n in self.nodes.items() if k[0] != self.bulletin_id}
            self._link_bulletins()
            if old and self.central:  # ciò che si è già ricevuto resta
                self.central.same_as(old)
            if running or self.started:
                self._start_bulletins()

    def _save_bulletin_radio(self, new: dict) -> None:
        if self.bulletin_file:
            try:
                bulletin_radio.save(self.bulletin_file, new)
            except OSError as error:
                raise ValueError(f"non salvata: {error.strerror}")
        self.bulletin_radio = new

    def test_bulletin_ptt(self) -> None:
        """Manda in trasmissione per un secondo la radio dei bollettini: solo su richiesta esplicita dalla pagina."""
        with self.bulletin_lock:
            r = self.bulletin_radio
            if r["role"] == "off" or r["modem"] != "local" or r["ptt"] not in radio.SERIAL:
                raise ValueError("la prova c'è solo per il PTT su RTS o DTR: prima salva")
            if r["tx"]:
                raise ValueError("con la trasmissione accesa la porta è occupata: spegnila per la prova, poi riaccendila")
            try:
                radio.key(r["serial"], r["ptt"])
            except OSError as exc:
                raise ValueError(f"prova non riuscita: {exc.strerror}")

    def change_bulletin_volume(self, percent: int) -> None:
        with self.bulletin_lock:
            if not self.bulletin_radio["audio"]:
                raise ValueError("prima scegli la scheda audio e salva")
            radio.set_volume(self.bulletin_radio["audio"], percent)
            self._save_bulletin_radio({**self.bulletin_radio, "volume": percent})

    def bulletin_state(self) -> dict:
        """Per la pagina Motore. La chiave non esce mai: si dice solo se c'è."""
        r, (card, busy) = self.bulletin_radio, self._aprs_radio()
        try:
            volume = radio.volume(r["audio"]) if r["audio"] else None
        except ValueError:
            volume = None
        return {"now": time.time(), "radio": {**{k: v for k, v in r.items() if k not in ("key", "place")}, "key": bool(r["key"])}, "volume": volume,
                "inputs": [{"id": c["id"], "used": c["id"] == card} for c in self.cards()], "ports": [{**p, "used": busy.get(p["path"], "")} for p in self.cat.ports()],
                "audio": direwolf.levels(direwolf.MODEM_LEVELS) if r["modem"] == "local" and r["role"] != "off" else None}

    def keep_bulletins(self, driver, complete: bool = False) -> None:
        if complete or time.monotonic() - self.bulletins_kept > 300:  # in Tempo Reale arrivano di continuo: la SD non si consuma
            self.bulletins_kept = time.monotonic()
            self.store.keep_known("bollettini", {**driver.central.saved(), "sent": driver.bridge.saved()})

    def bulletin_data(self) -> dict:
        return bridge_data.collect(self)

    def change_sources(self, off: list) -> None:
        """Le fonti spente, strato per strato: valgono per tutte le postazioni."""
        off = sources.checked(off)
        self.store.save_settings({"sources_off": off})
        self.sources_off = off

    def change_bulletin_content(self, off: list) -> None:
        """Che cosa non si manda."""
        off = bridge_data.checked(off)
        self.store.save_settings({"bulletin_off": off})
        self.bulletin_off = off

    def bulletin_content(self) -> Optional[dict]:
        """Le voci fra cui scegliere, con quanto occupano; le soglie contano con i fiumi."""
        driver = next(iter(self._bulletins()), None)
        if not driver:
            return None
        sizes = driver.bridge.sizes(time.time(), **bridge_data.collect(self, True))
        for key in ("packets", "size"):
            sizes[RIVERS][key] += sizes[LIMITS][key]
        air = lambda packets, size: (size + packets * 22) * 8 * 1.03 / driver.speed  # come bulletin.seconds
        return {"choices": [{"id": k, "name": name, "on": k not in self.bulletin_off, **sizes[KINDS[k]], "seconds": air(sizes[KINDS[k]]["packets"], sizes[KINDS[k]]["size"])} for k, name in bridge_data.CHOICES.items()],
                "speed": driver.speed}

    def follow_bridge(self) -> None:
        """Apre qui lo stesso evento dell'altra postazione, o dice che il nostro è lo stesso, e aggiunge operatori e idrometri che mancano. Non toglie niente."""
        central = self.central
        sheet = central and central.event
        if not sheet:
            raise ValueError("dall'altra postazione non è ancora arrivato nessun evento")
        if sheet["closed"]:
            raise ValueError("sull'altra postazione questo evento è chiuso")
        words = lambda calls: " ".join(d for c in calls for d in (sheet["seen"][c][1] or [self._dmr_owner(c) or c]))  # qui la radio può essere abbinata a un operatore
        with self.lock:
            event = self.event
        if not event:
            self.change_event("open", name=sheet["name"], calls=words(sheet["seen"]))
        else:
            new = [c for c in sheet["seen"] if c not in event.members and c not in event.blocked]
            if new:
                self.change_event("add", event.id, calls=words(new))
        with self.lock:
            event = self.event
            if tuple(sheet["key"]) not in self.store.event_keys(event):
                self.store.share_event(event.id, tuple(sheet["key"]))
                self.store.event_step(event.id, "share", [f"«{sheet['name']}» {central.origin} {central.bridge}"])
            here, known = self.store.event_rivers(event.id), {**rivers.register(), **{r.code: r for r in self.rivers.items}}
            title = lambda c: (known[c].river + " · " if known[c].river else "") + known[c].name if c in known else c
            names = {c: title(c) for c in sheet["rivers"] if c not in here}
            if names:
                self.store.add_rivers(event.id, names)
                self.store.event_step(event.id, "river_add", [", ".join(sorted(names.values()))])

        self.merge_points()

    def event_key(self, event: Event) -> tuple:
        """Con che numero e ora di apertura si chiama l'evento nei bollettini: come lo chiama l'altra postazione, se è lo stesso. Uniti da tutte e due
        le parti insieme va bene lo stesso: ognuno riconosce tutti e due i nomi."""
        keys, sheet = self.store.event_keys(event), self.central and self.central.event
        return tuple(sheet["key"]) if sheet and tuple(sheet["key"]) in keys else keys[-1]

    def _shared(self, event: Optional[Event]) -> bool:
        """L'evento aperto qui è lo stesso dell'altra postazione?"""
        sheet = self.central and self.central.event
        return bool(event and sheet and tuple(sheet["key"]) in self.store.event_keys(event))

    def merge_points(self) -> None:
        """I punti messi, cambiati o tolti dall'altra postazione: vale l'ultima modifica, di chiunque sia. Nel registro resta scritto chi l'ha fatta."""
        with self.lock:
            event, central = self.event, self.central
            if not central or central.skewed or not self._shared(event):  # con gli orologi diversi non si sa qual è l'ultima
                return
            numbers = {uid: number for number, (uid, _) in self.store.shared_points(event.id).items()}
            here = {p.id: p for p in self.store.event_points(event.id)}
            for (number, uid), p in list(central.points.items()):
                old = here.get(numbers.get(uid))
                if number != central.event["key"][0] or (int(points.point_time(old)) >= p["ts"] if old else p["removed"]):
                    continue
                if p["removed"]:
                    new, step = replace(old, removed=p["ts"]), "point_remove"
                else:
                    values = {k: p[k] for k in ("kind", "name", "note", "lat", "lon")}
                    new, step = (replace(old, changed=p["ts"], removed=None, **values), "point_edit") if old else (points.Point(event.id, created=p["ts"], **values), "point_add")
                self.store.save_point(new)
                self.store.share_point(new.id, uid, p.get("by") or central.bridge)
                self.store.event_step(event.id, step, [f"{points.describe(new)} · {central.origin} {p.get('by') or central.bridge}"])

    def settle_bridge(self, action: str) -> None:
        """Le differenze fra i due eventi, decise da una persona: drop = toglie anche qui chi è stato tolto là; keep = si lasciano così."""
        with self.lock:
            event, central = self.event, self.central
            same = self._shared(event)
            if not event or not central or not central.event or not same and action != "keep":
                raise ValueError("l'evento non è più lo stesso dell'altra postazione")
            told = bridge_data.event_state(central, event, self.store.event_rivers(event.id), same, self.bridge_ignored(event))
        if action == "keep":
            kept = [*self.bridge_ignored(event), bridge_data.event_name(central)] if not same else [*self.bridge_ignored(event), *told["new_members"], *told["new_rivers"], *told["gone_members"], *told["gone_rivers"]]
            self.store.save_settings({"bridge_ignored": {str(event.id): kept}})
        elif action == "drop":
            if told["gone_members"]:
                self.change_event("remove", event.id, calls=" ".join(told["gone_members"]))
            if told["gone_rivers"]:
                self.change_rivers("remove", event.id, told["gone_rivers"])
        else:
            raise ValueError("azione sconosciuta")

    def bridge_ignored(self, event: Optional[Event]) -> list:
        return self.store.settings().get("bridge_ignored", {}).get(str(event.id), []) if event else []

    def change_bulletins(self, data: dict) -> None:
        if type(data["live"]) is not bool:
            raise TypeError
        self.store.save_settings({"bulletins_live": data["live"]})
        self.bulletins_live = data["live"]

    def _lost(self, event: Event):
        """Da quando non si può verificare ogni operatore: chi è nei bollettini dell'altra postazione si segue da lì, finché quella si sente."""
        central, lost = self.central, self.link.lost
        if not central or not lost or self.link.back:
            return lost
        listed = {}
        for call, data in [*list(central.operators.items()), *list(central.radios.items())]:
            if event.follows(call):
                listed[base(call)] = max(data["listed"], listed.get(base(call), 0))
        now = time.time()
        return {c: None if now - listed.get(c, 0) < COVERED else max(lost, listed.get(c, 0)) for c in event.members}

    def _keeper(self, name: str):
        return lambda items, now: self.store.keep_known(name, {"time": now, "items": [asdict(i) for i in items]})

    def _missing(self) -> str:
        """Che cosa manca di Internet: tutto, solo APRS-IS, o niente."""
        if not self.probe():
            return "internet"
        boards = [b for b in self.boards.values() if b.driver.internet]
        return "aprs" if boards and all(b.status != "online" and b.error for b in boards) else ""

    def _watch(self) -> None:
        """Controlla se c'è Internet. Con un evento aperto tiene aggiornati i fiumi anche se nessuno guarda la pagina: serviranno se poi manca."""
        saved, wait = 0.0, 1.0
        while not self._stop.wait(wait):
            try:
                changed, now = self.link.update(self._missing()), time.time()
                if changed:
                    log.warning("Internet: %s", {"": "c'è", "internet": "manca", "aprs": "manca APRS-IS"}[self.link.kind])
                if changed or self.link.ok and now - saved > 600:
                    self.store.keep_known("internet", self.link.saved())
                    saved = now
                if self.event and self.link.ok:
                    self.rivers.get()
                if self.link.ok:
                    self._learn()
            except Exception as exc:  # il controllo non deve mai fermarsi
                log.warning("controllo di Internet: %s", exc)
            wait = EVERY if self.link.ok else AGAIN

    def _rotate(self) -> None:
        """Ogni ora: le giornate vecchie degli eventi passano nell'archivio a giorni."""
        wait = 120.0
        while not self._stop.wait(wait):
            wait = 3600.0
            try:
                written, removed = self.archive.rotate(list(self.events), backup.copied(), time.time())
                self.archive_error = ""
                if written or removed:
                    log.info("archivio: %d giornate scritte, %d posizioni tolte dall'archivio attivo", written, removed)
            except Exception as exc:  # niente è stato tolto: si riprova
                self.archive_error = str(exc) or type(exc).__name__
                log.warning("archivio a giorni: %s", self.archive_error)

    def disk(self) -> Optional[dict]:
        if not self.archive:
            return None
        space, files = shutil.disk_usage(self.archive.folder.parent), list(self.archive.files())
        return {"free": space.free, "total": space.total, "days": len(files), "size": sum(p.stat().st_size for p in files), "error": self.archive_error}

    def snapshot(self, chosen: Filter = Filter(), internet: bool = False, watch_rivers: bool = False) -> dict:
        """internet: la pagina mostra la mappa Internet, quindi si aggiungono i terremoti presi dalla rete.
        watch_rivers: segue almeno un idrometro: l'avviso vale con qualunque mappa."""
        now = time.time()
        central, off, boards_now = self.central, set(self.sources_off), list(self.boards.values())
        bridge_board = next((b.id for b in boards_now if central and getattr(b.driver, "central", None) is central), "")
        shown = lambda layer, source: f"{layer} {source}" not in off
        with self.lock:
            event = replace(self.event) if self.event else None  # una copia: un'altra postazione può cambiarlo
            past = [{"id": e.id, "name": e.name, "opened": e.opened, "days": [str(d) for d in self.event_days(e)]} for e in self.events if e.closed is not None][:5]
            for key in [k for k, n in self.nodes.items() if n.internet and now - n.last_seen > (bridge_data.RADIOS_AGE if n.network == BRIDGE and bridge_data.radio_key(n.node_id).startswith("DMR") else INTERNET_AGE)
                        and not (event and event.follows(n.node_id))]:
                del self.nodes[key]
            everyone = sorted((asdict(n) for n in self.nodes.values()), key=lambda n: -n["last_seen"])
            for n in everyone:
                n["station"] = self.device(n["board_id"], n["node_id"])
                n["role"], n["role_why"] = self.tracks.role(n["station"], internet)  # sulle mappe solo radio, solo da quello che si è sentito via radio
            nodes = [n for n in everyone if not n["internet"]]
            # gli operatori servono sempre, per i contatti: sulle mappe solo radio la pagina non li disegna
            far = [n for n in everyone if n["internet"] and (internet or n["network"] == BRIDGE or event and event.follows(n["node_id"]))]
            self.quakes = [q for q in self.quakes if q.ts > now - quakes.SHOWN]
            shaken, shaken_online = [q for q in self.quakes if q.radio], [q for q in self.quakes if not q.radio]
            self.volcanoes = [n for n in self.volcanoes if n.ts > now - volcanoes.KEEP]
            self.roads = [r for r in self.roads if r.ts > now - roads.KEEP]
            streets, notices = list(self.roads), list(self.volcanoes)
        streets = sources.kept("roads", streets, off, boards_now)
        from_bridge = [r for r in streets if not r.radio and bridged(r)]
        streets = roads.merged([r for r in streets if r.radio or internet and not bridged(r)], from_bridge)
        streets = sorted(({**asdict(r), "radio": r.radio, "bridge": bridged(r), "current": now - r.ts < roads.ON_MAP and r.level > 0} for r in streets), key=lambda r: -r["ts"])
        notices = sources.kept("volcanoes", notices, off, boards_now)
        told = bridge_data.notices(bridge_board, central) if central else []
        for n in nodes + far:
            n["bridge"], n["off"] = n["network"] == BRIDGE, not shown("stations", n["board_id"])
        for n in nodes:
            if n["lat"] is None and n["node_id"].upper() in self.positions:
                n["lat"], n["lon"] = self.positions[n["node_id"].upper()]
        spots = {n["node_id"].upper(): (n["lat"], n["lon"]) for n in far if n["lat"] is not None}
        weather = self._readings(now, internet, off, spots, "weather")
        if internet:
            weather = weather + self._airports(now, off, weather, "weather")
        boards = [{"id": b.id, "name": b.name, "firmware": b.driver.firmware, "status": b.status,
                   "error": b.error, "last_contact": b.last_contact, "internet": b.driver.internet, "info": b.driver.info, "max_text_bytes": b.driver.max_text_bytes} for b in self.boards.values()]
        calls = [getattr(b.driver, "callsign", "") for b in self.boards.values()]
        found = self.store.filtered(chosen, calls, now - 86400, event=event)
        self.multi.attach(found["messages"])
        info = None
        if event:
            contacts = {call: None for call in event.members}
            automatic = self.weather_stations()
            for n in nodes + far:
                n["operator"] = self.counts(event, n["board_id"], n["node_id"], automatic)
            heard = [(n["station"], n["last_seen"]) for n in nodes if n["operator"]]
            heard += [(w["station"], w["ts"]) for w in weather if not w["internet"] and self.counts(event, w["board_id"], w["station"], automatic)]
            for call, ts in [*heard, *found["contacts"].items()]:
                if event.follows(call):
                    contacts[base(call)] = max(ts, contacts[base(call)] or 0)
            via_net = {}
            for call, ts in [*((n["node_id"], n["last_seen"]) for n in far if n["operator"]), *found["contacts_net"].items()]:
                if event.follows(call):
                    via_net[base(call)] = max(ts, via_net.get(base(call), 0))
            levels = event.levels(contacts, calls, now,
                                  self.settings["silence_warn"], self.settings["silence_alarm"], via_net, self._lost(event), self.link.back)
            confirmed = {}  # chi ha risposto con una conferma di consegna, e quando
            for call, ts in found["confirmed"].items():
                if event.follows(call):
                    confirmed[base(call)] = max(ts, confirmed.get(base(call), 0))
            devices = {}  # apparati sentiti di ogni operatore, fra cui scegliere
            for call, ts, net in [*((n["node_id"], n["last_seen"], n["internet"]) for n in everyone if not dmr.is_board(n["board_id"]) and not (n["network"] == BRIDGE and bridge_data.radio_key(n["node_id"]).startswith("DMR"))),
                                  *((c, ts, False) for c, ts in found["contacts"].items()),
                                  *((c, ts, True) for c, ts in found["contacts_net"].items())]:
                if base(call) in contacts and "-" in call:
                    known = devices.setdefault(base(call), {})
                    if call.upper() not in known or ts > known[call.upper()]["ts"]:
                        known[call.upper()] = {"id": call.upper(), "ts": ts, "internet": net, "weather": call.upper() in {c for _, c in automatic}}
            info = {**asdict(event), "heard": {c: sorted(d.values(), key=lambda x: x["id"]) for c, d in devices.items()}, "pending": found["pending"], "contacts": contacts, "online": via_net, "confirmed": confirmed, "levels": levels,
                    "recipients": self.recipients(event, everyone),
                    "points": [{**asdict(p), "by": by.get(p.id, (0, ""))[1]} for by in [self.store.shared_points(event.id)] for p in self.store.event_points(event.id)
                               if p.removed is None and (not by.get(p.id, (0, ""))[1] or shown("points", bridge_board))],
                    "days": [str(d) for d in self.event_days(event)], "rivers": self.store.event_rivers(event.id)}
            for n in nodes + far:
                n["level"] = levels[base(n["station"])] if n["operator"] else ""
                n["confirmed"] = found["confirmed"].get(n["node_id"].upper()) if n["operator"] else None  # non è una posizione: last_seen resta quello
        # l'avviso guarda solo i dati via radio, qualunque mappa sia aperta
        own = [(n["lat"], n["lon"]) for n in nodes if n["lat"] is not None and (n["own"] or n["node_id"].upper() in {c.upper() for c in calls})]
        own += [self.positions[c.upper()] for c in calls if c.upper() in self.positions]
        told_quakes = bridge_data.shaken(bridge_board, central, now) if central else []
        near_bridge = [] if own else [(n["lat"], n["lon"]) for n in far if n["bridge"] and n.get("operator") and n["lat"] is not None]  # una centrale isolata può non avere una posizione sua
        strong = quakes.alarms([*shaken, *(q for q in told_quakes if not any(quakes.same(k, q) for k in shaken))], own or near_bridge, now)
        for q in strong:
            q["from_operators"] = not own
        # Lo stesso apparato sentito via radio e da Internet: un solo punto. Vince la radio, salvo un operatore con dati molto più nuovi.
        # Sulle mappe solo radio quello da Internet non si disegna: niente da nascondere.
        heard_radio = {bridge_data.radio_key(n["station"]): n for n in nodes if n["lat"] is not None and not n["off"]}
        from_net = {bridge_data.radio_key(n["station"]): n for n in far if internet and not n["bridge"] and not n["off"] and n["lat"] is not None}
        for n in far:
            if n["off"] or not (internet or n["bridge"]):
                continue
            twin = heard_radio.get(bridge_data.radio_key(n["station"]))
            other = from_net.get(bridge_data.radio_key(n["station"])) if n["bridge"] and not twin else None
            if other and n["lat"] is not None:  # da APRS-IS e dai bollettini: vale la posizione più recente
                (n if (other["located"] or 0) >= n["located"] else other)["double"] = True
            if twin and n["lat"] is not None:
                newer = n.get("operator") and not twin["own"] and n["located"] - (twin["located"] or 0) > NEWER
                (twin if newer else n)["double"] = True
        online = [*shaken_online, *(q for q in self.feed.get() if q.ts > now - quakes.SHOWN)] if internet else []
        shaken, online, told_quakes = (sources.kept("quakes", x, off, boards_now) for x in (shaken, online, told_quakes))
        shaken = quakes.merged(quakes.merged(shaken, online), told_quakes)
        watch_rivers = watch_rivers or bool(info and info["rivers"])  # quelli dell'evento valgono per tutte le postazioni
        told_rivers = bool(central and central.rivers)
        levels_now = rivers.with_radio(self.rivers.get(), central) if internet or watch_rivers or told_rivers else []
        river_net = internet and shown("rivers", sources.CFR)
        river_told = central if shown("rivers", bridge_board) else None
        drawn_rivers = rivers.with_radio(self.rivers.items, river_told, only=not river_net) if river_net or river_told else []
        with self.lock:  # None = non si sa ancora: gli avvisi già dati restano
            river_alarms = rivers.alarms(levels_now, self.river_held) if levels_now else None
        here = self._own_meshcom()
        same, other = self._shared(event), next((d.other for d in self._bulletins()), "")
        return {"quakes": [{**asdict(q), "radio": q.radio, "bridge": bridged(q)} for q in shaken],
                "roads": streets, "quake_alarms": strong, "own_position": bool(own or near_bridge),
                "quake_feed": self.feed.state() if internet else None,
                "volcanoes": [{**asdict(n), "radio": n.radio, "bridge": bridged(n)} for n in
                              volcanoes.current([n for n in notices if n.radio or internet], [*sources.kept("volcanoes", self.vona.get() if internet else [], off, boards_now), *sources.kept("volcanoes", told, off, boards_now)])],
                "volcano_feed": self.vona.state() if internet else None,
                "rivers": [{**asdict(r), "state": r.state, "trend": r.trend} for r in drawn_rivers],
                "river_alarms": river_alarms, "river_times": {r.code: r.ts for r in levels_now if r.level is not None},
                "river_feed": {**self.rivers.state(), "radio": {"time": max(r["ts"] for r in list(central.rivers.values())), "heard": central.heard, "bridge": central.bridge} if told_rivers else None} if internet or watch_rivers or told_rivers else None,
                "sources": {"layers": sources.LAYERS, "off": self.sources_off, "list": [*sources.available(boards_now), *sources.air(self.airband.state(), max((w["ts"] for w in weather if w["board_id"] == airband.BOARD), default=None)), *sources.sea(self.airband.ships(), self.fleet.last), *sources.web(self.link.state(), {"rivers": self.rivers.time, "quakes": self.feed.time, "metars": self.metars.time})]},
                "bridge": {"name": central.bridge, "who": other, "from": central.origin, "heard": central.heard, "late": central.late if central.skewed else None,
                           "event": bridge_data.event_state(central, event, info["rivers"] if info else {}, same, self.bridge_ignored(event)),
                           "points": bridge_data.points(central) if shown("points", bridge_board) and not same else []} if central and central.heard else None,
                "bulletins": {"live": self.bulletins_live, "boards": [d.state() for d in self._bulletins()]},
                "now": now, "clock": self.clock.state(), "net": self.link.state(), "backup": backup.state(), "disk": self.disk(), "boards": boards, "nodes": nodes + far, "weather": weather,
                "dmr": self.dmr_state(), "airband": self.airband.state(), "ais": self.airband.ships(), "ships": self.fleet.state(now, (here.lat, here.lon) if here else None) if "ships ais" not in off else [], "corrections": {**self.metars.state(), "stations": self.errors.state()}, "settings": self.settings, "sending": self.multi.state(), "event": info, "past_events": past,
                "messages": found["messages"], "hidden": found["hidden"], "groups": found["groups"]}
