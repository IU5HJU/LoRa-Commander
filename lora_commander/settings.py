"""Impostazioni che si cambiano dalla pagina (menu Impostazioni): stanno nell'archivio e valgono per tutte le postazioni."""
from __future__ import annotations

DEFAULTS = {"silence_warn": 45, "silence_alarm": 75}  # minuti senza notizie di un operatore. MeshCom manda la posizione ogni 30: ne mancano una, due
MAX_MINUTES = 1440


def checked(current: dict, changes: dict) -> dict:
    """Impostazioni nuove, o ValueError con una frase da mostrare."""
    if not isinstance(changes, dict) or not set(changes) <= set(DEFAULTS):
        raise ValueError("impostazione sconosciuta")
    new = {**current, **changes}
    for key in ("silence_warn", "silence_alarm"):
        if type(new[key]) is not int or not 1 <= new[key] <= MAX_MINUTES:
            raise ValueError(f"i minuti devono essere numeri interi da 1 a {MAX_MINUTES}")
    if new["silence_warn"] >= new["silence_alarm"]:
        raise ValueError("il preallarme deve essere più breve dell'allarme")
    return new
