"""La radio dei bollettini, scelta dalla pagina Motore: ruolo, nominativo, chiave, modem. Sta in bollettini.json, leggibile solo dal proprio utente
perché contiene la chiave: di lì la legge anche Dire Wolf (direwolf.py). Finché dalla pagina non si salva nulla vale la scheda del config.json."""
from __future__ import annotations

import json
import os
import re
import socket
from pathlib import Path
from typing import Dict, List, Optional

from . import aprs, radio
from .bulletin import check_key

FILE = "bollettini.json"
PORT = 8021  # del nostro Dire Wolf: il servizio la chiude verso la rete
SPEEDS = (300, 1200, 9600)
METHODS = ("none", *radio.SERIAL, "CM108", "VOX")
DEFAULT = {"role": "off", "callsign": "", "key": "", "modem": "local", "host": "", "port": PORT, "audio": None, "place": None, "ptt": "none", "serial": None,
           "speed": 9600, "burst": 30, "tx": False, "volume": None}
CALL = re.compile(r"(?=[A-Z0-9]*\d)[A-Z0-9]{3,6}(-(?:[1-9]|1[0-5]))?")


def place(card: str, sys: Path = Path("/sys/class/sound")) -> Optional[str]:
    """La presa USB della scheda audio. Con due interfacce uguali i nomi possono scambiarsi a un'accensione, le prese no."""
    for entry in sys.glob("card[0-9]*"):
        try:
            if (entry / "id").read_text().strip() == card:
                return os.path.basename(os.path.realpath(entry / "device"))
        except OSError:
            continue
    return None


def is_local(host: str) -> bool:
    """L'indirizzo è di questo computer?"""
    try:
        family, _, _, _, address = socket.getaddrinfo(host, 0, type=socket.SOCK_STREAM)[0]
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            probe.bind(address)
        return True
    except OSError:
        return False


def from_options(options: dict) -> dict:
    """Dalla scheda "bulletin" del config.json."""
    host, port = str(options.get("host", "127.0.0.1")), int(options.get("port", PORT))
    local = host == "127.0.0.1" and port == PORT
    return {**DEFAULT, **{k: options[k] for k in ("role", "callsign", "key", "burst") if k in options}, "speed": int(options.get("speed", 1200)),
            "tx": options.get("tx") is True, "modem": "local" if local else "network", "host": "" if local else host, "port": port}


def options(chosen: dict) -> dict:
    """Per BulletinDriver."""
    local = chosen["modem"] == "local"
    return {**{k: chosen[k] for k in ("role", "callsign", "key", "speed", "burst", "tx")}, "host": "127.0.0.1" if local else chosen["host"], "port": PORT if local else chosen["port"]}


def checked(old: dict, data: dict, cards: List[dict], ports: List[dict], calls: Dict[str, str], busy_card: Optional[str], busy_ports: Dict[str, str], modems: Dict[int, str]) -> dict:
    """calls, busy_ports: di chi sono i nominativi e le porte già in uso; modems: porte KISS delle altre radio su questo computer."""
    if not isinstance(data, dict) or not set(data) <= set(DEFAULT) - {"place", "volume"}:
        raise ValueError("impostazione sconosciuta")
    new = {**old, **data}
    if not all(isinstance(new[k], str) for k in ("role", "callsign", "key", "modem", "host", "ptt")) or not all(isinstance(new[k], (str, type(None))) for k in ("audio", "serial")) \
            or type(new["tx"]) is not bool or not all(type(new[k]) is int for k in ("speed", "burst", "port")):
        raise ValueError("impostazione non valida")
    new.update(callsign=new["callsign"].strip().upper(), key=new["key"].strip() or old["key"], host=new["host"].strip())
    if new["role"] == "off":
        return {**new, "tx": False}
    if new["role"] not in ("bridge", "central"):
        raise ValueError("scegli se questo computer è la centrale operativa o il comando avanzato")
    if not CALL.fullmatch(new["callsign"]) or new["callsign"].startswith("N0CALL"):
        raise ValueError("scrivi il tuo nominativo, con un SSID da 1 a 15")
    if new["callsign"] in calls:
        raise ValueError(f"{new['callsign']} è già usato da «{calls[new['callsign']]}»: scegli un altro SSID")
    if not new["key"]:
        raise ValueError("manca la chiave: generala, oppure scrivi quella dell'altro computer")
    check_key(new["key"])
    if not 2 <= new["burst"] <= 300:
        raise ValueError("una trasmissione in Tempo Reale va da 2 a 300 secondi")
    if new["modem"] == "network":
        if not re.fullmatch(r"[A-Za-z0-9.:-]{1,100}", new["host"]) or not 1 <= new["port"] <= 65535:
            raise ValueError("scrivi indirizzo e porta del modem")
        if new["port"] in modems and is_local(new["host"]):
            raise ValueError(f"quello è il modem di «{modems[new['port']]}»: i bollettini finirebbero sulla sua frequenza")
        if not 50 <= new["speed"] <= 1_000_000:
            raise ValueError("velocità non valida")
        return {**new, "audio": None, "place": None, "ptt": "none", "serial": None}
    if new["modem"] != "local" or new["speed"] not in SPEEDS or new["ptt"] not in METHODS:
        raise ValueError("modem, velocità o PTT non validi")
    new.update(host="", port=PORT)
    card = next((c for c in cards if c["id"] == new["audio"]), None)
    if new["audio"] is not None:
        if new["audio"] == busy_card:
            raise ValueError("questa scheda audio è della radio APRS: per i bollettini ne serve un'altra")
        if card is None:
            raise ValueError("questa scheda audio non è collegata")
        new["place"] = place(new["audio"])
    else:
        new["place"] = None
    if new["ptt"] in radio.SERIAL:
        if new["serial"] not in [p["path"] for p in ports] or not radio.DEVICE.fullmatch(new["serial"]):
            raise ValueError("scegli la porta seriale del PTT")
        if new["serial"] in busy_ports:
            raise ValueError(f"questa porta è già usata per {busy_ports[new['serial']]}: scegline un'altra")
    else:
        new["serial"] = None
    if new["tx"]:
        if card is None:
            raise ValueError("per trasmettere scegli la scheda audio")
        if new["ptt"] == "none":
            raise ValueError("per trasmettere scegli come si comanda il PTT")
        if not card["output"]:
            raise ValueError("questa scheda audio non ha un'uscita: può solo ricevere")
    return new


def load(file: Path) -> Optional[dict]:
    """None se dalla pagina non si è ancora salvato niente."""
    try:
        saved = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    return {**DEFAULT, **{k: v for k, v in saved.items() if k in DEFAULT}}


def save(file: Path, chosen: dict) -> None:
    new = file.with_suffix(".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump(chosen, f)
    new.replace(file)


def configuration(chosen: dict) -> Optional[str]:
    """Per Dire Wolf. None: non serve, o la scheda audio non è ancora scelta. Senza "tx" non ci sono né uscita audio né PTT: non può trasmettere."""
    if chosen["role"] == "off" or chosen["modem"] != "local" or not chosen["audio"]:
        return None
    card, tx = chosen["audio"], chosen["tx"] is True
    if not radio.CARD.fullmatch(card) or not CALL.fullmatch(chosen["callsign"]) or chosen["speed"] not in SPEEDS:
        raise ValueError("bollettini.json non è valido: salva di nuovo dalla pagina Motore")
    if chosen["place"] and place(card) != chosen["place"]:
        raise ValueError(f"la scheda audio {card} non è collegata o ha cambiato presa USB: per non usare la radio sbagliata, sceglila di nuovo nella pagina Motore")
    ptt = radio.ptt_line({"ptt": chosen["ptt"], "port": chosen["serial"]}) if tx else []
    return "\n".join((f"ADEVICE plughw:CARD={card},DEV=0 " + (f"plughw:CARD={card},DEV=0" if tx else "null"), "ARATE 48000", "ACHANNELS 1", "CHANNEL 0",
                      f"MYCALL {chosen['callsign']}", f"MODEM {chosen['speed']}", *ptt, "KISSPORT 0", f"KISSPORT {PORT}", "AGWPORT 0", "DNSSD 0", ""))
