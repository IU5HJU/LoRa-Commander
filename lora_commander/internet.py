"""C'è Internet? Va saputo per certo: senza, chi si sentiva solo da lì non tace, siamo noi a non sentirlo più."""
from __future__ import annotations

import socket
import time
from typing import Optional

# Gli stessi servizi che il programma usa già, uno per volta a turno: si apre il collegamento e si chiude, senza chiedere nulla.
HOSTS = (("euro.aprs2.net", 14580), ("www.cfr.toscana.it", 443), ("webservices.ingv.it", 443))
EVERY, AGAIN = 60.0, 15.0  # secondi fra un controllo e l'altro, e dopo uno andato male
FAILS = 2  # un controllo solo può andare male per caso
SAME = 3600  # se cade di nuovo entro un'ora è lo stesso guasto


class Probe:
    def __init__(self, hosts=HOSTS):
        self.hosts, self._turn = hosts, 0

    def __call__(self) -> bool:
        for i in range(len(self.hosts)):
            try:
                socket.create_connection(self.hosts[(self._turn + i) % len(self.hosts)], 5).close()
            except OSError:
                continue
            self._turn = (self._turn + i + 1) % len(self.hosts)
            return True
        return False


class Link:
    """Da quando manca (lost) e quando è tornata (back). kind: "internet", oppure "aprs" se manca solo APRS-IS."""

    def __init__(self, saved: Optional[dict] = None):
        saved = saved or {}
        self.seen, self.lost, self.back = (saved.get(k) for k in ("seen", "lost", "back"))
        self.kind = saved.get("kind", "")
        self.ok: Optional[bool] = False if self.lost and not self.back else None  # None = non si sa ancora
        self._fails = 0

    def update(self, kind: str, now: Optional[float] = None) -> bool:
        """kind = che cosa manca, "" se c'è tutto. Vero se la situazione è cambiata."""
        now = time.time() if now is None else now
        before = self.ok, self.kind
        if not kind:
            if self.ok is False:
                self.back = now
            self.ok, self.kind, self.seen, self._fails = True, "", now, 0
        elif self.ok is False:
            self.kind = kind
        else:
            self._fails += 1
            if self._fails >= FAILS:
                if not (self.lost and self.back and now - self.back < SAME):
                    self.lost = min(self.seen or now, now)
                self.ok, self.kind, self.back = False, kind, None
        return (self.ok, self.kind) != before

    def saved(self) -> dict:
        return {"seen": self.seen, "lost": self.lost, "back": self.back, "kind": self.kind}

    def state(self) -> dict:
        return {"ok": self.ok, "kind": self.kind, "lost": self.lost, "back": self.back}
