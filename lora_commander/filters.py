"""Filtri di ricezione dei messaggi, come nell'app MeshCom: a tutti, diretti, gruppi. Cambiano solo ciò che si vede."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Tuple
from urllib.parse import parse_qs

TO_ALL = "(coalesce(recipient, '') IN ('', '*'))"
TO_GROUP = "(coalesce(recipient, '') <> '' AND coalesce(recipient, '') NOT GLOB '*[^0-9]*')"
DIRECT = f"(NOT {TO_ALL} AND NOT {TO_GROUP})"
# Descrizione della telemetria APRS, che ripetitori e stazioni mandano di continuo: nell'elenco non serve. Una diretta a noi si vede lo stesso.
TECHNICAL = ("(direction = 'rx' AND coalesce(recipient, '') <> '' AND (text GLOB 'PARM.*' OR text GLOB 'UNIT.*' OR text GLOB 'EQNS.*' OR text GLOB 'BITS.[01]*'))")
MAX_GROUPS = 50


def is_group(text: str) -> bool:
    return text.isascii() and text.isdigit() and 1 <= len(text) <= 6


@dataclass(frozen=True)
class Filter:
    all: bool = True  # a tutti (*)
    direct: bool = True  # diretti al nostro nominativo
    others: bool = True  # diretti fra altre stazioni
    group: bool = True
    groups: Tuple[str, ...] = ()  # gruppi seguiti; nessuno = tutti, come nel nodo
    view: str = ""  # scheda scelta: "", "all", "direct", "event" o un gruppo

    @classmethod
    def from_query(cls, query: str) -> "Filter":
        values = {k: v[-1] for k, v in parse_qs(query).items()}
        view = values.get("view", "")
        return cls(**{k: values.get(k) != "0" for k in ("all", "direct", "others", "group")},
                   groups=tuple(g for g in values.get("groups", "").split(",") if is_group(g))[:MAX_GROUPS],
                   view=view if view in ("all", "direct", "event") or is_group(view) else "")

    def sql(self, calls: Iterable[str]) -> Tuple[str, list, str, list]:
        """Condizione dei filtri con i suoi valori, poi condizione della scheda scelta con i suoi."""
        bases = sorted({call.upper().split("-")[0] for call in calls if call})
        mine = " OR ".join(["direction = 'tx'"] + ["upper(recipient) = ? OR upper(recipient) LIKE ?"] * len(bases))
        own = [v for base in bases for v in (base, base + "-%")]
        direct = DIRECT
        parts, args = ["direction = 'tx'"], []  # i messaggi inviati da qui si vedono sempre
        if self.all:
            parts.append(TO_ALL)
        if self.direct:
            parts.append(f"({direct} AND ({mine}))")
            args += own
        if self.others:
            parts.append(f"({direct} AND NOT ({mine}))")
            args += own
        if self.group:
            parts.append(TO_GROUP + (f" AND recipient IN ({','.join('?' * len(self.groups))})" if self.groups else ""))
            args += self.groups
        view, chosen = {"": "1", "event": "1", "all": TO_ALL, "direct": direct}.get(self.view, "recipient = ?"), []
        if view == "recipient = ?":
            chosen.append(self.view)
        return "(" + " OR ".join(parts) + ")", args, view, chosen
