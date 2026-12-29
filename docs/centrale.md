# Installare la centrale sul secondo computer

La **centrale** riceve via radio i bollettini del **ponte**: fiumi, soglie, operatori dell'evento, terremoti. Così la pagina resta aggiornata e l'allarme
dei fiumi funziona anche senza Internet.

**Che cosa è provato.** Il programma, con un finto modem al posto della radio. Il modem Dire Wolf, con l'audio passato da file. **In radio, ancora niente.**

Nella guida `N0CALL` sta per il tuo nominativo e `IP-DEL-PONTE` per l'indirizzo del computer ponte.

## Che cosa serve

- Un computer con **Raspberry Pi OS, Debian, Ubuntu o Linux Mint**. Su Windows questa guida non vale.
- **Internet durante l'installazione.** Falla prima dell'emergenza: dopo non servirà più.
- Il computer ponte acceso, sulla stessa rete, per i passi da 2 a 6.
- Per la prova in radio (passo 7): una radio e un'interfaccia audio da ogni parte.
- Un SSID **libero** per la centrale. Negli esempi è `N0CALL-5`.

## 1. Installare i programmi

Apri il terminale sul secondo computer e scrivi:

```
sudo apt update
sudo apt install git python3 nftables direwolf alsa-utils openssh-client
cd ~
git clone https://github.com/IU5HJU/LoRa-Commander.git
cd LoRa-Commander
```

Tutti i comandi che seguono si danno **dalla cartella `LoRa-Commander`**.

## 2. Leggere chiave e velocità sul ponte

La chiave firma i bollettini: deve essere **identica** sul ponte e sulla centrale. **Sul computer ponte**, nella cartella `LoRa-Commander`:

```
grep -E '"(key|speed)"' config.json
```

- `speed` è la velocità del modem: anche questa deve essere uguale dalle due parti.
- Copia la chiave a mano o con una chiavetta. Mai via radio, per posta elettronica o su GitHub.
- Contano maiuscole, minuscole e trattini.

## 3. Preparare la configurazione

Di nuovo **sul secondo computer**:

```
cp config/centrale.example.json config.json
chmod 600 config.json
nano config.json
```

| Voce | Che cosa scrivere |
|---|---|
| `password` | una password tua per aprire la pagina |
| `callsign` | il tuo nominativo con un SSID libero |
| `key` | la chiave letta al passo 2 |
| `speed` | la velocità del modem: 9600, 1200 o 300, uguale sul ponte |
| `tx` | per ora lascia `false`: la centrale riceve e basta |

In nano si salva con **Ctrl+O**, **Invio**, e si esce con **Ctrl+X**.

## 4. Copiare la mappa e avviare

La mappa di zona serve quando Internet non c'è. Si copia dal ponte, circa 380 MB (se l'utente del ponte non è `pi`, cambialo):

```
scp pi@IP-DEL-PONTE:LoRa-Commander/mappa.pmtiles .
```

Poi si installa il servizio, che parte da solo a ogni accensione. Il comando mette il tuo utente e la tua cartella al posto di quelli del Raspberry:

```
sed "s#=pi\$#=$USER#; s#/home/pi#$HOME#" config/lora-commander.service > servizio
sudo mv servizio /etc/systemd/system/lora-commander.service
sudo chown root:root /etc/systemd/system/lora-commander.service
sudo systemctl daemon-reload
sudo systemctl enable --now lora-commander
```

Apri <http://127.0.0.1:8080> e entra con l'utente `lora` e la tua password.

**Adesso, finché c'è Internet:**

1. Scegli la mappa **Internet** e aspetta che compaia l'elenco dei fiumi. Così la centrale si salva **nomi e soglie**: senza questo passo vedrebbe solo i codici.
2. Apri un evento con gli **stessi operatori** dell'evento aperto sul ponte.
3. Nell'elenco Fiumi metti la spunta alle stazioni che ti interessano. **L'allarme vale solo per quelle.**

La scheda «Bollettini dal ponte» è **Offline**: è giusto, il modem non c'è ancora.

## 5. Prima prova, senza radio

Un finto modem collega i due computer attraverso la rete di casa. **Non esce niente in radio.**

**Sul secondo computer** lascia aperto un terminale con:

```
python3 tools/finto_modem.py
```

Scopri il suo indirizzo, in un altro terminale:

```
hostname -I
```

**Sul ponte** apri `config.json`, cerca la scheda con `"driver": "bulletin"` e dentro `options` metti queste due voci (`tx` si aggiunge se manca):

```
"host": "INDIRIZZO-DEL-SECONDO-COMPUTER",
"tx": true
```

Tra una voce e l'altra serve la virgola, dopo l'ultima no. Poi, sempre **sul ponte**:

```
sudo systemctl restart lora-commander
```

Il programma del ponte riparte in pochi secondi. Entro circa un minuto, **sulla centrale**, controlla:

- nel terminale del finto modem scorrono i pacchetti che cominciano con `{{1`;
- in **Motore, Bollettini via radio** c'è il nominativo del ponte e il numero degli idrometri sale;
- «Scartati» non compare.

## 6. Seconda prova: senza Internet e con pacchetti persi

1. **Sulla centrale**, in `config.json`, metti `"tx": true`: così può chiedere i pacchetti persi. Poi `sudo systemctl restart lora-commander`.
2. Ferma il finto modem con **Ctrl+C** e fallo ripartire perdendo un pacchetto su cinque: `python3 tools/finto_modem.py 8021 5`
3. Togli Internet, ma **lascia collegati fra loro i due computer**: per esempio stacca dal router il cavo della linea. Il ponte manderà gli ultimi dati che ha.
4. **Sul ponte**, in Motore, accendi **Tempo Reale**: non serve aspettare i 15 minuti.
5. Sulla centrale, entro un paio di minuti, l'avviso viola deve dire che i fiumi arrivano via radio dal ponte.

**Alla fine rimetti tutto a posto:**

- sul ponte spegni Tempo Reale, togli la voce `host`, rimetti `"tx": false` e riavvia il programma;
- sulla centrale rimetti `"tx": false`, riavvia il programma e ferma il finto modem con Ctrl+C;
- ricollega Internet.

## 7. Prova in radio

> Da qui in poi **si trasmette**: comincia solo quando radio, antenne e frequenza sono pronte da tutte e due le parti.

**Il modem, su tutti e due i computer.** Se sul ponte Dire Wolf c'è già, non reinstallarlo. Trova il nome della scheda audio:

```
arecord -l
```

È la parola dopo `card 0:` (o 1, 2…). Poi prepara il modem:

```
cp config/modem-bollettini.conf modem.conf
nano modem.conf
```

| Riga | Che cosa scrivere |
|---|---|
| `ADEVICE` | al posto di `Device` il nome della scheda audio |
| `MYCALL` | il nominativo di quel computer, lo stesso di `callsign` |
| `MODEM` | la velocità, uguale dalle due parti e a `speed` in `config.json` |
| `#PTT` | per trasmettere togli il cancelletto e metti la porta giusta |

- Il ponte deve trasmettere, quindi gli serve la riga `PTT`.
- Se il computer ha già una radio APRS, per i bollettini servono **un'altra radio e un'altra scheda audio**.

Installa il servizio del modem:

```
sed "s#=pi\$#=$USER#; s#/home/pi#$HOME#" config/lora-commander-modem.service > servizio
sudo mv servizio /etc/systemd/system/lora-commander-modem.service
sudo chown root:root /etc/systemd/system/lora-commander-modem.service
sudo systemctl daemon-reload
sudo systemctl enable --now lora-commander-modem
```

**L'ordine della prova:**

1. Avvia la centrale con `"tx": false`: ascolta soltanto.
2. Sul ponte metti `"tx": true`, senza `host`, e riavvia il programma. Il primo bollettino parte **subito**, poi ogni 15 minuti.
3. Sulla centrale guarda in Motore quanti pacchetti arrivano e quanti ne mancano.
4. Se riceve bene, metti `"tx": true` anche sulla centrale, con la sua riga `PTT`: potrà chiedere quelli persi.
5. Solo dopo prova **Tempo Reale**. Tiene il canale occupato quasi sempre: controlla che la radio regga e che la centrale riceva dati freschi.

**Per smettere di trasmettere, sul ponte:** `sudo systemctl stop lora-commander-modem`

## Se qualcosa non va

| Che cosa vedi | Che cosa fare |
|---|---|
| Scheda Offline, «Connection refused» | il modem è fermo: `systemctl status lora-commander-modem` |
| Online, ma «Ancora nessun bollettino» | il ponte ha `"tx": true`? Stessa velocità? Guarda che cosa decodifica: `journalctl -u lora-commander-modem -f` |
| «Scartati: firma sbagliata» | la chiave è diversa: ricopiala. Poi riavvia il programma |
| Mancano sempre dei pacchetti | con `"tx": false` è normale. Tempo Reale li rimanda da solo |
| I fiumi hanno solo un codice | la centrale non ha mai visto Internet: ripeti il passo 4 |
| I fiumi arrivano ma l'allarme non suona | metti la spunta alle stazioni; tocca la pagina una volta, il browser blocca il suono finché non lo fai |
| Operatore «non verificabile» | il ponte non ne parla da 40 minuti, oppure l'evento sul ponte non ha quel nominativo |
| Il programma non parte | errore di scrittura in `config.json`: `python3 -m json.tool config.json` dice la riga |

Il registro del programma: `journalctl -u lora-commander -n 50`

## Aggiornare il programma

Con Internet, dalla cartella `LoRa-Commander`, su tutti e due i computer:

```
git pull
sudo systemctl restart lora-commander
```

`config.json`, `modem.conf`, archivio e mappa non vengono toccati.
