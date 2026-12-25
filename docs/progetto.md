# Il progetto

## Scopo

Un Raspberry Pi che segue e usa **N schede LoRa esterne**, ognuna con il suo firmware. Il Pi non fa da
radio: parla con le schede. Deve funzionare senza Internet.

Prima versione: stato delle schede, stazioni ascoltate, lettura e invio dei messaggi.
In seguito: configurazione, aggiornamento del firmware, eventuali ponti fra reti.

## Come è fatto

```
scheda ── collegamento ── driver ──┐
scheda ── collegamento ── driver ──┼── nucleo (hub.py) ── pagina web e API (server.py)
scheda ── collegamento ── driver ──┘          └── storico SQLite (storage.py)
```

- `model.py`: il formato comune (`Node`, `Message`).
- `drivers/base.py`: quello che un driver deve fare. `run()` si collega e ascolta, `send_text()` invia.
- `hub.py`: un thread per scheda; se cade, riprova con pause crescenti (da 1 a 60 secondi).

Quando arriverà il primo driver vero, il **collegamento** (seriale, TCP/UDP, BLE) andrà in un modulo a
parte, così lo stesso driver potrà usarne più d'uno.

## Aggiungere un firmware

1. Un file in `lora_commander/drivers/` con una classe che deriva da `Driver`.
2. La riga corrispondente in `DRIVERS` (`drivers/__init__.py`).
3. Le prove in `tests/`.

## Firmware previsti

Da verificare sulle versioni delle schede che si useranno: nessuna di queste vie è ancora provata.

| Firmware | Via più promettente |
|---|---|
| Meshtastic | USB, TCP o BLE, con la libreria Python ufficiale |
| MeshCom | JSON via UDP in rete, oppure console seriale |
| LoRa APRS | KISS su TCP o seriale, secondo il firmware |
| VoLoRa | seriale USB o rete |

## Scelte e limiti

- **Bluetooth:** molti firmware accettano un solo client BLE: se la scheda è collegata al Pi, il telefono
  resta fuori. Dove si può, meglio USB o rete.
- **Ponti fra reti:** non ci sono. Se arriveranno, saranno spenti di base.
