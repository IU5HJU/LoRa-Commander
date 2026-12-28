"""Avvia Dire Wolf con la configurazione ricavata da config.json: `python3 -m lora_commander.direwolf config.json`.

Basta il nominativo nella scheda "aprs" con "source": "internet": la password di APRS-IS si calcola da lì. Il file per Dire Wolf
(che la contiene) si crea ogni volta in una cartella temporanea leggibile solo da chi avvia il programma.
Con "radio" in fondo al comando avvia invece quello che ascolta una radio: è un altro processo, senza APRS-IS nella configurazione, così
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
from pathlib import Path

from .aprs import INTERNET_CHANNEL, passcode

SERVER = "euro.aprs2.net"
# Tutto entro 150 km dal centro della Toscana, più il traffico (messaggi compresi) dei nominativi toscani, ovunque siano.
FILTER = "r/43.5/11.1/150 p/I5/IA5/IK5/IQ5/IR5/IU5/IW5/IZ5"
CALL = re.compile(r"(?=[A-Z0-9]*\d)[A-Z0-9]{3,6}(-(?:[1-9]|1[0-5]))?")
# Dopo l'avvio si registrano solo i collegamenti ad APRS-IS: una riga per pacchetto consumerebbe la SD.
READY = "Ready to accept KISS"
KEEP = re.compile(r"IGate server|# logresp|closing connection|closed connection|^Error reading|^End of file|exiting|audio (?:input|device)|Could not open", re.I)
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


def radio_configuration(options: dict) -> str:
    call, card = str(options.get("callsign", "")).upper(), str(options["audio"])
    if not CALL.fullmatch(call) or call.startswith("N0CALL"):
        raise ValueError("nominativo APRS mancante o non valido")
    if not re.fullmatch(r"[A-Za-z0-9_]+", card):
        raise ValueError("nome della scheda audio non valido: è la parola dopo «card N:» in arecord -l")
    if options.get("tx"):
        raise ValueError('questo avvio serve solo per ricevere: per trasmettere vedi docs/aprs.md')
    return "\n".join((
        f"ADEVICE plughw:CARD={card},DEV=0 null",  # l'uscita è muta e il PTT non c'è: la radio non può trasmettere
        "ARATE 44100", "ACHANNELS 1", "CHANNEL 0", f"MYCALL {call}", "MODEM 1200",
        "KISSPORT 0",  # toglie la 8001 di base, che è di quello di Internet: le porte altrimenti si sommano
        f"KISSPORT {int(options.get('port', 8011))}", "AGWPORT 0", "DNSSD 0", ""))


def main(path: str, program: str = "direwolf", kind: str = "internet") -> int:
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
        text = radio_configuration(radio_board(config)) if kind == "radio" else configuration(board(config))
    except (OSError, ValueError, KeyError, AttributeError) as error:
        print(f"Dire Wolf non avviato: {error}", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="direwolf-") as folder:  # nasce già con permessi 700
        file = Path(folder) / "direwolf.conf"
        file.write_text(text, encoding="utf-8")
        silence, keep_open = os.pipe()  # nessuno ci scrive: è l'audio muto
        child = subprocess.Popen([program, "-c", str(file), "-t", "0"], stdin=silence, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors="replace", cwd=folder)
        os.close(silence)
        signal.signal(signal.SIGTERM, lambda *_: child.terminate())
        try:
            started = False
            for line in child.stdout:
                if line.strip() and (not started or (KEEP.search(line) and not line.startswith("[ig>tx]"))):
                    print(SECRET.sub("pass ***", line.rstrip()), flush=True)
                started = started or line.startswith(READY)
        except KeyboardInterrupt:
            child.terminate()
        code = child.wait()
        os.close(keep_open)
    return 0 if code in (0, -signal.SIGTERM) else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
