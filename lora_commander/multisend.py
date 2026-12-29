"""Un messaggio a tutti gli operatori dell'evento: tanti messaggi diretti, uno alla volta.

Le reti radio non hanno un invio "solo a questi nominativi": un gruppo lo legge chiunque e nessuno conferma. Il messaggio
diretto ha la conferma, ma costa un invio a testa. Per non intasare il canale il successivo parte quando il precedente è
confermato, o dopo WAIT secondi, e quelli senza ancora un esito non sono mai più di IN_FLIGHT.
Dopo un riavvio la fila non riprende da sola: chi non è stato raggiunto si ritenta a mano.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Dict, List, Optional

from .events import CALL, DEVICE, DMR, Event, base

GAP = 5.0  # secondi: pausa minima, anche con la conferma già arrivata
WAIT = 20.0  # oltre non si aspetta la conferma: la scheda intanto ripete da sola
IN_FLIGHT = 3  # la scheda chiede di rallentare con 5 messaggi in coda
SETTLED = 180.0  # la scheda ripete per circa 160 secondi, poi si arrende
OPEN = ("accepted", "heard", "gateway")  # la scheda può ancora ripeterlo

log = logging.getLogger("lora_commander")


def recipients(event: Event, heard: Dict[str, dict], own: str) -> List[dict]:
    """Per ogni operatore gli apparati sentiti da una scheda e quello proposto: il seguito, se c'è, o l'ultimo sentito.

    heard: apparato -> {"id", "ts", "internet"}. why dice perché non si propone nulla: "own", "never" o "internet".
    """
    out = []
    for call in event.members:
        if DMR.fullmatch(call):  # verso le radio DMR non si trasmette
            continue
        devices = sorted((d for d in heard.values() if base(d["id"]) == call and d["id"] != own.upper()), key=lambda d: -d["ts"])
        radio = [d for d in devices if not d["internet"]]
        best = next((d for d in radio if event.follows(d["id"])), radio[0] if radio else None)
        why = "" if best else "internet" if devices else "own" if call == base(own) else "never"
        out.append({"call": call, "devices": devices, "device": best["id"] if best else "", "why": why})
    return out


class Job:
    """La fila in corso."""

    def __init__(self, sending: dict, queue: List[str]):
        self.id, self.event_id, self.board_id, self.text = (sending[k] for k in ("id", "event_id", "board_id", "text"))
        self.queue, self.total = list(queue), len(queue)
        self.sent: list = []  # (id del messaggio, ora monotona dell'invio)
        self.halt = threading.Event()


class MultiSend:
    def __init__(self, hub):
        self.hub = hub
        self.lock = threading.Lock()
        self.job: Optional[Job] = None  # uno alla volta
        self.gap, self.wait, self.poll = GAP, WAIT, 0.5
        self.thread: Optional[threading.Thread] = None

    def _event(self, event_id) -> Event:
        event = self.hub.event
        if event is None or event.id != event_id:
            raise ValueError("questo evento non è più aperto")
        return event

    def start(self, board_id: str, event_id: int, text: str, targets: List[str]) -> None:
        event = self._event(event_id)
        targets = list(dict.fromkeys(t.strip().upper() for t in targets))
        if not targets:
            raise ValueError("scegli almeno un operatore")
        for to in targets:
            if DMR.fullmatch(to):
                raise ValueError(f"{to} è una radio DMR: non riceve messaggi")
            if not (CALL.fullmatch(to) or DEVICE.fullmatch(to)):
                raise ValueError(f"nominativo non valido: {to[:20]}")
            if base(to) not in event.members:
                raise ValueError(f"{to} non è un operatore dell'evento")
        board = self.hub.boards.get(board_id)
        if board and getattr(board.driver, "callsign", "").upper() in targets:
            raise ValueError("fra i destinatari c'è questa stessa scheda")
        self._launch(lambda: self.hub.store.new_sending(event_id, board_id, text.strip(), targets), targets, "send")

    def retry(self, sending_id: int) -> None:
        sending = self.hub.store.sendings([sending_id]).get(sending_id)
        if sending is None:
            raise ValueError("invio sconosciuto")
        event = self._event(sending["event_id"])
        targets = [t["to"] for t in self.describe(sending)["targets"] if t["retry"] and base(t["to"]) in event.members]
        if not targets:
            raise ValueError("non c'è nessuno a cui ritentare")
        self._launch(lambda: sending, targets, "send_retry")

    def stop(self, sending_id: int) -> None:
        with self.lock:
            job = self.job
            if job is None or job.id != sending_id:
                raise ValueError("questo invio è già finito")
            job.halt.set()

    def _launch(self, create, targets: List[str], action: str) -> None:
        """Il primo messaggio parte subito: se la scheda o il testo non vanno bene, lo sa chi ha premuto Invia."""
        with self.lock:
            if self.job:
                raise ValueError("c'è già un invio agli operatori in corso: aspetta che finisca oppure fermalo")
            sending = create()
            job = self.job = Job(sending, targets)
        try:
            self._send_next(job)
        except Exception:
            with self.lock:
                self.job = None
            if action == "send":
                self.hub.store.drop_sending(job.id)
            raise
        self.hub.store.note_sending(job.id, "")
        self.hub.store.event_step(job.event_id, action, targets)
        self.thread = threading.Thread(target=self._run, args=(job,), name="multisend", daemon=True)
        self.thread.start()

    def _send_next(self, job: Job) -> None:
        message = self.hub.send(job.board_id, job.text, job.queue[0], job.id)
        job.sent.append((message.id, time.monotonic()))
        job.queue.pop(0)

    def _run(self, job: Job) -> None:
        note = ""
        try:
            while job.queue and not note:
                while not self._ready(job) and not job.halt.is_set() and not self.hub._stop.is_set():
                    job.halt.wait(self.poll)
                if self.hub._stop.is_set():
                    return
                event = self.hub.event
                if job.halt.is_set():
                    note = "fermato"
                elif event is None or event.id != job.event_id:
                    note = "fermato: l'evento è stato chiuso"
                elif base(job.queue[0]) not in event.members:
                    job.queue.pop(0)  # tolto dall'evento nel frattempo
                else:
                    self._send_next(job)
        except Exception as exc:
            log.warning("invio agli operatori interrotto: %s", exc)
            note = f"interrotto: {exc}"
        finally:
            if note:
                self.hub.store.note_sending(job.id, note)
                self.hub.store.event_step(job.event_id, "send_stop", job.queue)
            with self.lock:
                self.job = None

    def _ready(self, job: Job) -> bool:
        """Può partire il prossimo?"""
        now, status = time.monotonic(), {m["id"]: m["status"] for m in self.hub.store.sent([job.id])}
        last, at = job.sent[-1]
        if now - at < self.gap or (status.get(last) not in ("delivered", "failed") and now - at < self.wait):
            return False
        return sum(status.get(number) in OPEN and now - ts < SETTLED for number, ts in job.sent) < IN_FLIGHT

    def describe(self, sending: dict, messages: Optional[List[dict]] = None) -> dict:
        """Esito per ogni destinatario: vale la consegna di uno qualunque dei tentativi, altrimenti l'ultimo."""
        with self.lock:
            job = self.job if self.job and self.job.id == sending["id"] else None
            queue = list(job.queue) if job else []
        if messages is None:
            messages = self.hub.store.sent([sending["id"]])
        targets, now = [], time.time()
        for to in sending["targets"]:
            tries = [m for m in messages if m["sending"] == sending["id"] and m["recipient"] == to]
            shown = next((m for m in tries if m["status"] == "delivered"), tries[-1] if tries else None)
            status = (shown["status"] or "sent") if shown else "unsent"
            if to in queue and status != "delivered":
                status = "queued"
            again = not job and (status in ("unsent", "failed") or status != "delivered" and abs(now - shown["ts"]) > SETTLED)
            targets.append({"to": to, "status": status, "by": shown and shown["status_by"], "tries": len(tries), "retry": again})
        return {"id": sending["id"], "event_id": sending["event_id"], "active": bool(job), "note": "" if job else sending["note"], "targets": targets}

    def attach(self, messages: List[dict]) -> None:
        """Il primo messaggio di ogni invio lo rappresenta tutto (gli altri l'archivio non li dà)."""
        ids = [m["sending"] for m in messages if m["sending"]]
        if not ids:
            return
        known, sent = self.hub.store.sendings(ids), self.hub.store.sent(ids)
        for m in messages:
            m["sending"] = self.describe(known[m["sending"]], sent) if m["sending"] in known else None

    def state(self) -> Optional[dict]:
        with self.lock:
            job = self.job
            return {"id": job.id, "total": job.total, "left": len(job.queue), "stopping": job.halt.is_set()} if job else None
