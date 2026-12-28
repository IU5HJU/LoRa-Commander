"""Evento di protezione civile: un nome e i nominativi impegnati. È comune a tutte le postazioni collegate al programma."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple

from .filters import DIRECT

CALL = re.compile(r"(?=[A-Z0-9]*[0-9])(?=[A-Z0-9]*[A-Z])[A-Z0-9]{3,10}")
BEFORE = 86400  # spesso l'evento si apre a cose iniziate: si vedono anche i messaggi del giorno prima
MAX_CALLS = 200
SILENT = 1800  # un operatore che non si sente da più tempo va cercato
SENDER = "substr(upper(sender) || '-', 1, instr(upper(sender) || '-', '-') - 1)"
RECIPIENT = SENDER.replace("sender", "recipient")


def base(call: Optional[str]) -> str:
    """Il nominativo senza il numero dell'apparato: IZ5IOF-11 e IZ5IOF-7 sono lo stesso operatore."""
    return (call or "").strip().upper().split("-")[0]


def read_calls(text: str) -> List[str]:
    """Nominativi separati da virgole, spazi o righe; ValueError se uno non è credibile."""
    calls = []
    for word in re.split(r"[\s,;]+", text.strip()):
        call = base(word)
        if not word:
            continue
        if not CALL.fullmatch(call):
            raise ValueError(f"nominativo non valido: {word[:20]}")
        if call not in calls:
            calls.append(call)
    return calls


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

    @classmethod
    def create(cls, name: str, calls: str) -> "Event":
        name = " ".join(name.split())
        if not 1 <= len(name) <= 60:
            raise ValueError("scrivi il nome dell'evento (massimo 60 caratteri)")
        event = cls(name, time.time())
        event.change("add", calls)
        return event

    def change(self, action: str, text: str) -> None:
        """add = fa parte dell'evento, block = si nasconde, remove = né l'uno né l'altro."""
        calls = read_calls(text)
        if not calls:
            raise ValueError("scrivi almeno un nominativo")
        members = [c for c in self.members if c not in calls] + (calls if action == "add" else [])
        blocked = [c for c in self.blocked if c not in calls] + (calls if action == "block" else [])
        if len(members) + len(blocked) > MAX_CALLS:
            raise ValueError(f"troppi nominativi (massimo {MAX_CALLS})")
        self.members, self.blocked = members, blocked

    def silent(self, contacts: dict, own: Iterable[str], now: float) -> List[str]:
        """Operatori che non si sentono da troppo tempo; chi non si è mai sentito conta dall'apertura."""
        return [c for c in self.members if c not in own and now - (contacts.get(c) or self.opened) > SILENT]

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
