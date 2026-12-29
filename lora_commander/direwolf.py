"""Avvia Dire Wolf con la configurazione ricavata da config.json: `python3 -m lora_commander.direwolf config.json`.

Basta il nominativo nella scheda "aprs" con "source": "internet": la password di APRS-IS si calcola da lì. Il file per Dire Wolf
(che la contiene) si crea ogni volta in una cartella temporanea leggibile solo da chi avvia il programma.
Con "bulletins" in fondo al comando avvia quello della radio dei bollettini, scelta nella pagina Motore (bulletin_radio.py). Con "radio" in fondo al comando avvia invece quello che ascolta una radio: è un altro processo, senza APRS-IS nella configurazione, così
ciò che si sente via radio non può finire in Internet e un guasto della scheda audio non ferma la ricezione da Internet.
Non si trasmette nulla: niente beacon, e i pacchetti da Internet non vanno in radio (manca IGTXVIA apposta).
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable, Optional

from . import bulletin_radio, radio
from .aprs import INTERNET_CHANNEL, passcode

SERVER = "euro.aprs2.net"
# Tutto entro 150 km dal centro della Toscana, più il traffico (messaggi compresi) dei nominativi toscani, ovunque siano.
FILTER = "r/43.5/11.1/150 p/I5/IA5/IK5/IQ5/IR5/IU5/IW5/IZ5"
CALL = re.compile(r"(?=[A-Z0-9]*\d)[A-Z0-9]{3,6}(-(?:[1-9]|1[0-5]))?")
# Dopo l'avvio si registrano solo i collegamenti ad APRS-IS: una riga per pacchetto consumerebbe la SD.
READY = "Ready to accept KISS"
KEEP = re.compile(r"IGate server|# logresp|closing connection|closed connection|^Error reading|^End of file|exiting|audio (?:input|out) device|Could not open", re.I)
# Livelli audio della radio, per la pagina Motore: in /run, cioè in memoria, per non consumare la SD.
LEVELS = Path("/run/lora-commander-radio/livelli.json")
MODEM_LEVELS = Path("/run/lora-commander-modem/livelli.json")  # radio dei bollettini
LIVE = re.compile(r"ADEVICE\d+: Sample rate approx\. ([\d.]+) k, (\d+) errors, receive audio level CH0 (-?\d+)")
PACKET = re.compile(r"(?:Digipeater )?(\S+)(?: \(probably (\S+)\))? audio level = (\d+)\(")
SECRET = re.compile(r"\bpass\s+-?\d+", re.I)


def board(config: dict) -> dict:
    found = [b for b in config["boards"] if b.get("driver") == "aprs" and b.get("options", {}).get("source") == "internet"]
    if len(found) != 1:
        raise ValueError('in config.json serve una scheda "aprs" con "source": "internet"')
    return found[0]["options"]


def configuration(options: dict) -> str:
    call = str(options.get("callsign", "")).upper()
    if not CALL.fullmatch(call) or call.startswith("N0CALL"):
        raise ValueError("nominativo APRS mancante o non valido")
    server, chosen = str(options.get("server", SERVER)), str(options.get("filter", FILTER))
    if not re.fullmatch(r"[A-Za-z0-9.-]+", server) or not re.fullmatch(r"[A-Za-z0-9 ./*-]+", chosen):
        raise ValueError("server o filtro APRS-IS non valido")
    return "\n".join((
        "ADEVICE stdin null",  # senza radio: Dire Wolf vuole comunque un ingresso audio, qui sempre muto
        "ACHANNELS 1", "CHANNEL 0", f"MYCALL {call}", "MODEM 1200",
        f"KISSPORT {int(options.get('port', 8001))}", "AGWPORT 0", "DNSSD 0",
        f"ICHANNEL {INTERNET_CHANNEL}", f"IGSERVER {server}", f"IGLOGIN {call} {passcode(call)}", f"IGFILTER {chosen}", ""))


def radio_board(config: dict) -> dict:
    found = [b["options"] for b in config["boards"] if b.get("driver") == "aprs" and b.get("options", {}).get("audio") and b.get("enabled", True)]
    if len(found) != 1:
        raise ValueError('in config.json serve una scheda "aprs" con "audio": "nome della scheda audio"')
    return found[0]


def radio_configuration(options: dict, chosen: dict = radio.DEFAULT) -> str:
    """chosen: la radio scelta nella pagina Motore (radio.json)."""
    call, card, tx = str(options.get("callsign", "")).upper(), str(chosen.get("audio") or options["audio"]), chosen.get("tx") is True
    if not CALL.fullmatch(call) or call.startswith("N0CALL"):
        raise ValueError("nominativo APRS mancante o non valido")
    if not re.fullmatch(r"[A-Za-z0-9_]+", card):
        raise ValueError("nome della scheda audio non valido: è la parola dopo «card N:» in arecord -l")
    if options.get("tx"):
        raise ValueError('con "audio" la trasmissione si accende dalla pagina Motore, non con "tx"')
    return "\n".join((
        # solo ricezione: l'uscita è muta e il PTT non c'è, la radio non può trasmettere
        f"ADEVICE plughw:CARD={card},DEV=0 " + (f"plughw:CARD={card},DEV=0" if tx else "null"),
        "ARATE 44100", "ACHANNELS 1", "CHANNEL 0", f"MYCALL {call}", "MODEM 1200", *(radio.ptt_line(chosen) if tx else ()),
        "KISSPORT 0",  # toglie la 8001 di base, che è di quello di Internet: le porte altrimenti si sommano
        f"KISSPORT {int(options.get('port', 8011))}", "AGWPORT 0", "DNSSD 0", ""))


class Monitor:
    """Ricava dalle righe di Dire Wolf il livello di adesso, quello degli ultimi pacchetti e le ultime righe."""

    def __init__(self, path: Path):
        self.path, self.packets, self.log = path, deque(maxlen=12), deque(maxlen=40)

    def line(self, line: str, now: float) -> None:
        line = line.strip()
        live = LIVE.match(line)
        if live:
            self._write({"ts": now, "live": int(live[3]), "rate": float(live[1]), "errors": int(live[2]),
                         "packets": list(self.packets), "log": list(self.log)})
            return
        packet = PACKET.match(line)
        if packet:
            self.packets.append({"ts": now, "call": packet[2] or packet[1], "level": int(packet[3])})
        if line:
            self.log.append(line[:300])

    def _write(self, data: dict) -> None:
        try:
            new = self.path.with_suffix(".new")
            new.write_text(json.dumps(data), encoding="utf-8")
            new.replace(self.path)  # chi legge non trova mai un file a metà
        except OSError:
            pass  # senza la cartella in /run la ricezione continua: mancano solo i livelli nella pagina


def levels(path: Path = LEVELS) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def same_radio(a: str, b: str) -> bool:
    """Il volume si cambia mentre si ascolta: non serve riavviare."""
    def clean(text):
        try:
            return {**json.loads(text or "{}"), "volume": None}
        except (ValueError, TypeError):
            return text
    return clean(a) == clean(b)


def modem(file: Path, program: str) -> int:
    """La radio dei bollettini. Il servizio resta sempre acceso: se non c'è niente da ascoltare aspetta, senza aprire niente."""
    current: dict = {"child": None, "stop": False}
    stop = threading.Event()

    def terminate(*_):
        current["stop"] = True
        stop.set()
        if current["child"]:
            current["child"].terminate()
    signal.signal(signal.SIGTERM, terminate)

    def chosen() -> str:
        try:
            return file.read_text(encoding="utf-8")
        except OSError:
            return ""
    said = None
    while not current["stop"]:
        now, text, note = chosen(), None, "in attesa: nella pagina Motore non è scelta una radio per i bollettini"
        try:
            saved = {**bulletin_radio.DEFAULT, **json.loads(now or "{}")}
            text = bulletin_radio.configuration(saved)
            if text and saved["volume"] is not None:
                radio.set_volume(saved["audio"], saved["volume"])
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            text, note = None, str(error)
        if text:
            said = None
            _run(text, program, "bulletins", current, lambda: not same_radio(chosen(), now))
            if same_radio(chosen(), now):
                stop.wait(10)  # Dire Wolf si è chiuso da solo, per esempio perché si è staccata la scheda audio
            continue
        if note != said:
            said = note
            print(note, flush=True)
        MODEM_LEVELS.unlink(missing_ok=True)
        for _ in range(10):  # si riprova comunque: la scheda può tornare
            if stop.wait(1) or chosen() != now:
                break
    return 0


def main(path: str, program: str = "direwolf", kind: str = "internet") -> int:
    if kind == "bulletins":
        return modem(Path(path).with_name(bulletin_radio.FILE), program)
    chosen_file = Path(path).with_name("radio.json")  # la scrive il programma quando si cambia radio nella pagina Motore

    def chosen() -> str:
        try:
            return chosen_file.read_text(encoding="utf-8") if kind == "radio" else ""
        except OSError:
            return ""
    current: dict = {"child": None, "stop": False}

    def terminate(*_):
        current["stop"] = True
        if current["child"]:
            current["child"].terminate()
    signal.signal(signal.SIGTERM, terminate)
    while True:
        now = chosen()
        try:
            config = json.loads(Path(path).read_text(encoding="utf-8"))
            text = radio_configuration(radio_board(config), {**radio.DEFAULT, **json.loads(now or "{}")}) if kind == "radio" else configuration(board(config))
        except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
            print(f"Dire Wolf non avviato: {error}", file=sys.stderr)
            return 2
        if kind == "radio" and json.loads(now or "{}").get("volume") is not None:  # dopo un'accensione la scheda può averlo dimenticato
            try:
                radio.set_volume(json.loads(now).get("audio") or radio_board(config)["audio"], json.loads(now)["volume"])
            except ValueError as error:
                print(f"volume verso la radio non impostato: {error}", file=sys.stderr)
        code = _run(text, program, kind, current, lambda: not same_radio(chosen(), now))
        if current["stop"] or same_radio(chosen(), now):
            return 0 if code in (0, -signal.SIGTERM) else 1
        print("radio cambiata nella pagina Motore: riavvio", flush=True)


def _run(text: str, program: str, kind: str, current: dict, changed: Callable[[], bool]) -> int:
    with tempfile.TemporaryDirectory(prefix="direwolf-") as folder:  # nasce già con permessi 700
        file = Path(folder) / "direwolf.conf"
        file.write_text(text, encoding="utf-8")
        silence, keep_open = os.pipe()  # nessuno ci scrive: è l'audio muto
        command, monitor = [program, "-c", str(file), "-t", "0"], None
        if kind != "internet":  # -a 1: livello audio ogni secondo; stdbuf: ogni riga arriva subito, non a blocchi
            command, monitor = ["stdbuf", "-oL", *command, "-a", "1"], Monitor(LEVELS if kind == "radio" else MODEM_LEVELS)
        child = current["child"] = subprocess.Popen(command, stdin=silence, stdout=subprocess.PIPE,
                                                    stderr=subprocess.STDOUT, text=True, errors="replace", cwd=folder)
        os.close(silence)
        if current["stop"]:  # fermato proprio mentre partiva
            child.terminate()
        done = threading.Event()

        def watch():
            while not done.wait(1):
                if changed():
                    child.terminate()
                    return
        if kind != "internet":
            threading.Thread(target=watch, daemon=True).start()
        try:
            started = False
            for line in child.stdout:
                if monitor:
                    monitor.line(line, time.time())
                if line.strip() and (not started or (KEEP.search(line) and not line.startswith("[ig>tx]"))):
                    print(SECRET.sub("pass ***", line.rstrip()), flush=True)
                started = started or line.startswith(READY)
        except KeyboardInterrupt:
            current["stop"] = True
            child.terminate()
        code = child.wait()
        done.set()
        os.close(keep_open)
    return code


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
