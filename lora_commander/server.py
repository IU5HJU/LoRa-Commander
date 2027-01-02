"""Pagina web e piccola API JSON, solo libreria standard: funziona senza Internet."""
from __future__ import annotations

import base64
import hmac
import json
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import date
from pathlib import Path
from typing import Optional

from .airband import SHIPS
from .cat import SPEEDS
from .drivers import NotConnected
from .filters import Filter
from .hub import Hub
from .maps import TilePack
from .radar import LAYERS, LayerTimes

WEB = Path(__file__).with_name("web")
REPORT = re.compile(r"/api/event/(\d{1,9})(?:/(\d{4}-\d\d-\d\d))?\.xlsx")
TRACKS = re.compile(r"/api/tracks\?seconds=(\d{1,6})(&internet=1)?")
TILE = re.compile(r"/tiles/(\d{1,2})/(\d{1,7})/(\d{1,7})")
MAX_BODY = 4096
DEFAULT_LOGIN = ("lora", "commander")  # si cambia con "web" nel file di configurazione


class Handler(BaseHTTPRequestHandler):
    server: "Server"
    timeout = 30

    def _authorized(self) -> bool:
        """Accesso HTTP Basic, richiesto per la pagina, i suoi file e l'API (se non è disattivato)."""
        if self.server.authorization is None:
            return True
        given = self.headers.get("Authorization", "")
        if hmac.compare_digest(given.encode("utf-8", "replace"), self.server.authorization):
            return True
        if given:
            time.sleep(1)  # rallenta chi prova password a caso
        body = b"Accesso riservato"
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="LoRa-Commander", charset="UTF-8"')
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return False

    def do_GET(self):
        if not self._authorized():
            return
        tile = TILE.fullmatch(self.path)
        if self.path == "/":
            self._reply(200, "text/html; charset=utf-8", (WEB / "index.html").read_bytes())
        elif self.path == "/motore":
            self._reply(200, "text/html; charset=utf-8", (WEB / "motore.html").read_bytes())
        elif self.path == "/style.css":
            self._reply(200, "text/css; charset=utf-8", (WEB / "style.css").read_bytes())
        elif self.path in ("/bar.js", "/texts.js", "/motore.js", "/map.js", "/weathermap.js", "/tracks.js", "/vector.js", "/alarm.js", "/filters.js", "/events.js", "/settings.js", "/points.js", "/rivers.js", "/multisend.js", "/radio.js", "/beacon.js", "/dmr.js", "/metar.js", "/ships.js", "/bulletins.js", "/sources.js"):
            self._reply(200, "text/javascript; charset=utf-8", (WEB / self.path[1:]).read_bytes())
        elif self.path == "/api/radio":
            self._json(200, self.server.hub.radio_state())
        elif self.path == "/api/bulletins/content":
            self._json(200, self.server.hub.bulletin_content())
        elif self.path == "/api/bulletins":
            self._json(200, self.server.hub.bulletin_state())
        elif self.path == "/api/radio/models":
            self._json(200, {"models": self.server.hub.cat.models(), "speeds": SPEEDS})
        elif TRACKS.fullmatch(self.path):
            seconds, internet = TRACKS.fullmatch(self.path).groups()
            self._json(200, self.server.hub.track_state(int(seconds), bool(internet)))
        elif self.path == "/api/map":
            self._json(200, {"pack": self.server.tiles.info if self.server.tiles else None})
        elif tile and self.server.tiles:
            data = self.server.tiles.tile(*map(int, tile.groups()))
            if data is None:
                self._json(404, {"error": "tessera assente"})
            else:
                self._reply(200, self.server.tiles.mime, data, self.server.tiles.encoding)
        elif self.path.startswith("/api/layer/") and self.path[11:] in LAYERS:
            self._json(200, {"time": self.server.layer_times.get(self.path[11:])})
        elif REPORT.fullmatch(self.path):
            number, day = REPORT.fullmatch(self.path).groups()
            try:
                report = self.server.hub.report(int(number), date.fromisoformat(day) if day else None)
            except ValueError:  # 2027-02-30
                report = None
            if report is None:
                self._json(404, {"error": "evento o giornata sconosciuti"})
            else:
                self._reply(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", report[1], filename=report[0])
        elif self.path in ("/api/weathermap", "/api/weathermap?internet=1"):
            self._json(200, self.server.hub.weather_map(self.path.endswith("=1")))
        elif self.path.partition("?")[0] == "/api/state":
            query = self.path.partition("?")[2]
            self._json(200, self.server.hub.snapshot(Filter.from_query(query), internet="internet=1" in query.split("&"),
                                                          watch_rivers="rivers=1" in query.split("&")))
        else:
            self._json(404, {"error": "non trovato"})

    def do_POST(self):
        if not self._authorized():
            return
        if self.path not in ("/api/send", "/api/sending", "/api/point", "/api/rivers", "/api/event", "/api/settings", "/api/radio", "/api/dmr", "/api/bulletins", "/api/sources", "/api/metar", "/api/ships"):
            return self._json(404, {"error": "non trovato"})
        # Solo JSON: un modulo di un altro sito non può far trasmettere la scheda.
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "serve application/json"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 <= length <= MAX_BODY:
                return self._json(413, {"error": "richiesta troppo grande"})
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/event":
                action, event_id = data["action"], data.get("id")
                name, calls = data.get("name", ""), data.get("calls", "")
                if not all(isinstance(v, str) for v in (action, name, calls)) or not isinstance(event_id, (int, type(None))):
                    raise TypeError
                self.server.hub.change_event(action, event_id, name, calls)
                return self._json(200, {"ok": True})
            if self.path == "/api/settings":
                self.server.hub.change_settings(data)
                return self._json(200, {"ok": True})
            if self.path in ("/api/metar", "/api/ships"):
                if data["action"] == "start":
                    self.server.hub.airband.start(list(SHIPS["ais"][1]) if self.path == "/api/ships" else data["channels"], data["minutes"])
                elif data["action"] == "stop":
                    self.server.hub.airband.stop()
                else:
                    raise ValueError("azione sconosciuta")
                return self._json(200, {"ok": True})
            if self.path == "/api/sources":
                self.server.hub.change_sources(data["off"])
                return self._json(200, {"ok": True})
            if self.path == "/api/bulletins":
                hub, action = self.server.hub, data.get("action", "live")
                if action == "live":
                    hub.change_bulletins(data)
                elif action == "content":
                    hub.change_bulletin_content(data["off"])
                elif action == "follow":
                    hub.follow_bridge()
                elif action in ("drop", "keep"):
                    hub.settle_bridge(action)
                elif action == "radio":
                    hub.change_bulletin_radio(data["radio"])
                elif action == "volume":
                    hub.change_bulletin_volume(data["percent"])
                elif action == "ptt_test":
                    hub.test_bulletin_ptt()
                else:
                    raise ValueError("azione sconosciuta")
                return self._json(200, {"ok": True})
            if self.path == "/api/dmr":
                hub, action, count = self.server.hub, data["action"], None
                if action == "receive":
                    hub.change_dmr(data)
                elif action == "name":
                    hub.change_dmr_name(data["network"], data["radio"], data["name"])
                elif action == "event":
                    hub.dmr_in_event(data["network"], data["radio"], data["inside"])
                elif action == "priority":
                    hub.dmr_priority(data["network"])
                elif action == "all":
                    count = hub.dmr_all_in_event()
                else:
                    raise ValueError("azione sconosciuta")
                return self._json(200, {"ok": True, "count": count})
            if self.path == "/api/radio":
                cat, action, found = self.server.hub.cat, data["action"], None
                if action == "save":
                    cat.configure({k: data[k] for k in ("model", "port", "speed")})
                elif action == "off":
                    cat.configure(None)
                elif action == "radio":
                    self.server.hub.change_radio(data)
                elif action == "volume":
                    self.server.hub.change_volume(data["percent"])
                elif action == "beacon":
                    self.server.hub.change_beacon(data)
                elif action == "beacon_now":
                    self.server.hub.beacon_now()
                elif action == "packet_test":
                    found = self.server.hub.test_packet()
                elif action == "ptt_test":
                    self.server.hub.test_ptt()
                elif action == "search":
                    self.server.hub._not_of_bulletins(None, data["port"])
                    found = cat.search(data["port"])
                else:
                    raise ValueError("azione sconosciuta")
                return self._json(200, {"ok": True, "found": found})
            if self.path == "/api/point":
                number = data.get("id")
                if type(data["event"]) is not int or type(number) not in (int, type(None)):
                    raise TypeError
                self.server.hub.change_point(data["action"], data["event"], number, data)
                return self._json(200, {"ok": True})
            if self.path == "/api/rivers":
                codes = data["codes"]
                if type(data["event"]) is not int or not isinstance(codes, list) or not all(isinstance(c, str) for c in codes):
                    raise TypeError
                self.server.hub.change_rivers(data["action"], data["event"], codes)
                return self._json(200, {"ok": True})
            if self.path == "/api/sending":
                self._sending(data)
                return self._json(200, {"ok": True})
            board, text, to = data["board"], data["text"], data.get("to") or None
            if not isinstance(board, str) or not isinstance(text, str) or not isinstance(to, (str, type(None))):
                raise TypeError
            self.server.hub.send(board, text, to)
        except (KeyError, TypeError, AttributeError, json.JSONDecodeError, UnicodeDecodeError):
            return self._json(400, {"error": "richiesta non valida"})
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        except NotConnected as exc:
            return self._json(409, {"error": str(exc)})
        self._json(200, {"ok": True})

    def _sending(self, data: dict):
        """Invio agli operatori dell'evento: start, stop, retry."""
        action, number, multi = data["action"], data["id"], self.server.hub.multi  # id: dell'evento per start, dell'invio per gli altri
        if type(number) is not int:
            raise TypeError
        if action in ("start", "retry"):  # targets: a chi e con quale scheda; per retry solo chi cambia strada
            targets = data["targets"] if action == "start" else data.get("targets", [])
            if not (isinstance(targets, list) and all(isinstance(t, dict) and isinstance(t["to"], str) and isinstance(t["board"], str) for t in targets)):
                raise TypeError
            routes = {t["to"].strip().upper(): t["board"] for t in targets}
            if action == "retry":
                multi.retry(number, routes)
            elif isinstance(data["text"], str):
                multi.start(number, data["text"], routes)
            else:
                raise TypeError
        elif action == "stop":
            multi.stop(number)
        else:
            raise ValueError("azione sconosciuta")

    def _json(self, code: int, data: dict):
        self._reply(code, "application/json", json.dumps(data).encode("utf-8"))

    def _reply(self, code: int, content_type: str, body: bytes, encoding: Optional[str] = None,
               filename: Optional[str] = None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if encoding:
            self.send_header("Content-Encoding", encoding)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline';"
                         " img-src 'self' https://tile.openstreetmap.org https://radar-geowebcache.protezionecivile.it")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")  # richiesto dalle tessere OSM
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # la pagina interroga ogni 2 s: niente registro per richiesta
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, hub: Hub, tiles: Optional[TilePack] = None, login=DEFAULT_LOGIN):
        authorization = None  # login=None: pagina aperta a tutti
        if login is not None:
            user, password = login
            if not (isinstance(user, str) and isinstance(password, str) and user and password and ":" not in user):
                raise ValueError("utente e password della pagina non validi")
            authorization = b"Basic " + base64.b64encode(f"{user}:{password}".encode("utf-8"))
        super().__init__(address, Handler)
        self.hub, self.tiles, self.layer_times = hub, tiles, LayerTimes()
        self.authorization = authorization
