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

Il driver MeshCom gestisce da sé il proprio UDP. Quando un firmware si potrà raggiungere in più modi
(seriale, TCP, BLE), il **collegamento** andrà in un modulo a parte.

## Aggiungere un firmware

1. Un file in `lora_commander/drivers/` con una classe che deriva da `Driver`.
2. La riga corrispondente in `DRIVERS` (`drivers/__init__.py`).
3. Le prove in `tests/`.

## Firmware previsti

Da verificare sulle versioni delle schede che si useranno: nessuna è ancora provata con hardware.

| Firmware | Via più promettente |
|---|---|
| Meshtastic | USB, TCP o BLE, con la libreria Python ufficiale |
| MeshCom | JSON via UDP in rete (**driver scritto**, `drivers/meshcom.py`) |
| LoRa APRS | KISS su TCP o seriale, secondo il firmware |
| VoLoRa | seriale USB o rete |
| APRS su radio analogica | Dire Wolf in KISS e rigctld (**driver scritto**, [aprs.md](aprs.md)) |

## Scelte e limiti

- **Bluetooth:** molti firmware accettano un solo client BLE: se la scheda è collegata al Pi, il telefono
  resta fuori. Dove si può, meglio USB o rete.
- **Ponti fra reti:** non ci sono. Se arriveranno, saranno spenti di base.
