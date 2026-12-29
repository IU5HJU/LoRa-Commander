"""Formato comune a tutti i firmware: ogni driver traduce il suo protocollo in questi oggetti."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class Node:
    """Una stazione ascoltata da una scheda."""
    board_id: str
    node_id: str
    name: str = ""
    last_seen: float = 0.0
    lat: Optional[float] = None
    lon: Optional[float] = None
    rssi: Optional[float] = None
    snr: Optional[float] = None
    battery: Optional[int] = None  # percentuale
    comment: Optional[str] = None
    located: Optional[float] = None  # quando è arrivata la posizione: può essere più vecchia di last_seen
    own: bool = False  # è la scheda collegata stessa, non una stazione ascoltata
    internet: bool = False  # non arriva via radio
    network: Optional[str] = None  # rete radio di chi trasmette, se non è quella della scheda


@dataclass
class Message:
    board_id: str
    direction: str  # "rx" oppure "tx"
    sender: str
    text: str
    recipient: Optional[str] = None  # None = a tutti
    ts: float = 0.0
    rssi: Optional[float] = None
    snr: Optional[float] = None
    id: Optional[int] = None  # assegnato dall'archivio
    radio_id: Optional[str] = None  # codice del messaggio sulla scheda (prima il nostro ref), per abbinare le conferme
    status: Optional[str] = None  # uno di DELIVERY; None = la scheda non ha detto nulla
    status_by: Optional[str] = None  # nominativo di chi ha confermato, ripetuto o conservato
    status_ts: Optional[float] = None  # quando è arrivata l'ultima conferma
    status_net: Optional[bool] = None  # se è arrivata da Internet
    internet: Optional[bool] = None  # non arriva via radio; None negli archivi più vecchi
    network: Optional[str] = None  # come in Node
    times: Optional[int] = None  # quante volte è stato trasmesso, se lo ripete il programma
    sending: Optional[int] = None  # invio agli operatori dell'evento di cui fa parte (multisend.py)
    copy_of: Optional[int] = None  # lo stesso messaggio era già arrivato per un'altra strada: id del primo (storage.Copies)


@dataclass
class Weather:
    """Una misura meteo ricevuta via radio. None = valore non trasmesso."""
    board_id: str
    station: str  # nominativo di chi l'ha trasmessa
    source: str  # "sensor" (telemetria del nodo) oppure "text" (messaggio METEO)
    ts: float
    place: str = ""  # località scritta nel testo
    temp: Optional[float] = None  # °C
    humidity: Optional[float] = None  # %
    rain: Optional[float] = None  # mm, come indicato da chi trasmette
    rain_day: Optional[float] = None  # mm da mezzanotte
    wind: Optional[float] = None  # km/h
    gust: Optional[float] = None  # km/h
    wind_dir: Optional[float] = None  # gradi da cui soffia, 0 = nord; None anche con calma di vento
    pressure: Optional[float] = None  # hPa, al livello del mare
    pressure_local: Optional[float] = None  # hPa, alla quota della stazione
    internet: bool = False  # non arriva via radio: resta solo in memoria
    network: Optional[str] = None  # come in Node


# Stati di un messaggio inviato, in ordine: uno stato non torna mai indietro.
DELIVERY = ("accepted", "heard", "gateway", "held", "failed", "delivered")
