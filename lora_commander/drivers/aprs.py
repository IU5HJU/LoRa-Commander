"""APRS su radio: un TNC in KISS su TCP (Dire Wolf con la scheda audio) e, se indicata, la radio via rigctld.

La trasmissione è spenta finché in options non c'è "tx": true con il proprio nominativo.
"""
from __future__ import annotations

import logging
import random
import re
import socket
import threading
import time
from dataclasses import dataclass
from typing import Iterable, Optional

from .. import aprs
from ..model import Message, Node
from ..weather import from_aprs
from ..rig import Rig
from .base import Driver, NotConnected, Sink

log = logging.getLogger("lora_commander")

FEND, FESC, TFEND, TFESC = b"\xc0", b"\xdb", b"\xdc", b"\xdd"
DESTINATION = "APZLRC"  # APZ = programma sperimentale
RIG_SECONDS = 15.0
REPEAT_SECONDS = 30.0
RETRY_SECONDS = 1800.0  # chi manda un messaggio numerato lo ripete finché non riceve la ricevuta
ACK_SECONDS = 15.0  # lo stesso messaggio arriva anche dai ripetitori: una sola ricevuta per volta
ACK_MOST = 5  # e poche in tutto: se non arrivano, insistere occupa solo la frequenza
PENDING_SECONDS = 3600.0
# Un messaggio senza ricevuta si ritrasmette dopo queste attese: spesso si perde in una collisione. Mai sotto i 30 secondi, perché i digipeater
# scartano i doppioni, e ogni volta più di rado, per non aggravare una frequenza già carica.
AGAIN = (30.0, 60.0, 120.0)
SPREAD = 2.0, 8.0  # secondi a caso in più: non si insiste al ritmo di un'altra stazione
GIVE_UP = 60.0  # dall'ultima trasmissione
QUIET_SECONDS = 300.0  # da Internet arriva sempre qualcosa: un silenzio così lungo è un guasto


def kiss_encode(frame: bytes) -> bytes:
    return FEND + b"\x00" + frame.replace(FESC, FESC + TFESC).replace(FEND, FESC + TFEND) + FEND


def kiss_decode(chunk: bytes, channel: int = 0) -> Optional[bytes]:
    """Il contenuto fra due FEND: ritorna la trama AX.25, o None se non è una trama di dati di quel canale."""
    if len(chunk) < 2 or chunk[0] != channel << 4:
        return None
    return chunk[1:].replace(FESC + TFEND, FEND).replace(FESC + TFESC, FESC)


@dataclass
class Sent:
    """Un nostro messaggio numerato."""
    to: str
    ref: str
    ts: float
    info: bytes
    next: float  # quando ritrasmetterlo, o darlo per perso
    times: int = 1
    open: bool = True  # aspetta ancora la ricevuta


class AprsDriver(Driver):
    settled = sum(AGAIN) + GIVE_UP + SPREAD[1] * len(AGAIN)
    in_flight = 10  # le ripetizioni sono rare: chi tace non deve far aspettare gli altri
    firmware = "APRS"
    network = "APRS / packet AX.25"

    def __init__(self, board_id: str, options: dict):
        super().__init__(board_id, options)
        self.host, self.port = str(options.get("host", "127.0.0.1")), int(options.get("port", 8011 if options.get("audio") else 8001))
        self.callsign = str(options.get("callsign", "")).upper()
        self.path = [str(p) for p in options.get("path", ["WIDE1-1", "WIDE2-1"])]
        self.internet = options.get("source") == "internet"
        self.channel = aprs.INTERNET_CHANNEL if self.internet else 0
        if self.internet:
            self.firmware, self.network = "APRS-IS, con Dire Wolf", "APRS-IS (Internet)"
        self.tx = options.get("tx") is True
        if options.get("audio"):  # Dire Wolf avviato con "radio": vedi direwolf.py
            if self.tx:
                raise ValueError(f"scheda {board_id}: con \"audio\" la trasmissione si accende dalla pagina Motore")
            self.use(False)
        if self.tx and self.internet:
            raise ValueError(f"scheda {board_id}: l'invio verso APRS-IS non c'è ancora")
        if self.tx:
            aprs.build_frame(self.callsign, DESTINATION, self.path, b"")  # nominativo e percorso validi
        self.max_text_bytes = 67 if self.tx else 0
        rig = options.get("rig")
        self.rig = Rig(str(rig.get("host", "127.0.0.1")), int(rig.get("port", 4532))) if rig is not None else None
        self.frequency = int(rig.get("frequency", 144_800_000)) if rig is not None else 0
        self.mode = str(rig.get("mode", "PKTFM")) if rig is not None else ""
        if not re.fullmatch(r"[A-Z-]{2,8}", self.mode or "FM"):
            raise ValueError(f"scheda {board_id}: modo radio non valido")
        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._sink: Optional[Sink] = None
        self._number = random.randrange(1000)
        self._pending: dict = {}  # numero del messaggio inviato -> Sent
        self.peers: Iterable["AprsDriver"] = ()  # le altre schede APRS: una ricevuta può arrivare da lì
        self.beacon = lambda now: None  # il nucleo ci mette il beacon di posizione, se la scheda è quella della radio (hub.py)
        self.beacon_heard = lambda by: None
        self._acked: dict = {}  # ricevute mandate: (mittente, numero) -> [quando, quante]
        self._seen: dict = {}  # messaggi recenti: i digipeater li ripetono

    def use(self, tx: bool) -> None:
        """Accende o spegne la trasmissione di una radio con scheda audio (pagina Motore)."""
        if tx:
            aprs.build_frame(self.callsign, DESTINATION, self.path, b"")
        self.tx, self.max_text_bytes = tx, 67 if tx else 0
        self.info = "riceve e trasmette" if tx else "sola ricezione"

    def run(self, sink: Sink, stop: threading.Event) -> None:
        with socket.create_connection((self.host, self.port), 5) as sock:
            sock.settimeout(0.2)
            # Una scheda Wi-Fi che si spegne non chiude il collegamento: senza controllo risulterebbe sempre online.
            for level, option, value in ((socket.SOL_SOCKET, "SO_KEEPALIVE", 1), (socket.IPPROTO_TCP, "TCP_KEEPIDLE", 20),
                                         (socket.IPPROTO_TCP, "TCP_KEEPINTVL", 10), (socket.IPPROTO_TCP, "TCP_KEEPCNT", 3)):
                if hasattr(socket, option):
                    sock.setsockopt(level, getattr(socket, option), value)
            tuned, next_rig, buffer = False, 0.0, b""
            self._sock, self._sink = sock, sink
            try:
                heard = time.monotonic()
                if not self.internet:  # collegati a Dire Wolf non vuol dire collegati ad APRS-IS: si aspetta il primo pacchetto
                    sink.online()
                while not stop.is_set():
                    if self.internet and time.monotonic() - heard > QUIET_SECONDS:
                        raise OSError("nessun dato da APRS-IS: controllare Internet e Dire Wolf")
                    self._repeat(sink, time.time())
                    self.beacon(time.time())
                    if self.rig and time.monotonic() >= next_rig:
                        next_rig = time.monotonic() + RIG_SECONDS
                        tuned = self._check_rig(tuned)
                    try:
                        data = sock.recv(4096)
                    except socket.timeout:
                        continue
                    if not data:
                        raise OSError("il TNC ha chiuso il collegamento")
                    *chunks, buffer = (buffer + data).split(FEND)
                    buffer = buffer[-2048:]
                    for chunk in chunks:
                        frame = kiss_decode(chunk, self.channel)
                        if frame:
                            heard = time.monotonic()
                            sink.online()
                            self.handle(frame, sink)
            finally:
                self._sock = None

    def _check_rig(self, tuned: bool) -> bool:
        """Sintonizza la radio una volta, poi legge solo la frequenza. Un guasto non ferma la ricezione."""
        try:
            if not tuned:
                self.rig.tune(self.frequency, self.mode)
            self.info = f"{self.rig.frequency() / 1e6:.3f} MHz"
            return True
        except (OSError, ValueError) as exc:
            self.info = "radio non raggiungibile"
            log.warning("scheda %s: %s", self.board_id, exc)
            return False

    def handle(self, raw: bytes, sink: Sink) -> None:
        try:
            frame = aprs.parse_frame(raw)
            packet = aprs.parse(frame)
        except ValueError:
            return
        if self.internet and packet.sender == "X":  # involucro di Dire Wolf con un contenuto che non si capisce
            return
        now = time.time()
        own = packet.sender == self.callsign
        # Un iGate LoRa con APRS-IS acceso manda anche ciò che prende da Internet: si riconosce dal percorso.
        internet = self.internet or any(p.startswith(("qA", "TCPIP", "TCPXX")) for p in frame.path)
        network = aprs.device_network(packet.device) if internet else None  # via radio la rete è quella della scheda
        if packet.symbol == "_":  # prima della posizione: così si sa già che è una stazione meteo
            reading = from_aprs(self.board_id, packet.sender, packet.comment, now)
            if reading:
                reading.internet, reading.network = internet, network
                sink.weather(reading)
        sink.node(Node(self.board_id, packet.sender, name=packet.sender, last_seen=now, lat=packet.lat,
                       lon=packet.lon, comment=packet.comment or None, own=own and not internet, internet=internet, network=network))
        if own and not internet and packet.kind == "message" and frame.repeated:
            self._outcome(packet.number, packet.addressee, "heard", frame.repeated[0], sink)
        if own and not internet and packet.kind == "position" and frame.repeated:
            self.beacon_heard(frame.repeated[0])
        if packet.kind in ("ack", "rej") and not own:
            if packet.addressee == self.callsign:
                self._outcome(packet.number, packet.sender, "delivered" if packet.kind == "ack" else "failed", packet.sender, sink, internet)
            for peer in self.peers:  # la radio può averla persa, ma un iGate l'ha portata su Internet
                if peer is not self and packet.addressee == peer.callsign and peer._sink:
                    peer._outcome(packet.number, packet.sender, "delivered" if packet.kind == "ack" else "failed", packet.sender, peer._sink, internet)
        if packet.kind != "message" or own:
            return
        if packet.number and packet.addressee == self.callsign and not internet:
            self._acknowledge(packet.sender, packet.number, now)
        key = (packet.sender, packet.addressee, packet.text, packet.number)
        self._seen = {k: t for k, t in self._seen.items() if now - t < (RETRY_SECONDS if k[3] else REPEAT_SECONDS)}
        if key in self._seen:
            return
        self._seen[key] = now
        recipient = None if packet.addressee.startswith("BLN") else packet.addressee
        sink.message(Message(self.board_id, "rx", packet.sender, packet.text, recipient=recipient, ts=now, internet=internet, network=network))

    def check_text(self, text: str) -> None:
        if any(c in "{|~" or not c.isprintable() for c in text):
            raise ValueError("il testo APRS non può contenere { | ~ o caratteri di controllo")

    def send_text(self, text: str, to: Optional[str] = None, ref: str = "") -> str:
        if not self.tx:
            raise ValueError("trasmissione disattivata")
        addressee = (to or "BLN0").upper()  # senza destinatario: bollettino a tutti
        if not re.fullmatch(r"[A-Z0-9-]{1,9}", addressee):
            raise ValueError("destinatario non valido")
        self.check_text(text)
        number = ""
        if to and ref and re.search(r"[A-Z]", addressee):  # a una stazione: con il numero, il suo apparato risponde con la ricevuta
            now = time.time()
            self._number = self._number % 999 + 1
            number = str(self._number)
            self._pending = {k: v for k, v in self._pending.items() if now - v.ts < PENDING_SECONDS}
        info = aprs.message_info(addressee, text, number)
        self._transmit(info)
        if number:  # solo se è partito
            self._pending[number] = Sent(addressee, ref, now, info, now + AGAIN[0] + random.uniform(*SPREAD))
        if number and self._sink:  # non da qui: aspetterebbe la fine di questo invio
            threading.Timer(0.2, self._sink.delivery, (ref, "accepted")).start()
        return self.callsign

    def _outcome(self, number: str, station: str, status: str, by: str, sink: Sink, internet: bool = False) -> None:
        """Un nostro messaggio ripetuto da un digipeater, o la risposta del destinatario."""
        sent = self._pending.get(number)
        if sent and station == sent.to:
            if status != "heard":
                sent.open = False
            sink.delivery(sent.ref, status, by=by, internet=internet)

    def _repeat(self, sink: Sink, now: float) -> None:
        """Ritrasmette i messaggi rimasti senza ricevuta; dopo l'ultima volta li dà per non confermati."""
        for sent in list(self._pending.values()):
            if not sent.open or now < sent.next:
                continue
            if sent.times > len(AGAIN) or not self.tx:  # trasmissione spenta nel frattempo: non si insiste
                sent.open = False
                sink.delivery(sent.ref, "failed")
                continue
            self._transmit(sent.info)
            sent.times += 1
            sent.next = now + (AGAIN[sent.times - 1] + random.uniform(*SPREAD) if sent.times <= len(AGAIN) else GIVE_UP)
            sink.transmitted(sent.ref, sent.times)

    def _acknowledge(self, sender: str, number: str, now: float) -> None:
        """Ricevuta automatica, solo a trasmissione accesa: senza, chi ci scrive ripete il messaggio."""
        if not self.tx:
            return
        self._acked = {k: v for k, v in self._acked.items() if now - v[0] < RETRY_SECONDS}
        last, times = self._acked.get((sender, number), (0.0, 0))
        if now - last < ACK_SECONDS or times >= ACK_MOST:
            return
        self._acked[sender, number] = (now, times + 1)
        try:
            self._transmit(aprs.message_info(sender, "ack" + number))
        except (NotConnected, ValueError) as exc:
            log.warning("scheda %s: ricevuta non inviata: %s", self.board_id, exc)

    def send_beacon(self, info: bytes, path: list) -> None:
        if not self.tx:
            raise ValueError("la trasmissione della radio è spenta: si permette in «Taratura e debug»")
        self._transmit(info, path)

    def _transmit(self, info: bytes, path: Optional[list] = None) -> None:
        frame = aprs.build_frame(self.callsign, DESTINATION, self.path if path is None else path, info)
        with self._lock:
            sock = self._sock
            if sock is None:
                raise NotConnected("TNC non collegato")
            try:
                sock.sendall(kiss_encode(frame))
            except OSError as exc:
                raise NotConnected(f"invio non riuscito: {exc}") from exc
