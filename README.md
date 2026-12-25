# LoRa-Commander

Programma per Raspberry Pi che riunisce in un solo posto più schede LoRa con firmware diversi
(MeshCom, Meshtastic, VoLoRa, LoRa APRS e altri), collegate via USB, rete, Bluetooth o Wi-Fi.

**Stato: scheletro.** Funziona solo con schede **simulate**: nessun driver di un firmware vero è ancora
scritto, e il programma non è stato provato su un Raspberry Pi.

## Provarlo

Serve Python 3.9 o successivo; nessuna libreria da installare e nessuna connessione a Internet.

```
git clone https://github.com/IU5HJU/LoRa-Commander.git
cd LoRa-Commander
python3 -m lora_commander
```

Poi si apre <http://127.0.0.1:8080>. Senza `--config` partono tre schede simulate.

| Opzione | A cosa serve |
|---|---|
| `--config config.json` | elenco delle schede (vedi `config.example.json`) |
| `--host 0.0.0.0` | rende la pagina raggiungibile dal telefono nella rete di casa |
| `--port 8080` | porta della pagina |
| `--db lora-commander.db` | file con lo storico dei messaggi |

La pagina **non ha ancora una password**: con `--host 0.0.0.0` chiunque sia sulla rete può inviare
messaggi dalle schede. Non esporla su Internet.

## Prove

```
python3 -m unittest discover -s tests
```

Il progetto e i prossimi passi sono in [docs/progetto.md](docs/progetto.md).
