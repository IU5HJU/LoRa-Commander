"""Un messaggio a tutti gli operatori dell'evento: tanti messaggi diretti, uno alla volta.

Le reti radio non hanno un invio "solo a questi nominativi": un gruppo lo legge chiunque e nessuno conferma. Il messaggio
diretto ha la conferma, ma costa un invio a testa. Per non intasare il canale il successivo parte quando il precedente è
confermato, o dopo WAIT secondi, e quelli senza ancora un esito non sono mai più di quanti ne regge la scheda (in_flight). Ogni operatore si raggiunge
sulla rete dove si sente: le schede lavorano insieme, ognuna con la sua fila.
Dopo un riavvio la fila non riprende da sola: chi non è stato raggiunto si ritenta a mano.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Dict, Iterable, List, Optional

from .drivers.base import Driver
from .events import CALL, DEVICE, DMR, Event, base

GAP = 5.0  # secondi: pausa minima, anche con la conferma già arrivata
WAIT = 20.0  # oltre non si aspetta la conferma: la scheda intanto ripete da sola
OPEN = ("accepted", "heard", "gateway")  # la scheda può ancora ripeterlo

log = logging.getLogger("lora_commander")


def recipients(event: Event, heard: Iterable[dict], own: Iterable[str], online: Iterable[str]) -> List[dict]:
    """Come raggiungere ogni operatore: gli apparati sentiti dalle schede che trasmettono, dal più adatto, e la strada proposta.
    Prima l'apparato scelto nell'evento, poi il più recente; via radio e su una scheda collegata.

    heard: {"id", "board", "ts", "internet"}, una voce per apparato e scheda. why: "other" se si propone un apparato diverso da quello
    scelto; oppure perché non si propone nulla: "own", "never", "internet" o "weather".
    Una stazione meteo ("weather" in heard) si propone solo se è stata scelta nell'evento.
    """
    own, online, heard, out = {c.upper() for c in own if c}, set(online), list(heard), []
    for call in event.members:
        if DMR.fullmatch(call):  # verso le radio DMR non si trasmette
            continue
        devices = sorted((d for d in heard if base(d["id"]) == call and d["id"] not in own),
                         key=lambda d: (not d["internet"], d["board"] in online, d["ts"]), reverse=True)
        chosen = event.devices.get(call, [])
        radio = [d for d in devices if not d["internet"] and (not d.get("weather") or d["id"] in chosen)]
        best = next((d for d in radio if event.follows(d["id"])), radio[0] if radio else None)
        if best:
            why = "" if event.follows(best["id"]) else "other"
        else:
            why = "weather" if any(not d["internet"] for d in devices) else "internet" if devices else "own" if call in {base(c) for c in own} else "never"
        out.append({"call": call, "devices": devices, "device": best["id"] if best else "", "board": best["board"] if best else "", "why": why})
    return out


class Job:
    """L'invio in corso: una fila per scheda, che avanzano insieme."""

    def __init__(self, sending: dict, routes: Dict[str, str]):
        self.id, self.event_id, self.text = (sending[k] for k in ("id", "event_id", "text"))
        self.queues: Dict[str, List[str]] = {}
        for to, board in routes.items():
            self.queues.setdefault(board, []).append(to)
        self.total = len(routes)
        self.sent: Dict[str, list] = {board: [] for board in self.queues}  # (id del messaggio, ora monotona dell'invio)
        self.notes: List[str] = []
        self.missed: List[str] = []  # non inviati perché la loro scheda si è guastata
        self.halt = threading.Event()

    def left(self) -> List[str]:
        return [to for queue in list(self.queues.values()) for to in list(queue)]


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

    def _checked(self, event: Event, text: str, routes: Dict[str, str]) -> Dict[str, str]:
        """Apparato -> scheda, o ValueError prima che parta qualcosa: il testo deve andare bene a tutte le schede."""
        routes = {to.strip().upper(): board for to, board in routes.items()}
        if not routes:
            raise ValueError("scegli almeno un operatore")
        for to in routes:
            if DMR.fullmatch(to):
                raise ValueError(f"{to} è una radio DMR: non riceve messaggi")
            if not (CALL.fullmatch(to) or DEVICE.fullmatch(to)):
                raise ValueError(f"nominativo non valido: {to[:20]}")
            if base(to) not in event.members:
                raise ValueError(f"{to} non è un operatore dell'evento")
        if len({base(to) for to in routes}) < len(routes):
            raise ValueError("un operatore è indicato due volte")
        if any(getattr(b.driver, "callsign", "").upper() in routes for b in self.hub.boards.values()):
            raise ValueError("fra i destinatari c'è questa stessa scheda")
        if not text:
            raise ValueError("testo vuoto")
        for key in set(routes.values()):
            board = self.hub.boards.get(key)
            if board is None:
                raise ValueError("scheda sconosciuta")
            limit = board.driver.max_text_bytes
            if not limit:
                raise ValueError(f"{board.name} non invia testo")
            if len(text.encode("utf-8")) > limit:
                raise ValueError(f"testo troppo lungo: con destinatari su {board.name} il massimo è {limit} byte")
            board.driver.check_text(text)
        return routes

    def start(self, event_id: int, text: str, routes: Dict[str, str]) -> None:
        """routes: a quale apparato scrivere e con quale scheda."""
        text = text.strip()
        routes = self._checked(self._event(event_id), text, routes)
        self._launch(lambda: self.hub.store.new_sending(event_id, text, routes), routes, "send")

    def retry(self, sending_id: int, changes: Optional[Dict[str, str]] = None) -> None:
        """changes: apparato e scheda per chi si vuole raggiungere per un'altra strada; gli altri per la stessa."""
        sending = self.hub.store.sendings([sending_id]).get(sending_id)
        if sending is None:
            raise ValueError("invio sconosciuto")
        event = self._event(sending["event_id"])
        routes = {t["call"]: (t["to"], t["board"]) for t in self.describe(sending)["targets"] if t["retry"] and t["call"] in event.members}
        for to, board in (changes or {}).items():
            if base(to) in routes:  # consegnato nel frattempo: non serve più
                routes[base(to)] = (to, board)
        if not routes:
            raise ValueError("non c'è nessuno a cui ritentare")
        self._launch(lambda: sending, self._checked(event, sending["text"], dict(routes.values())), "send_retry")

    def stop(self, sending_id: int) -> None:
        with self.lock:
            job = self.job
            if job is None or job.id != sending_id:
                raise ValueError("questo invio è già finito")
            job.halt.set()

    def _launch(self, create, routes: Dict[str, str], action: str) -> None:
        """Il primo messaggio di ogni scheda parte subito: se non ne parte nessuno, lo sa chi ha premuto Invia."""
        with self.lock:
            if self.job:
                raise ValueError("c'è già un invio agli operatori in corso: aspetta che finisca oppure fermalo")
            sending = create()
            job = self.job = Job(sending, routes)
        errors = [e for e in [self._try_next(job, board) for board in job.queues] if e]
        if len(errors) == len(job.queues):
            with self.lock:
                self.job = None
            if action == "send":
                self.hub.store.drop_sending(job.id)
            raise errors[0]
        self.hub.store.note_sending(job.id, "")
        self.hub.store.event_step(job.event_id, action, list(routes))
        self.thread = threading.Thread(target=self._run, args=(job,), name="multisend", daemon=True)
        self.thread.start()

    def _try_next(self, job: Job, board: str) -> Optional[Exception]:
        """Un guasto ferma solo la fila di quella scheda."""
        queue = job.queues[board]
        try:
            message = self.hub.send(board, job.text, queue[0], job.id)
        except Exception as exc:
            known = self.hub.boards.get(board)
            log.warning("invio agli operatori interrotto su %s: %s", board, exc)
            job.notes.append((f"{known.name if known else board} " if len(job.queues) > 1 else "") + f"interrotto: {exc}")
            job.missed += queue
            queue.clear()
            return exc
        job.sent[board].append((message.id, time.monotonic()))
        queue.pop(0)
        return None

    def _run(self, job: Job) -> None:
        try:
            while job.left():
                if self.hub._stop.is_set():
                    return
                event = self.hub.event
                if job.halt.is_set() or event is None or event.id != job.event_id:
                    job.notes.append("fermato" if job.halt.is_set() else "fermato: l'evento è stato chiuso")
                    job.missed += job.left()
                    break
                for board, queue in job.queues.items():
                    if queue and base(queue[0]) not in event.members:
                        queue.pop(0)  # tolto dall'evento nel frattempo
                    elif queue and self._ready(job, board):
                        self._try_next(job, board)
                if job.left():
                    job.halt.wait(self.poll)
        except Exception as exc:
            log.warning("invio agli operatori interrotto: %s", exc)
            job.notes.append(f"interrotto: {exc}")
            job.missed += job.left()
        finally:
            if job.notes:
                self.hub.store.note_sending(job.id, "; ".join(job.notes))
                self.hub.store.event_step(job.event_id, "send_stop", job.missed)
            with self.lock:
                self.job = None

    def _ready(self, job: Job, board: str) -> bool:
        """Può partire il prossimo su questa scheda?"""
        sent, now = job.sent[board], time.monotonic()
        if not sent:
            return True
        status = {m["id"]: m["status"] for m in self.hub.store.sent([job.id])}
        last, at = sent[-1]
        if now - at < self.gap or (status.get(last) not in ("delivered", "failed") and now - at < self.wait):
            return False
        driver = self.hub.boards[board].driver
        return sum(status.get(number) in OPEN and now - ts < driver.settled for number, ts in sent) < driver.in_flight

    def _settled(self, board: str) -> float:
        """Fino a quando la scheda può ancora ripetere un messaggio."""
        known = self.hub.boards.get(board)
        return known.driver.settled if known else Driver.settled

    def describe(self, sending: dict, messages: Optional[List[dict]] = None) -> dict:
        """Esito per ogni operatore: vale la consegna di uno qualunque dei tentativi, anche per strade diverse, altrimenti l'ultimo."""
        with self.lock:
            job = self.job if self.job and self.job.id == sending["id"] else None
        queue = {base(to) for to in job.left()} if job else set()
        if messages is None:
            messages = self.hub.store.sent([sending["id"]])
        targets, now = [], time.time()
        for to, board in sending["routes"].items():
            call = base(to)
            tries = [m for m in messages if m["sending"] == sending["id"] and base(m["recipient"]) == call]
            shown = next((m for m in tries if m["status"] == "delivered"), tries[-1] if tries else None)
            status = (shown["status"] or "sent") if shown else "unsent"
            if call in queue and status != "delivered":
                status = "queued"
            again = not job and (status in ("unsent", "failed") or status != "delivered" and abs(now - shown["ts"]) > self._settled(shown["board_id"]))
            targets.append({"call": call, "to": shown["recipient"] if shown else to, "board": shown["board_id"] if shown else board,
                            "status": status, "by": shown and shown["status_by"], "tries": len(tries), "times": shown and shown["times"], "retry": again})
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
            return {"id": job.id, "total": job.total, "left": len(job.left()), "stopping": job.halt.is_set()} if job else None
