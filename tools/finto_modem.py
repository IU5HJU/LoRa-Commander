"""Finto modem per provare ponte e centrale senza radio: ciò che uno manda, gli altri collegati lo ricevono.

Sulla centrale: python3 tools/finto_modem.py [porta] [uno ogni quanti pacchetti si perde]
Solo per le prove, in una rete fidata: accetta chiunque.
"""
import socket
import sys
import threading

PORT, LOSE = (int(a) for a in (sys.argv[1:] + ["8021", "0"][len(sys.argv) - 1:])[:2])
clients, lock, count = [], threading.Lock(), 0


def relay(sock, name):
    global count
    rest = b""
    try:
        while data := sock.recv(4096):
            *frames, rest = (rest + data).split(b"\xc0")
            for frame in filter(None, frames):
                with lock:
                    count += 1
                    lost = LOSE and count % LOSE == 0
                    print(count, "da", name, "PERSO apposta" if lost else "", frame[17:77].decode("ascii", "replace"), flush=True)
                    for other in [] if lost else [c for c in clients if c is not sock]:
                        other.sendall(b"\xc0" + frame + b"\xc0")
    except OSError:
        pass
    with lock:
        clients.remove(sock)
    print(name, "scollegato", flush=True)


with socket.create_server(("", PORT)) as server:
    print("finto modem sulla porta", PORT, "- Ctrl+C per fermarlo", flush=True)
    try:
        while True:
            sock, address = server.accept()
            with lock:
                clients.append(sock)
            print(address[0], "collegato", flush=True)
            threading.Thread(target=relay, args=(sock, address[0]), daemon=True).start()
    except KeyboardInterrupt:
        pass
