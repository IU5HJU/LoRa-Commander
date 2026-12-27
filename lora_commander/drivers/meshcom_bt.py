"""Scheda MeshCom via Bluetooth LE, con lo stesso protocollo dell'app per telefono.

Il nodo espone il servizio seriale Nordic (NUS). Il Pi si presenta con un saluto, che porta l'hash del PIN se il
nodo ne ha uno (--btcode); da lì il nodo manda i messaggi, le posizioni e il suo stato. Formato preso dai sorgenti
di icssw-org/MeshCom-Firmware (src/phone_frame.h, ble_phone_frame.h, aprs_functions.cpp, mh_phone.cpp).

Il nodo accetta un solo collegamento Bluetooth: se c'è il Pi, il telefono resta fuori, e viceversa.
Serve la libreria bleak (sudo apt install python3-bleak), caricata solo se si usa questo driver.

Elenco dei nodi vicini: python3 -m lora_commander --scan-bt
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import json
import logging
import re
import threading
import time
from typing import Optional

from ..model import Node
from .base import NotConnected, Sink
from .meshcom import DESTINATION, MeshComBase

log = logging.getLogger("lora_commander")

TO_NODE = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
FROM_NODE = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
NODE_NAME = re.compile(r"MC-[0-9a-f]{4}-(.+)", re.IGNORECASE)  # MC-1a2b-N0CALL-1
ADDRESS = re.compile(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}")
POSITION = re.compile(r"(\d{1,5}(?:\.\d+)?)([NS]).(\d{1,5}(?:\.\d+)?)([EW])")
BATTERY = re.compile(r"/B=(\d{1,3})")
MAX_TEXT = 160  # destinatario compreso: oltre, il nodo scarta il messaggio
SCAN_SECONDS = 15.0
ANSWER_SECONDS = 15.0
WRITE_SECONDS = 10.0
MAX_AGE = 7 * 86400  # un'ora del nodo più vecchia di così, o nel futuro, non è credibile

_scanning = threading.Lock()  # l'adattatore fa una ricerca per volta


def _bleak():
    try:
        import bleak
    except ImportError as exc:
        raise OSError("manca la libreria Bluetooth: sudo apt install python3-bleak") from exc
    return bleak


def hello(pin: int) -> bytes:
    digest = hashlib.sha256(b"%06d" % pin).digest() if pin else b""
    return bytes([4 + len(digest), 0x10, 0x20, 0x30]) + digest


def text_frame(text: str, to: Optional[str]) -> bytes:
    # Il destinatario c'è sempre: senza, un testo che inizia per "--" sarebbe un comando per il nodo.
    data = f"{{{to or '*'}}}{text}".encode("utf-8")
    if len(data) > MAX_TEXT:
        raise ValueError("testo troppo lungo per il nodo")
    return bytes([len(data) + 2, 0xA0]) + data


def _degrees(value: str) -> float:
    whole, minutes = divmod(float(value), 100)  # GGMM.mm
    return whole + minutes / 60


def parse_frame(data: bytes) -> Optional[dict]:
    """Da trama binaria (messaggio o posizione) al formato JSON dell'interfaccia UDP; None se è di altro tipo."""
    body = data[1:]
    if data[:1] != b"@" or body[:1] not in (b":", b"!"):
        return None
    source_end = body.index(b">", 6)
    target_end = body.index(body[:1], source_end + 1)
    text_end = body.index(b"\0", target_end + 1)
    checksum = body[text_end + 3:text_end + 5]
    if len(checksum) < 2 or sum(body[:text_end + 3]) & 0xFFFF != int.from_bytes(checksum, "big"):
        raise ValueError("somma di controllo errata")
    source = body[6:source_end].decode("ascii", "replace")
    if source == "response":  # risposta del nodo a un comando
        return None
    payload = body[target_end + 1:text_end].decode("utf-8", "replace")
    item = {"type": "msg", "src": source, "msg": payload,
            "dst": body[source_end + 1:target_end].decode("ascii", "replace").split(",")[-1]}
    heard = int.from_bytes(data[-5:-1], "big")  # ora del nodo, poi uno zero di riempimento
    if 0 <= time.time() - heard <= MAX_AGE:
        item["heard_at"] = float(heard)
    if body[:1] == b"!":
        position, battery = POSITION.match(payload), BATTERY.search(payload)
        if not position:
            return None
        lat, lat_dir, lon, lon_dir = position.groups()
        item.update(type="pos", lat=_degrees(lat), lat_dir=lat_dir, long=_degrees(lon), long_dir=lon_dir,
                    batt=int(battery[1]) if battery else 0)
    return item


class MeshComBluetoothDriver(MeshComBase):
    max_text_bytes = MAX_TEXT - 3  # "{*}"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.device = str(options.get("device", "")).strip()
        if not self.device:
            raise ValueError(f"scheda {board_id}: manca options.device (indirizzo Bluetooth o nominativo del nodo)")
        self.pin = int(options.get("pin") or 0)
        if not 0 <= self.pin <= 999999:
            raise ValueError(f"scheda {board_id}: il PIN Bluetooth ha al massimo 6 cifre")
        self._link = None  # (client, ciclo asyncio) mentre il nodo è collegato e ha accettato il saluto

    def run(self, sink: Sink, stop: threading.Event) -> None:
        asyncio.run(self._session(_bleak(), sink, stop))

    def _is_wanted(self, device, advertisement) -> bool:
        wanted = self.device.upper()
        if ADDRESS.fullmatch(wanted):
            return device.address.upper() == wanted
        name = (advertisement.local_name or device.name or "").upper()
        match = NODE_NAME.fullmatch(name)
        return name == wanted or bool(match and match[1] == wanted)

    async def _session(self, bleak, sink: Sink, stop: threading.Event) -> None:
        with _scanning:
            device = None if stop.is_set() else await bleak.BleakScanner.find_device_by_filter(
                self._is_wanted, timeout=SCAN_SECONDS)
        if stop.is_set():
            return
        if device is None:
            raise OSError(f"{self.device} non trovata via Bluetooth: è accesa, vicina e non collegata al telefono?")

        lost, answered = asyncio.Event(), asyncio.Event()

        def received(_, data):
            answered.set()
            sink.online()
            try:
                self.handle(bytes(data), sink)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                log.warning("scheda %s: dato non capito (%s)", self.board_id, exc)

        async with bleak.BleakClient(device, disconnected_callback=lambda _: lost.set()) as client:
            try:
                await client.start_notify(FROM_NODE, received)
                await client.write_gatt_char(TO_NODE, hello(self.pin), response=True)
                deadline = time.monotonic() + ANSWER_SECONDS
                while not stop.is_set():
                    if lost.is_set():
                        raise OSError("collegamento Bluetooth caduto" if answered.is_set()
                                      else "il nodo ha chiuso il collegamento: controllare il PIN")
                    if answered.is_set():
                        self._link = (client, asyncio.get_running_loop())
                    elif time.monotonic() > deadline:
                        raise OSError("il nodo non risponde al saluto: controllare il PIN")
                    await asyncio.sleep(0.1)
            finally:
                self._link = None

    def handle(self, data: bytes, sink: Sink) -> None:
        if data[:1] == b"D":
            return self._handle_status(json.loads(data[1:].rstrip(b"\0").decode("utf-8", "replace")), sink)
        item = parse_frame(data)
        if item:
            sender = item["src"].split(",")[0]
            item["src_type"] = "node" if sender == self.callsign else "lora"
            self.handle_item(item, sink)

    def _handle_status(self, item: dict, sink: Sink) -> None:
        # Questi dati possono contenere PIN e password del Wi-Fi: non scriverli mai nel registro.
        kind, call = item.get("TYP"), str(item.get("CALL") or "")
        if kind == "I" and call:
            self.callsign = call
        elif kind == "MH" and call and "AGE" in item:  # stazione sentita direttamente, AGE minuti fa
            sink.node(Node(self.board_id, call, name=call, last_seen=time.time() - 60 * float(item["AGE"]),
                           rssi=item.get("RSSI"), snr=item.get("SNR")))

    def send_text(self, text: str, to: Optional[str] = None, ref: str = "") -> str:
        if to:
            to = to.upper()  # come fa il nodo: serve per riconoscere l'eco
            if not DESTINATION.fullmatch(to):
                raise ValueError("destinatario non valido (nominativo o gruppo, al massimo 9 caratteri)")
        frame = text_frame(text, to)
        link = self._link
        if link is None:
            raise NotConnected("scheda non collegata")
        client, loop = link
        entry = self._expect_echo(None if to == "*" else to, text)
        writing = client.write_gatt_char(TO_NODE, frame, response=True)
        try:
            future = asyncio.run_coroutine_threadsafe(writing, loop)
        except RuntimeError as exc:  # collegamento chiuso proprio ora
            writing.close()
            self._forget_echo(entry)
            raise NotConnected("scheda non collegata") from exc
        try:
            future.result(WRITE_SECONDS)
        except (Exception, concurrent.futures.CancelledError) as exc:
            future.cancel()
            self._forget_echo(entry)
            raise NotConnected(f"invio non riuscito: {exc or type(exc).__name__}") from exc
        return self.callsign or self.board_id


async def list_nodes() -> None:
    print(f"Cerco nodi MeshCom per {SCAN_SECONDS:.0f} secondi...")
    found = await _bleak().BleakScanner.discover(timeout=SCAN_SECONDS, return_adv=True)
    nodes = [(adv.rssi, address, adv.local_name or device.name or "") for address, (device, adv) in found.items()]
    nodes = sorted((n for n in nodes if NODE_NAME.fullmatch(n[2])), reverse=True)
    for rssi, address, name in nodes:
        print(f"{address}  {name}  {rssi} dBm")
    if not nodes:
        print(f"Nessun nodo MeshCom trovato ({len(found)} altri dispositivi Bluetooth vicini).")

