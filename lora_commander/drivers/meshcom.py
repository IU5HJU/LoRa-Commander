"""Scheda MeshCom in rete (Wi-Fi), con l'interfaccia "extern UDP" del firmware.

Il nodo manda al Pi, sulla porta 1799, un oggetto JSON per ogni messaggio e posizione che vede; il Pi
gli scrive sulla stessa porta. Formato preso dai sorgenti di icssw-org/MeshCom-Firmware
(src/extudp_functions.cpp, src/extern_msg_json.h). Sul nodo vanno dati:

    --extudpip <indirizzo del Pi>
    --extudp on

UDP non ha collegamento né password: si accettano solo i datagrammi che arrivano dall'indirizzo del nodo.
"""
from __future__ import annotations

import json
import logging
import queue
import re
import socket
import threading
import time
from datetime import datetime, timezone
from typing import Optional

from ..model import Message, Node
from ..weather import from_meshcom
from .base import Driver, NotConnected, Sink

log = logging.getLogger("lora_commander")

PORT = 1799
MAX_DATAGRAM = 254  # il nodo ne legge al massimo tanti
DESTINATION = re.compile(r"\*|[A-Za-z0-9-]{1,9}")
ACK_TEXT = re.compile(r".{9}:(ack|rej)\d{3}")  # ricevute di servizio, non messaggi
ACK_REQUEST = re.compile(r"\{\d{3}$")  # coda aggiunta ai messaggi diretti
SERVICE_TEXT = ("{CET}", "{SET}")  # ora e comandi trasmessi in automatico, non messaggi
ACK_STATUS = {0: "heard", 1: "gateway", 2: "delivered", 3: "failed", 4: "held"}
ECHO_SECONDS = 30.0


class _Listener:
    """Un socket per porta, condiviso: tutti i nodi MeshCom scrivono sulla stessa."""

    _all: dict = {}
    _lock = threading.Lock()

    def __init__(self, address):
        self.address = address
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(address)
        except OSError:
            self.sock.close()
            raise
        self.sock.settimeout(0.2)
        self.queues: dict = {}  # IP del nodo -> coda
        self.closed = False
        self.thread = threading.Thread(target=self._read, name="meshcom-udp", daemon=True)

    def _read(self):
        while not self.closed:
            try:
                data, (ip, _) = self.sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError as exc:
                if not self.closed:
                    log.warning("meshcom: ricezione interrotta: %s", exc)
                    for q in list(self.queues.values()):
                        q.put(None)
                return
            q = self.queues.get(ip)
            if q is not None:
                q.put(data)

    @classmethod
    def join(cls, address, ip: str) -> "tuple[_Listener, queue.Queue]":
        with cls._lock:
            listener = cls._all.get(address)
            if listener is None or not listener.thread.is_alive():
                listener = cls._all[address] = cls(address)
                listener.thread.start()
            if ip in listener.queues:
                raise ValueError(f"due schede MeshCom con lo stesso indirizzo {ip}")
            q = listener.queues[ip] = queue.Queue(maxsize=1000)
            return listener, q

    def leave(self, ip: str) -> None:
        with self._lock:
            self.queues.pop(ip, None)
            if self.queues:
                return
            self.closed = True
            self._all.pop(self.address, None)
        self.thread.join(timeout=2)
        self.sock.close()


class MeshComBase(Driver):
    """Quello che non dipende da come il nodo è collegato (rete o Bluetooth)."""
    firmware = "MeshCom"
    network = "MeshCom"
    max_text_bytes = 150

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.callsign = str(options.get("callsign", ""))
        self._sent: list = []  # (scadenza, destinatario, testo): per riconoscere l'eco del nodo
        self._lock = threading.Lock()

    def handle_item(self, item: dict, sink: Sink) -> None:
        """Consegna un messaggio o una posizione, nel formato JSON dell'interfaccia UDP del nodo."""
        kind, origin = item.get("type"), item.get("src_type")
        if kind not in ("msg", "pos"):
            return
        path = str(item["src"]).split(",")  # mittente, poi chi ha ripetuto
        sender = path[0]
        own = origin == "node"
        internet = origin == "udp"  # con il gateway acceso il nodo passa anche ciò che riceve dal server MeshCom
        if own:
            self.callsign = sender
        seen = item.get("heard_at") or time.time()  # via Bluetooth il nodo dice quando ha ricevuto
        # RSSI e SNR sono dell'ultimo salto: valgono per il mittente solo se sentito direttamente.
        direct = origin == "lora" and len(path) == 1 and (item.get("rssi"), item.get("snr")) != (0, 0)
        rssi = item.get("rssi") if direct else None
        snr = item.get("snr") if direct else None

        if kind == "pos":
            lat, lon = _coordinate(item, "lat", "lat_dir", "S"), _coordinate(item, "long", "long_dir", "W")
            if (lat, lon) == (0, 0):
                lat = lon = None
            battery = item.get("batt")
            sink.node(Node(self.board_id, sender, name=sender, last_seen=seen, lat=lat, lon=lon,
                           rssi=rssi, snr=snr, battery=int(battery) if battery else None, own=own, internet=internet))
            return

        text = str(item["msg"])
        if ACK_TEXT.fullmatch(text):
            return
        destination = str(item.get("dst") or "*").split(",")[0]
        recipient = None if destination == "*" else destination
        if recipient and not recipient.isdigit():
            text = ACK_REQUEST.sub("", text)
        if own and self._is_echo(recipient, text):
            return
        if not own and sender != self.callsign:
            sink.node(Node(self.board_id, sender, name=sender, last_seen=seen, rssi=rssi, snr=snr, internet=internet))
        if text.startswith("{CET}") and not item.get("heard_at"):  # si chiama CET ma è l'ora UTC
            try:
                sink.network_time(datetime.strptime(text[5:24], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
            except ValueError:
                pass
        if text.startswith(SERVICE_TEXT):
            return
        radio_id = str(item["msg_id"]).upper() if own and item.get("msg_id") else None
        sink.message(Message(self.board_id, "tx" if own else "rx", sender, text, recipient=recipient,
                             ts=seen, rssi=rssi, snr=snr, radio_id=radio_id, internet=internet))

    def _is_echo(self, recipient: Optional[str], text: str) -> bool:
        with self._lock:
            now = time.monotonic()
            self._sent = [s for s in self._sent if s[0] > now]
            for entry in self._sent:
                # nei messaggi diretti il nodo cambia "{" in "("
                if entry[1] == recipient and entry[2].replace("{", "(") == text.replace("{", "("):
                    self._sent.remove(entry)
                    return True
        return False

    def _expect_echo(self, to: Optional[str], text: str) -> tuple:
        entry = (time.monotonic() + ECHO_SECONDS, to, text)
        with self._lock:
            self._sent.append(entry)
        return entry

    def _forget_echo(self, entry: tuple) -> None:
        with self._lock:
            if entry in self._sent:
                self._sent.remove(entry)


class MeshComDriver(MeshComBase):
    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.host = str(options.get("host", ""))
        if not self.host:
            raise ValueError(f"scheda {board_id}: manca options.host (indirizzo del nodo MeshCom)")
        self.port = int(options.get("port", PORT))
        self.listen = (str(options.get("listen", "0.0.0.0")), int(options.get("listen_port", PORT)))
        self._link = None  # (socket, indirizzo del nodo) mentre run() è attivo

    def run(self, sink: Sink, stop: threading.Event) -> None:
        ip = socket.gethostbyname(self.host)
        listener, inbox = _Listener.join(self.listen, ip)
        try:
            self._link = (listener.sock, (ip, self.port))
            while not stop.is_set():
                try:
                    data = inbox.get(timeout=0.2)
                except queue.Empty:
                    continue
                if data is None:
                    raise OSError("ricezione UDP interrotta")
                sink.online()
                try:
                    self.handle(data, sink)
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    log.warning("scheda %s: dato non capito (%s)", self.board_id, exc)
        finally:
            self._link = None
            listener.leave(ip)

    def handle(self, data: bytes, sink: Sink) -> None:
        item = json.loads(data.decode("utf-8", errors="replace"))
        kind = item.get("type")
        if kind == "msgid":  # il nodo ha accettato un nostro messaggio e gli ha dato il suo codice
            if item.get("ref"):
                sink.delivery(str(item["ref"]), "accepted", new_id=str(item["msg_id"]).upper())
        elif kind == "ack":
            status = ACK_STATUS.get(item["status"])
            if status:
                sink.delivery(str(item["msg_id"]).upper(), status, by=str(item.get("from") or "") or None,
                              internet=str(item.get("via") or "lora").lower() != "lora")
        elif kind == "tele":  # accompagna ogni posizione, anche di chi non ha sensori
            reading = from_meshcom(self.board_id, str(item["src"]).split(",")[0], item, time.time())
            if reading:
                sink.weather(reading)
        else:
            self.handle_item(item, sink)

    def send_text(self, text: str, to: Optional[str] = None, ref: str = "") -> str:
        destination = to or "*"
        if not DESTINATION.fullmatch(destination):
            raise ValueError("destinatario non valido (nominativo o gruppo, al massimo 9 caratteri)")
        item = {"type": "msg", "dst": destination, "msg": text}
        data = json.dumps(item, ensure_ascii=False).encode("utf-8")
        with_ref = json.dumps({**item, "ref": ref}, ensure_ascii=False).encode("utf-8")
        if ref and len(with_ref) <= MAX_DATAGRAM:  # senza ref parte lo stesso, ma senza conferme
            data = with_ref
        if len(data) > MAX_DATAGRAM:
            raise ValueError("testo troppo lungo per il nodo")
        link = self._link
        if link is None:
            raise NotConnected("scheda non collegata")
        entry = self._expect_echo(to, text)
        try:
            link[0].sendto(data, link[1])
        except OSError as exc:
            self._forget_echo(entry)
            raise NotConnected(f"invio non riuscito: {exc}") from exc
        return self.callsign or self.board_id


def _coordinate(item: dict, key: str, direction: str, negative: str) -> float:
    value = abs(float(item[key]))
    return -value if item.get(direction) == negative else value
