"""Avvio: python3 -m lora_commander --config config.json"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from pathlib import Path

from .archive import FOLDER
from .drivers.meshcom_bt import list_nodes
from .hub import Hub
from .internet import Probe
from .maps import open_map
from .server import DEFAULT_LOGIN, Server
from .storage import Store

DEMO = [
    {"id": "a", "name": "Scheda A", "driver": "simulator", "options": {"imitates": "MeshCom"}},
    {"id": "b", "name": "Scheda B", "driver": "simulator", "options": {"imitates": "Meshtastic"}},
    {"id": "c", "name": "Scheda C", "driver": "simulator", "options": {"imitates": "LoRa APRS"}},
]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="lora-commander")
    parser.add_argument("--config", help="file JSON delle schede (senza: tre schede simulate)")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 per aprire la pagina dal telefono")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--db", default="lora-commander.db", help="storico dei messaggi")
    parser.add_argument("--map", help="mappa di zona .pmtiles o .mbtiles (di base mappa.pmtiles o mappa.mbtiles, se c'è)")
    parser.add_argument("--scan-bt", action="store_true", help="elenca i nodi MeshCom vicini via Bluetooth ed esce")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    if args.scan_bt:
        try:
            asyncio.run(list_nodes())
        except Exception as exc:  # libreria assente, Bluetooth spento...
            print(f"lora-commander: ricerca non riuscita: {exc}", file=sys.stderr)
            return 1
        return 0

    try:
        boards, web, positions, zone = DEMO, {}, {}, "Europe/Rome"
        if args.config:
            with open(args.config, encoding="utf-8") as f:
                config = json.load(f)
            boards, web = config["boards"], config.get("web", {})
            positions, zone = config.get("positions", {}), config.get("timezone", zone)
        login = (web.get("user", DEFAULT_LOGIN[0]), web.get("password", DEFAULT_LOGIN[1]))
        if web.get("login", True) is False:  # solo false esplicito: un valore sbagliato non apre la pagina
            login = None
        path = args.map or next(filter(os.path.exists, ("mappa.pmtiles", "mappa.mbtiles")), None)
        tiles = open_map(path) if path else None
        store = Store(args.db)
        hub = Hub(boards, store, positions=positions, zone=zone, radio_file=Path(args.config).with_name("radio.json") if args.config else None,
                  radioid_file=Path(args.config).with_name("radioid.db") if args.config else None, archive=Path(args.db).resolve().with_name(FOLDER), probe=Probe())
        server = Server((args.host, args.port), hub, tiles, login)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"lora-commander: avvio non riuscito: {exc!r}", file=sys.stderr)
        return 1

    def terminate(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    hub.start()
    logging.info("pagina su http://%s:%d (%d schede)", args.host, server.server_port, len(hub.boards))
    if login is None:
        logging.warning("login disattivato: chiunque raggiunga la pagina può leggere e inviare messaggi")
    elif args.host not in ("127.0.0.1", "localhost") and login == DEFAULT_LOGIN:
        logging.warning("la pagina usa la password di fabbrica, che è pubblica: cambiarla nel file di configurazione")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        hub.stop()
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
