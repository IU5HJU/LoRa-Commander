"""Evento di protezione civile: un nome e i nominativi impegnati. È comune a tutte le postazioni collegate al programma."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from .filters import DIRECT

CALL = re.compile(r"(?=[A-Z0-9]*[0-9])(?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,10}")
DEVICE = re.compile(CALL.pattern + r"-[A-Z0-9]{1,2}")
BEFORE = 86400  # spesso l'evento si apre a cose iniziate: si vedono anche i messaggi del giorno prima
MAX_CALLS = 200
SILENT = 1800  # un operatore che non si sente da più tempo va cercato
SENDER = "substr(upper(sender) || '-', 1, instr(upper(sender) || '-', '-') - 1)"
RECIPIENT = SENDER.replace("sender", "recipient")


def base(call: Optional[str]) -> str:
    """Il nominativo senza il numero dell'apparato: IZ5IOF-11 e IZ5IOF-7 sono lo stesso operatore."""
    return (call or "").strip().upper().split("-")[0]


def read_devices(text: str) -> Dict[str, List[str]]:
    """Operatori e apparati da seguire: "IU5HJU-9" segue solo quello, "IU5HJU" (elenco vuoto) tutti."""
    found, whole = {}, set()
    for word in re.split(r"[\s,;]+", text.strip().upper()):
        word = word.rstrip("-")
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

    @classmethod
    def create(cls, name: str, calls: str) -> "Event":
        name = " ".join(name.split())
        if not 1 <= len(name) <= 60:
            raise ValueError("scrivi il nome dell'evento (massimo 60 caratteri)")
        event = cls(name, time.time())
        event.change("add", calls)
        return event

    def change(self, action: str, text: str) -> None:
        """add = fa parte dell'evento, block = si nasconde, remove = né l'uno né l'altro, device = cambia solo l'apparato seguito."""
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
        self.devices = {c: d for c, d in {**self.devices, **calls}.items() if d and c in members}

    def follows(self, device: Optional[str]) -> bool:
        """Questo apparato è di un operatore ed è fra quelli da seguire?"""
        call = base(device)
        return call in self.members and (call not in self.devices or (device or "").strip().upper() in self.devices[call])

    def silent(self, contacts: dict, own: Iterable[str], now: float) -> List[str]:
        """Operatori che non si sentono da troppo tempo; chi non si è mai sentito conta dall'apertura."""
        own = {c.upper() for c in own if c}
        ours = {base(c) for c in own}  # la nostra stazione non va cercata, un nostro apparato scelto per il campo sì
        return [c for c in self.members if not (c in ours and set(self.devices.get(c, own)) <= own)
                and now - (contacts.get(c) or self.opened) > SILENT]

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
