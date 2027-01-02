# Il progetto

## Scopo

Un Raspberry Pi che segue e usa **N schede LoRa esterne**, ognuna con il suo firmware. Il Pi non fa da
radio: parla con le schede. Deve funzionare senza Internet.

Fatto: stato delle schede, stazioni ascoltate, messaggi, mappa, eventi di protezione civile, beacon APRS e bollettini via radio.
In seguito: driver VoLoRa, configurazione e aggiornamento del firmware delle schede, eventuali ponti fra reti.

## Come è fatto

```
scheda ── collegamento ── driver ──┐
scheda ── collegamento ── driver ──┼── nucleo (hub.py) ── pagina web e API (server.py)
scheda ── collegamento ── driver ──┘          └── storico SQLite (storage.py)
```

- `model.py`: il formato comune (`Node`, `Message`).
- `drivers/base.py`: quello che un driver deve fare. `run()` si collega e ascolta, `send_text()` invia.
- `weather.py`: riconosce il meteo nei testi e nella telemetria; `radar.py`: orario degli strati da Internet; `map.js` non disegna quelli troppo vecchi (`LAYER_OLD`).
- `hub.py`: un thread per scheda; se cade, riprova con pause crescenti (da 1 a 60 secondi).

MeshCom si raggiunge in due modi, con due driver che condividono la gestione dei messaggi: `meshcom.py` (UDP) e
`meshcom_bt.py` (Bluetooth LE, con la libreria `bleak`, l'unica dipendenza e solo per chi la usa).

Gli altri driver sono `aprs.py` (Dire Wolf, APRS-IS e schede LoRa APRS, in KISS), `dmr.py` (radio DMR con dsd-fme),
`bulletin.py` (bollettini fra centrale operativa e comando avanzato) e `simulator.py` (schede finte per le prove).

## Aggiungere un firmware

1. Un file in `lora_commander/drivers/` con una classe che deriva da `Driver`.
2. La riga corrispondente in `DRIVERS` (`drivers/__init__.py`).
3. Le prove in `tests/`.

## Reti e firmware

| Rete | Collegamento | Stato |
|---|---|---|
| MeshCom | JSON via UDP in rete | in servizio con una scheda vera |
| MeshCom | Bluetooth LE | driver scritto, provato solo contro un nodo finto |
| LoRa APRS | KISS su TCP, con il firmware iGate CA2RXU ([aprs.md](aprs.md)) | driver scritto, provato solo con una scheda finta |
| VoLoRa | seriale USB o rete, da decidere | da scrivere |
| APRS su radio analogica | Dire Wolf in KISS; CAT con Hamlib ([aprs.md](aprs.md)) | in servizio con una radio vera; il CAT è provato solo con una radio finta |
| APRS da Internet | APRS-IS, con Dire Wolf ([aprs.md](aprs.md)) | in servizio, sola ricezione |
| Radio DMR | chiavetta SDR e dsd-fme ([dmr.md](dmr.md)) | in servizio, sola ricezione |
| Navi (AIS) | chiavetta SDR e AIS-catcher ([ais.md](ais.md)) | in servizio, a richiesta, sola ricezione |
| Bollettini | modem KISS ([bollettini.md](bollettini.md)) | provati fra due programmi, non ancora in radio |

## Scelte e limiti

- **Bluetooth:** molti firmware accettano un solo client BLE: se la scheda è collegata al Pi, il telefono
  resta fuori. Dove si può, meglio USB o rete.
- **Ponti fra reti:** un messaggio non passa da solo da una rete all'altra. Se i ponti arriveranno, saranno spenti di base. I bollettini
  sono un'altra cosa: collegano due computer con questo programma.
