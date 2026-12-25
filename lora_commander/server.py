"""Pagina web e piccola API JSON, solo libreria standard: funziona senza Internet."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .drivers import NotConnected
from .hub import Hub

PAGE = Path(__file__).with_name("web") / "index.html"
MAX_BODY = 4096


class Handler(BaseHTTPRequestHandler):
    server: "Server"
    timeout = 30

    def do_GET(self):
        if self.path == "/":
            self._reply(200, "text/html; charset=utf-8", PAGE.read_bytes())
        elif self.path == "/api/state":
            self._json(200, self.server.hub.snapshot())
        else:
            self._json(404, {"error": "non trovato"})

    def do_POST(self):
        if self.path != "/api/send":
            return self._json(404, {"error": "non trovato"})
        # Solo JSON: un modulo di un altro sito non può far trasmettere la scheda.
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "serve application/json"})
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 <= length <= MAX_BODY:
                return self._json(413, {"error": "richiesta troppo grande"})
            data = json.loads(self.rfile.read(length))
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

    def _json(self, code: int, data: dict):
        self._reply(code, "application/json", json.dumps(data).encode("utf-8"))

    def _reply(self, code: int, content_type: str, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # la pagina interroga ogni 2 s: niente registro per richiesta
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, hub: Hub):
        super().__init__(address, Handler)
        self.hub = hub
