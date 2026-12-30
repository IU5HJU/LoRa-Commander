"""Evento di protezione civile: un nome e i nominativi impegnati. È comune a tutte le postazioni collegate al programma."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from .filters import DIRECT

CALL = re.compile(r"(?=[A-Z0-9]*[0-9])(?=[A-Z0-9]*[A-Z])(?:DMR[0-9]{1,8}(?:G[0-9]{1,2})?|[A-Z0-9]{3,10})")
DEVICE = re.compile(CALL.pattern + r"-[A-Z0-9]{1,2}")
RADIO = re.compile(r".+-DMR\d+(?:G\d+)?")  # radio DMR abbinata a mano a un operatore (hub.device)
DMR = re.compile(r"DMR0*([1-9]\d{0,7})(G\d{1,2})?")  # radio DMR che sta nell'evento da sola, con il suo ID: di base non è di un radioamatore
BEFORE = 86400  # spesso l'evento si apre a cose iniziate: si vedono anche i messaggi del giorno prima
MAX_CALLS = 200
SENDER = "substr(upper(sender) || '-', 1, instr(upper(sender) || '-', '-') - 1)"
RECIPIENT = SENDER.replace("sender", "recipient")


def base(call: Optional[str]) -> str:
    """Il nominativo senza il numero dell'apparato: IZ5IOF-11 e IZ5IOF-7 sono lo stesso operatore."""
    return (call or "").strip().upper().split("-")[0]


def read_devices(text: str) -> Dict[str, List[str]]:
    """Operatori e apparati da seguire: "IU5HJU-9" segue solo quello, "IU5HJU" (elenco vuoto) tutti."""
    found, whole = {}, set()
    for word in re.split(r"[\s,;]+", text.strip().upper()):
        word = DMR.sub(r"DMR\1\2", word.rstrip("-"))
        if not word:
            continue
        if CALL.fullmatch(word):
            whole.add(word)
        elif not DEVICE.fullmatch(word):
            raise ValueError(f"nominativo non valido: {word[:20]}")
        devices = found.setdefault(base(word), [])
        if word != base(word) and word not in devices:
            devices.append(word)
    return {call: [] if call in whole else devices for call, devices in found.items()}


def read_calls(text: str) -> List[str]:
    """Nominativi separati da virgole, spazi o righe; ValueError se uno non è credibile."""
    return list(read_devices(text))


def places(values: Iterable[str]) -> str:
    return "(" + ",".join("?" * len(list(values))) + ")"


@dataclass
class Event:
    name: str
    opened: float
    members: List[str] = field(default_factory=list)
    blocked: List[str] = field(default_factory=list)
    closed: Optional[float] = None
    id: Optional[int] = None
    devices: Dict[str, List[str]] = field(default_factory=dict)  # apparati scelti; chi manca si segue con tutti
    added: Dict[str, float] = field(default_factory=dict)  # si ricava dalle operazioni registrate
    joined: Dict[str, float] = field(default_factory=dict)  # come sopra, ma cambiare apparato non lo sposta

    @classmethod
    def create(cls, name: str, calls: str) -> "Event":
        name = " ".join(name.split())
        if not 1 <= len(name) <= 60:
            raise ValueError("scrivi il nome dell'evento (massimo 60 caratteri)")
        event = cls(name, time.time())
        event.change("add", calls)
        return event

    def change(self, action: str, text: str, fresh: Iterable[str] = ()) -> None:
        """add = fa parte dell'evento, block = si nasconde, remove = né l'uno né l'altro, device = cambia solo l'apparato seguito.
        fresh: chi non era in silenzio, per cui con il nuovo apparato il conto riparte."""
        calls = read_devices(text)
        if not calls:
            raise ValueError("scrivi almeno un nominativo")
        if action == "device" and not set(calls) <= set(self.members):  # tolto nel frattempo da un'altra postazione
            raise ValueError("questo operatore non è più nell'evento")
        inside = action in ("add", "device")
        members = [c for c in self.members if inside or c not in calls]
        members += [c for c in calls if action == "add" and c not in members]
        blocked = [c for c in self.blocked if c not in calls] + (list(calls) if action == "block" else [])
        if len(members) + len(blocked) > MAX_CALLS:
            raise ValueError(f"troppi nominativi (massimo {MAX_CALLS})")
        self.members, self.blocked = members, blocked
        self.start(action, {c: d for c, d in calls.items() if action != "device"}, time.time())
        self.start("device_new", {c: d for c, d in calls.items() if action == "device" and c in fresh}, time.time())
        self.devices = {c: d for c, d in {**self.devices, **calls}.items() if d and c in members}

    def follows(self, device: Optional[str]) -> bool:
        """Questo apparato è di un operatore ed è fra quelli da seguire?"""
        call, device = base(device), (device or "").strip().upper()
        return call in self.members and (call not in self.devices or device in self.devices[call] or bool(RADIO.fullmatch(device)))

    def start(self, action: str, calls: Dict[str, List[str]], ts: float) -> None:
        """Da quando si conta il silenzio: chi viene inserito ora, anche se c'era già, non è già in ritardo.
        Vale anche per chi cambia apparato (device_new), ma non se taceva già (device): così l'allarme non si spegne per sbaglio."""
        for call in list(self.added) if action == "reopen" else calls:
            if action in ("remove", "block"):
                self.added.pop(call, None)
                self.joined.pop(call, None)
                continue
            self.added[call] = self.joined[call] = ts

    def levels(self, contacts: dict, own: Iterable[str], now: float, warn: int, alarm: int,
               net: Optional[dict] = None, lost=None, back: Optional[float] = None) -> Dict[str, str]:
        """Stato di ogni operatore: "ok", "wait" (non ancora sentito, ma è presto), "warn" o "alarm" dopo quei minuti di silenzio.
        Il silenzio di prima che lo si aggiungesse non conta. Cambiare apparato a chi già tace invece non lo scusa.

        net: contatti da Internet; lost e back: quando Internet è mancata e quando è tornata. Chi si sentiva solo da lì è "unknown", non
        verificabile, e non passa mai ad allarme da solo: siamo noi a non sentirlo. Tornata Internet, ha il tempo del preallarme per farsi risentire."""
        own = {c.upper() for c in own if c}
        net, missed, since = net or {}, lost if isinstance(lost, dict) else None, lost  # lost può essere diverso per ognuno: vedi hub._lost
        ours = {base(c) for c in own}  # la nostra stazione non va cercata, un nostro apparato scelto per il campo sì
        out = {}
        for call in self.members:
            by_radio, by_net = contacts.get(call), net.get(call)
            lost = missed.get(call) if missed is not None else since
            heard = max(by_radio or 0, by_net or 0) or None
            # Quando Internet è mancata si sentiva da lì e non via radio, e da allora non si è più sentito.
            blind = bool(lost and by_net and by_net >= lost - alarm * 60 and by_net <= (back or now) and (by_radio or 0) < lost - warn * 60)
            if blind and back:
                heard = max(heard, back)
            minutes = (now - (max(heard, self.joined.get(call, self.opened)) if heard else self.added.get(call, self.opened))) / 60
            if call in ours and set(self.devices.get(call, own)) <= own:
                out[call] = "ok"
            elif blind and (not back or now - back <= warn * 60):
                out[call] = "unknown"
            else:
                out[call] = "alarm" if minutes > alarm else "warn" if minutes > warn else "ok" if heard and (now - heard) / 60 <= warn else "wait"
        return out

    def during(self, steps: Iterable[dict], since: float, until: float) -> Tuple["Event", Dict[str, float]]:
        """L'elenco com'era in quel periodo, rifacendo le operazioni registrate. Ritorna l'evento com'era alla fine, in cui però gli operatori
        sono tutti quelli presenti anche solo per un po', con gli apparati seguiti allora; e, di chi alla fine non c'era più, quando è stato tolto."""
        then, gone, chosen = Event(self.name, self.opened, closed=self.closed, id=self.id), {}, {}
        for step in steps:
            action = {"open": "add", "device_new": "device"}.get(step["action"], step["action"])
            if step["ts"] > until or action not in ("add", "device", "block", "remove") or not step["calls"]:
                continue
            before, devices = then.members, then.devices
            try:
                then.change(action, step["calls"])
            except ValueError:  # un'operazione che oggi non sarebbe accettata non deve impedire il registro
                continue
            for call in before:
                if call not in then.members and step["ts"] >= since:
                    gone[call], chosen[call] = step["ts"], devices.get(call)
            for call in then.members:
                gone.pop(call, None)
        then.members = [*then.members, *gone]
        then.devices = {**then.devices, **{call: chosen[call] for call in gone if chosen[call]}}
        return then, gone

    def pending(self, own: List[str]) -> Tuple[str, list]:
        """Diretti a noi da chi non è né nell'evento né bloccato: c'è da decidere."""
        known = [*self.members, *self.blocked, *own]
        return (f"(ts >= ? AND direction = 'rx' AND {DIRECT} AND {RECIPIENT} IN {places(own)}"
                f" AND {SENDER} NOT IN {places(known)})", [self.opened - BEFORE, *own, *known])

    def sql(self, own: List[str]) -> Tuple[str, list]:
        """Messaggi degli operatori (anche i nostri altri apparati), quelli inviati da qui e i diretti da decidere."""
        shown = [*self.members, *(c for c in own if c not in self.blocked)]
        pending, args = self.pending(own)
        return (f"((ts >= ? AND (direction = 'tx' OR {SENDER} IN {places(shown)})) OR {pending})",
                [self.opened - BEFORE, *shown, *args])
