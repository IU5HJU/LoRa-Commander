"""Ore di scambio in pochi secondi: i programmi sono veri (drivers/bulletin.py), il tempo e il canale radio sono finti. Nessuna radio.

A mano, per una prova più lunga: python3 -m tests.test_bulletin_faults VELOCITÀ PERDITE ORE [SEME], per esempio 1200 0.4 4 7"""
import heapq
import json
import random
import sys
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from lora_commander import aprs
from lora_commander.bulletin import Sheet
from lora_commander.drivers import bulletin as drv
from lora_commander.drivers.aprs import kiss_encode
from lora_commander.rivers import River

KEY, T0 = "chiave-di-prova-0123", 1_800_000_000.0
CALLS = {"bridge": "N0PNT-1", "central": "N0CEN-1"}

class Sim:
    def __init__(self): self.now, self.heap, self.n, self.back = T0, [], 0, threading.Semaphore(0)
    mine = threading.local()
    def time(self): return self.now + getattr(self.mine, 'off', 0)
    def monotonic(self): return self.now - T0 + 1000
    def sleep(self, dt):
        e = threading.Event(); self.at(self.now + dt, e.set); self.back.release(); e.wait()
    def at(self, t, do): self.n += 1; heapq.heappush(self.heap, (t, self.n, do))
    def thread(self, target):
        def go(): self_e.wait(); target(); self.back.release()
        self_e = threading.Event(); threading.Thread(target=go, daemon=True).start(); self.at(self.now, self_e.set)
    def call(self, t, f): self.at(t, lambda: (f(), self.back.release()))
    def run(self, until):
        while self.heap and self.heap[0][0] <= until:
            t, _, do = heapq.heappop(self.heap); self.now = max(self.now, t); do(); self.back.acquire()
        self.now = until

class Channel:
    """Un solo canale: ognuno aspetta che sia libero, poi trasmette tutto ciò che ha in fila. Chi trasmette non riceve; due insieme si perdono."""
    def __init__(self, sim, speed, lose, rnd): self.sim, self.speed, self.lose, self.rnd, self.ends, self.air, self.clash, self.starts = sim, speed, lose, rnd, {}, [], 0, {}
    def send(self, who, frame):
        q = who.queue; q.append(frame)
        if len(q) == 1 and not who.keyed: self.sim.call(self.sim.now + 0.05 + self.rnd.random() * .3, lambda: self.key(who))
    def key(self, who):
        now = self.sim.now
        if any(s + .1 < now < e for w, (s, e) in self.ends.items() if w != who.name):  # si sente la portante dopo 0,1 s
            return self.sim.call(max(e for w, (s, e) in self.ends.items() if w != who.name) + .05 + self.rnd.random() * .5, lambda: self.key(who))
        frames, who.queue = who.queue, []; who.keyed = True; t = now + .5; start = now
        for f in frames:
            t += len(f) * 8 * 1.03 / self.speed; self.sim.call(t, lambda f=f, a=t - len(f) * 8 / self.speed, b=t: self.land(who, f, a, b))
        self.ends[who.name] = (start, t); self.air.append((who.name, start, t)); self.sim.call(t + .02, lambda: self.end(who))
    def end(self, who):
        who.keyed = False
        if who.queue: self.key(who)
    def land(self, who, f, a, b):
        for o in Station.all:
            if o is who or not o.on: continue
            s, e = self.ends.get(o.name, (0, 0))
            if s < b and e > a: self.clash += 1; continue
            if not self.lose(self.sim.now): o.got.append(f)

class Sock:
    def __init__(self, st): self.st = st
    def __enter__(self): return self
    def __exit__(self, *a): pass
    def recv(self, n):
        st = self.st; st.sim.sleep(.5)
        if not st.got: raise drv.socket.timeout()
        out = b"".join(st.got); st.got = []; return out
    def sendall(self, b): self.st.ch.send(self.st, b)

class Station:
    all = []
    def __init__(self, sim, ch, role, source, clock=0):
        self.sim, self.ch, self.role, self.source, self.name = sim, ch, role, source, CALLS[role]
        self.clock = clock
        self.queue, self.keyed, self.got, self.on, self.saved, self.live = [], False, [], False, None, False
        Station.all.append(self)
    def start(self, saved="same"):
        saved = self.saved if saved == "same" else saved
        d = self.d = drv.BulletinDriver(self.role, {"role": self.role, "callsign": self.name, "key": KEY, "speed": self.ch.speed, "tx": True})
        self.saved = None
        if saved: saved = json.loads(saved); self.saved = json.dumps(saved); d.central.load(saved); d.bridge.load(saved["sent"])
        d.source, d.live, d._connect = self.source, lambda: self.live, lambda: Sock(self)
        self.on, stop = True, threading.Event(); self.stop = stop
        def keep(c, complete=False):
            if complete: self.saved = json.dumps({**c.saved(), "sent": d.bridge.saved()})
        sink = NS(online=lambda: None, network_time=lambda t: None, bulletin=keep)
        def go(): sim_ = self.sim; sim_.mine.off = self.clock; d.run(sink, stop)
        self.sim.thread(go)
    def cut(self): self.stop.set(); self.on = False; self.queue = []; self.got = []

def world(seed):
    """La verità: 194 idrometri ogni 15 minuti, 8 operatori ogni 2 minuti, un messaggio ogni 10, un punto ogni ora."""
    rnd = random.Random(seed); phase = [rnd.random() * 120 for _ in range(8)]
    wave = [rnd.random() < .3 for _ in range(194)]
    def rivers(now):
        out = []
        for n in range(194):
            ts = (now - 420 - 300 * (n % 2)) // 900 * 900
            lv = lambda t: round(1 + n / 100 + (.05 * ((t - T0) // 900) % 1.5 if wave[n] else 0), 2)
            out.append(River(f"TOS0{n:07d}", "Arno", f"P{n}", ts, lv(ts), 9., 12., None, round(lv(ts) - lv(ts - 3600), 2), None, None))
        return out
    def ops(now, who): return [(f"N{i}OP-9", 43.7 + i / 100, 10.9 + ((now - phase[i]) // 120) % 500 / 1e4, (now - phase[i]) // 120 * 120 + phase[i]) for i in (range(8) if who == "a" else (8,)) if i < 8] or [("N8OP-9", 43.6, 10.8, now // 120 * 120)]
    def msgs(now, who): return [NS(ts=t, sender="N1OP-9" if who == "a" else "N8OP-9", recipient="", text=f"{who} messaggio {int((t-T0)//600)}") for k in range(40) if (t := now // 600 * 600 - 600 * k + (0 if who == "a" else -100)) > T0 - 3600]
    def points(now, who): return [NS(event_id=1, id=(10 if who == "a" else 1000) + k, lat=43.7, lon=10.9, kind="other", name=f"Punto {k}", note="", removed=None, created=T0 + 3600 * k, changed=None, ts=T0 + 3600 * k) for k in range(int((now - T0) // 3600) + 1)]
    sheet = Sheet(1, T0 - 9000, "Piena", {f"N{i}OP": [] for i in range(9)}, [])
    return lambda now, who: {**({"event": [sheet], "rivers": rivers(now)} if who == "a" else {}), "operators": ops(now, who), "messages": msgs(now, who), "points": points(now, who)}

def quantile(x, q): x = sorted(x); return x[min(len(x) - 1, int(len(x) * q))] if x else None

def trial(seed, speed, loss, hours, events=(), live=False, bursts=False, clock=0):
    """events: (ora, funzione(a, b)). Restituisce ciò che chi legge al comando avanzato ha visto."""
    Station.all, rnd, sim = [], random.Random(seed), Sim()
    random.seed(seed)
    with mock.patch.object(drv, "time", sim):
        return _trial(sim, rnd, seed, speed, loss, hours, events, live, bursts, clock)

def _trial(sim, rnd, seed, speed, loss, hours, events, live, bursts, clock):
    bad = [0.0, False]
    def lose(now):
        if not bursts: return rnd.random() < loss
        if now > bad[0]: bad[1] = not bad[1]; bad[0] = now + rnd.expovariate(1 / (60 if bad[1] else 60 * (1 - loss) / max(loss, .01)))
        return bad[1]
    ch, truth = Channel(sim, speed, lose, rnd), world(seed)
    a, b = Station(sim, ch, "bridge", lambda: truth(sim.now, "a")), Station(sim, ch, "central", lambda: truth(sim.now, "b"), clock)
    a.live = b.live = live; b.start(); a.start()
    for h, f in events: sim.call(T0 + h * 3600, lambda f=f: f(a, b, sim))
    young = 0; seen, wrong, back = {"op": [], "river": [], "msg": [], "back": [], "point": []}, 0, []
    t = T0
    while t < T0 + hours * 3600:
        t += 60; sim.run(t)
        if not (a.on and b.on): continue
        ca, cb, w = a.d.central, b.d.central, truth(t, "a")
        young += sum(cb.operators[o[0]]["ts"] - clock > o[3] + 3 for o in w["operators"] if o[0] in cb.operators) + sum(k["ts"] - clock > r_.ts + 60 for r_ in w["rivers"] if (k := cb.rivers.get(r_.code)))
        seen["op"] += [t + clock - cb.operators[o[0]]["ts"] if o[0] in cb.operators else 1e5 for o in w["operators"]]
        for r in w["rivers"]:
            k = cb.rivers.get(r.code)
            seen["river"].append(t + clock - k["ts"] if k else 1e5)
            if k: old = [x for x in (r,) if abs(x.ts + clock - k["ts"]) < 61]; wrong += any(x.level != k["level"] for x in old)
        have = {m["text"] for m in cb.messages.values()}
        seen["msg"].append(sum(m.text not in have for m in w["messages"] if t - m.ts > 60))
        have = {m["text"] for m in ca.messages.values()}
        seen["back"].append(sum(m.text not in have for m in truth(t, "b")["messages"] if t - m.ts > 60))
        ids = {k[1] for k, p in cb.points.items()}
        seen["point"].append(sum(p.id not in ids for p in w["points"] if t - p.ts > 60))
    air = sum(e - s for _, s, e in ch.air) / hours / 3600
    m = lambda s: "mai" if s >= 1e5 else f"{s/60:.0f}m"
    for x in (a, b):
        x.cut()
    sim.run(sim.now + 5)
    return NS(sim=sim, a=a, b=b, seen=seen, young=young, line=f"op {m(quantile(seen['op'], .5))}/{m(quantile(seen['op'], .95))}/{m(max(seen['op'][240:] or [0]))} fiumi {m(quantile(seen['river'], .5))}/{m(quantile(seen['river'], .95))}/{m(max(seen['river'][194*30:] or [0]))} msg mancanti max {max(seen['msg'][30:] or [0])} fine {seen['msg'][-1]}/{seen['back'][-1]} punti max {max(seen['point'][30:] or [0])} fine {seen['point'][-1]} canale {air:.1%} scontri {ch.clash} misure sbagliate {wrong} troppo-freschi {young} rifiutati {dict(b.d.central.refused)}", air=air, clash=ch.clash, wrong=wrong)


class FaultsTest(unittest.TestCase):
    """Mai un dato sbagliato o più fresco del vero; un operatore che si muove si sa entro 40 minuti, dopo i quali sarebbe non verificabile."""
    def check_(self, r, first=0):
        self.assertEqual((r.wrong, r.young), (0, 0), r.line)
        self.assertLess(max(r.seen["op"][8 * first:]), 2400, r.line)
        self.assertEqual(r.seen["point"][-1], 0, r.line)

    def test_heavy_losses(self):
        self.check_(trial(3, 9600, .4, 1.5), 30)

    def test_slow_channel_with_restarts(self):
        restart = lambda a, b, sim: a.cut()
        self.check_(trial(1, 1200, .2, 1.5, [(.4, restart), (.42, lambda a, b, sim: a.start()), (.8, restart), (.82, lambda a, b, sim: a.start())]), 20)

    def test_new_archive(self):
        r = trial(2, 1200, .2, 1.2, [(.6, lambda a, b, sim: b.cut()), (.62, lambda a, b, sim: b.start(None))])
        self.assertEqual((r.wrong, r.young, r.seen["point"][-1]), (0, 0, 0), r.line)
        self.assertLess(max(r.seen["op"][-80:]), 2400, r.line)  # dopo dieci minuti c'è di nuovo tutto


if __name__ == "__main__":
    if len(sys.argv) > 3:
        begun = time.time()
        print(trial(int((sys.argv + [1])[4]), int(sys.argv[1]), float(sys.argv[2]), float(sys.argv[3])).line, f"[{time.time() - begun:.0f} s]")
    else:
        unittest.main()
