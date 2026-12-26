# LoRa-Commander

Programma per Raspberry Pi che riunisce in un solo posto più schede LoRa con firmware diversi
(MeshCom, Meshtastic, VoLoRa, LoRa APRS e altri), collegate via USB, rete, Bluetooth o Wi-Fi.

**Stato: prima versione.** C'è il driver **MeshCom** in rete (Wi-Fi), provato solo contro un nodo finto:
**non ancora con una scheda vera**, né su un Raspberry Pi. Gli altri firmware sono solo simulati.

## Provarlo

Serve Python 3.9 o successivo; nessuna libreria da installare e nessuna connessione a Internet.

```
git clone https://github.com/IU5HJU/LoRa-Commander.git
cd LoRa-Commander
python3 -m lora_commander
```

Poi si apre <http://127.0.0.1:8080>: utente **`lora`**, password **`commander`**. Senza `--config` partono
tre schede simulate.

| Opzione | A cosa serve |
|---|---|
| `--config config.json` | elenco delle schede (vedi `config.example.json`) |
| `--host 0.0.0.0` | rende la pagina raggiungibile dal telefono nella rete di casa |
| `--port 8080` | porta della pagina |
| `--db lora-commander.db` | file con lo storico dei messaggi |
| `--map zona.mbtiles` | mappa di zona senza Internet (di base `mappa.mbtiles`, se c'è) |

La password di fabbrica è scritta qui, quindi la conoscono tutti: si cambia in `config.json` con
`"web": {"user": "...", "password": "..."}`. La pagina è in HTTP, non cifrata: chi ascolta la rete può
leggere la password. Usarla solo nella rete di casa, non esporla su Internet.

## APRS a 144.800 con una radio

Con Dire Wolf, Hamlib e una scheda audio (SCU-17 o simile) le posizioni APRS ricevute compaiono sulla mappa:
[docs/aprs.md](docs/aprs.md).

## La mappa

La mappa resta sempre visibile: di fianco su schermo largo, in alto sul telefono. Lo sfondo **Zona** usa il
file MBTiles sul Pi e non richiede Internet; senza file, o fuori zona, prende le tessere di OpenStreetMap se
c'è rete, altrimenti disegna i quadrati dei locatori. Come preparare il file: [docs/mappa.md](docs/mappa.md).

## Collegare una scheda MeshCom in Wi-Fi

Pi e scheda devono stare nella stessa rete, meglio se con indirizzi fissi (prenotati sul router).

1. Sulla scheda (console, app o pagina web del nodo), con l'indirizzo del **Pi**:
   ```
   --extudpip 192.168.1.10
   --extudp on
   ```
2. Sul Pi, copiare `config.example.json` in `config.json` e mettere in `host` l'indirizzo della **scheda**.
3. `python3 -m lora_commander --config config.json --host 0.0.0.0`

La scheda resta **In attesa** finché non manda il primo messaggio o la prima posizione. La porta UDP
**1799** del Pi deve essere libera (la usano anche altri programmi per MeshCom) e aperta nel firewall.

Un messaggio "inviato" è partito dal Pi verso la scheda: la conferma di ricezione non è ancora mostrata.
UDP non ha password: chi è sulla stessa rete può fingersi la scheda.

## Prove

```
python3 -m unittest
```

Il progetto e i prossimi passi sono in [docs/progetto.md](docs/progetto.md).
