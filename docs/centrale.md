# Installare il comando avanzato sul secondo computer

I due computer, **centrale operativa** e **comando avanzato**, hanno lo **stesso programma**. La differenza è una voce in un menù a tendina, in Motore.
Si scambiano via radio ciò che sanno, nei due sensi: se a uno si guasta qualcosa, può vedere ciò che sa l'altro.

I messaggi che si scambiano si chiamano **bollettini**: evento, operatori, messaggi, punti sulla mappa, fiumi, meteo, strade,
terremoti e vulcani. Il comando avanzato può non avere nient'altro: né Internet, né altre radio.

**Che cosa è provato.** Il programma, con un finto modem al posto della radio. Il modem Dire Wolf, con l'audio passato da file. **In radio, ancora niente.**

Nella guida `N0CALL` sta per il tuo nominativo e `IP-DELLA-CENTRALE` per l'indirizzo della centrale operativa.

## Che cosa serve

- Un computer con **Raspberry Pi OS, Debian, Ubuntu o Linux Mint**. Su Windows questa guida non vale.
- **Internet durante l'installazione.** Falla prima dell'emergenza: dopo non servirà più.
- La centrale operativa accesa, sulla stessa rete, per i passi da 4 a 6.
- Per la prova in radio (passo 7): una radio e un'interfaccia audio da ogni parte.
- Un SSID **libero** per il comando avanzato. Negli esempi è `N0CALL-5`.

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

## 2. Scegliere la password

```
cp config/centrale.example.json config.json
chmod 600 config.json
nano config.json
```

Al posto di `CAMBIAMI` scrivi una password tua, per aprire la pagina. In nano si salva con **Ctrl+O**, **Invio**, e si esce con **Ctrl+X**.

## 3. Installare il servizio del modem

Serve per la prova in radio. Finché non scegli una scheda audio resta in attesa e non apre niente. Il primo comando mette il tuo utente e la tua cartella
al posto di quelli del Raspberry:

```
sed "s#=pi\$#=$USER#; s#/home/pi#$HOME#" config/lora-commander-modem.service > servizio
sudo mv servizio /etc/systemd/system/lora-commander-modem.service
sudo chown root:root /etc/systemd/system/lora-commander-modem.service
sudo systemctl daemon-reload
sudo systemctl enable --now lora-commander-modem
```

## 4. Copiare la mappa e avviare

La mappa di zona serve quando Internet non c'è. Si copia dalla centrale operativa, circa 380 MB (se l'utente della centrale operativa non è `pi`, cambialo):

```
scp pi@IP-DELLA-CENTRALE:LoRa-Commander/mappa.pmtiles .
```

Poi si installa il programma, che parte da solo a ogni accensione:

```
sed "s#=pi\$#=$USER#; s#/home/pi#$HOME#" config/lora-commander.service > servizio
sudo mv servizio /etc/systemd/system/lora-commander.service
sudo chown root:root /etc/systemd/system/lora-commander.service
sudo systemctl daemon-reload
sudo systemctl enable --now lora-commander
```

Apri <http://127.0.0.1:8080> e entra con l'utente `lora` e la tua password.

**Adesso, finché c'è Internet:**

1. Guarda che la mappa **Zona** si veda bene ingrandendo i posti che ti interessano: è quella che resta senza Internet.
2. Non aprire nessun evento: quando arriva il primo bollettino la pagina propone **Apri lo stesso evento**, con operatori e idrometri della centrale operativa.
3. Dopo, nell'elenco Fiumi puoi aggiungere altre stazioni. **L'allarme vale solo per quelle con la spunta.**

## 5. Prima prova, senza radio

Un finto modem collega i due computer attraverso la rete di casa. **Non esce niente in radio.**

**Sul secondo computer** lascia aperto un terminale con:

```
python3 tools/finto_modem.py
```

In un altro terminale scopri il suo indirizzo:

```
hostname -I
```

Tutto il resto si fa dalla pagina: **Motore, Bollettini via radio, Configurazione della radio dei bollettini**.

| Voce | Sulla centrale operativa | Sul comando avanzato |
|---|---|---|
| Questo computer è | **Centrale operativa** | **Comando avanzato** |
| Nominativo | il tuo, con un SSID libero | il tuo, con un **altro** SSID libero |
| Chiave | premi **Genera** e copiala | scrivi **la stessa** |
| Modem | TNC o modem in rete | TNC o modem in rete |
| Velocità | 9600 | 9600 |
| Indirizzo del modem | quello del secondo computer | `127.0.0.1` |
| Porta del modem | 8021 | 8021 |
| Permetti la trasmissione | **sì** | no, per ora |

- **Salva prima il comando avanzato**, poi la centrale operativa: il primo bollettino parte appena salvi.
- La chiave si copia a mano o con una chiavetta. Mai via radio, per posta elettronica o su GitHub. Contano maiuscole e minuscole. Dopo il salvataggio
  la pagina non la mostra più.

Entro circa un minuto, **sul comando avanzato**, controlla:

- nel terminale del finto modem scorrono i pacchetti che cominciano con `{{1`;
- in Motore c'è il nominativo della centrale operativa e il numero degli idrometri sale;
- nella pagina principale compare **Apri lo stesso evento**: toccalo;
- «Scartati» non compare.

**Poi lo scambio nei due sensi:** sul comando avanzato accendi **Permetti la trasmissione** e salva. Tocca la mappa e aggiungi un punto dell'evento: in pochi
secondi deve comparire anche sulla centrale operativa, con scritto da chi arriva. Modificalo o toglilo dall'altra parte: vale l'ultima modifica.

## 6. Seconda prova: senza Internet e con pacchetti persi

1. **Sul comando avanzato** controlla che **Permetti la trasmissione** sia acceso: serve per mandare i suoi dati e per chiedere i pacchetti persi.
2. Ferma il finto modem con **Ctrl+C** e fallo ripartire perdendo un pacchetto su cinque: `python3 tools/finto_modem.py 8021 5`
3. Togli Internet, ma **lascia collegati fra loro i due computer**: per esempio stacca dal router il cavo della linea. La centrale operativa manderà gli ultimi dati che ha.
4. **Su tutti e due** accendi **Tempo Reale**: non serve aspettare i 15 minuti.
5. Sul comando avanzato, entro un paio di minuti, l'avviso viola deve dire che i fiumi arrivano via radio dalla centrale operativa.

**Alla fine:** su tutti e due spegni **Permetti la trasmissione** e salva, spegni Tempo Reale, ferma il finto modem con Ctrl+C e ricollega Internet.

## Che cosa succede ai dati

- **Doppioni**: ciò che sanno tutti e due si vede una volta sola, e vale il dato più recente. Uno non rimanda all'altro ciò che ha avuto da lui; in fondo a ogni
  bollettino ognuno dice che cosa ha ricevuto, e l'altro rimanda solo ciò che manca. Chi ha perso l'archivio riceve di nuovo tutto.
- **«✓ L'altra postazione ha tutto…»** nella pagina Motore vuol dire che i dati sono arrivati. «Nessuna conferma» vuol dire che non si sa.
- **Operatori**: uno è in silenzio solo se non lo sente **nessuno dei due**.
- **Evento**: se ne avete aperti due, la pagina chiede se è lo stesso. Rispondi sì da una parte sola: basta.
- **Operatori e idrometri aggiunti o tolti dall'altra parte**: la pagina lo dice e decidi tu. Non cambia niente da solo.
- **Punti sulla mappa**: li cambiano tutti e due e si aggiornano da soli. Nel registro resta chi l'ha fatto.
- **Orologi diversi di più di 3 minuti**: la pagina avvisa e i punti non si aggiornano finché l'ora non è a posto.

## Scegliere le fonti dei dati

Nella pagina principale: **Strati**, poi **Fonti dei dati…**. Ogni fonte ha una spunta per ogni strato della mappa.

- Di base è **tutto acceso**: se una fonte manca, gli strati si riempiono con le altre. Di solito non serve toccare niente.
- Togli una spunta se una fonte dà dati sbagliati o confonde. Sulla mappa resta scritto quali fonti sono spente.
- Le spunte cambiano **solo ciò che si vede**: contatti, messaggi e avvisi usano sempre tutto.

Su ogni computer, in **Motore, Che cosa manda questo computer**, si sceglie che cosa trasmettere: con un canale lento conviene mandare meno.

## 7. Prova in radio

> Da qui in poi **si trasmette**: comincia solo quando radio, antenne e frequenza sono pronte da tutte e due le parti.

Se la centrale operativa non ha ancora il servizio del modem, fai anche lì il passo 3. Se sulla centrale operativa Dire Wolf c'è già, non reinstallarlo.

Poi, nella stessa finestra di Motore, su tutti e due i computer:

| Voce | Che cosa scegliere |
|---|---|
| Modem | **Dire Wolf, con scheda audio** |
| Velocità | uguale dalle due parti: 9600, 1200 o 300 |
| Scheda audio | quella della radio dei bollettini |
| PTT e porta | come l'interfaccia comanda la trasmissione |
| Permetti la trasmissione | per ora **no** |

- Se il computer ha già una radio APRS, per i bollettini servono **un'altra radio e un'altra scheda audio**. Quelle dell'APRS non si possono scegliere.
- La scheda audio è legata alla sua presa USB: se cambi presa, sceglila e salva di nuovo.
- **Prova il PTT, 1 secondo** manda in trasmissione la radio e basta: controlla che vada e che torni in ricezione.

**L'ordine della prova:**

1. Sul comando avanzato lascia spenta la trasmissione: ascolta soltanto.
2. Sulla centrale operativa accendi **Permetti la trasmissione** e salva. Il primo bollettino parte **subito**, poi ogni 15 minuti.
3. Sul comando avanzato guarda quanti pacchetti arrivano e quanti ne mancano. **Livelli audio** dice se il segnale è troppo basso o troppo alto.
4. Se il comando avanzato non decodifica, cambia poco per volta **Audio verso la radio** sulla centrale operativa.
5. Quando riceve bene, permetti la trasmissione anche sul comando avanzato: manderà i suoi dati e chiederà i pacchetti persi.
6. Solo dopo prova **Tempo Reale**. Tiene il canale occupato quasi sempre: controlla che la radio regga e che il comando avanzato riceva dati freschi.

**Per smettere di trasmettere:** togli **Permetti la trasmissione** e salva. Oppure, da terminale: `sudo systemctl stop lora-commander-modem`

## Se qualcosa non va

| Che cosa vedi | Che cosa fare |
|---|---|
| Scheda Offline, «Connection refused» | il modem è fermo o non è scelta la scheda audio: `journalctl -u lora-commander-modem -n 20` dice perché |
| «ha cambiato presa USB» | scegli di nuovo la scheda audio e salva: è una protezione, per non usare la radio sbagliata |
| Online, ma «Ancora nessun bollettino» | la centrale operativa trasmette? Stessa velocità? Guarda **Righe di Dire Wolf** in Motore |
| «Scartati: firma sbagliata» | la chiave è diversa: ricopiala e salva |
| Mancano sempre dei pacchetti | se questo computer non può trasmettere è normale: non può chiederli. Tempo Reale li rimanda da solo |
| Un fiume ha solo un codice | è una stazione nuova, che il programma non conosce ancora |
| Uno strato è vuoto | guarda **Strati, Fonti dei dati…**: forse una spunta è tolta. Sull'altro computer guarda **Che cosa manda questo computer** |
| «Orologio non sincronizzato», ora sbagliata | senza Internet l'ora si mette a mano: `sudo date -s "2027-01-15 14:30"` |
| I fiumi arrivano ma l'allarme non suona | metti la spunta alle stazioni; tocca la pagina una volta, il browser blocca il suono finché non lo fai |
| La centrale operativa non vede i dati del comando avanzato | sul comando avanzato è acceso **Permetti la trasmissione**? |
| «L'orologio … diversi di … minuti» | correggi l'ora sul computer sbagliato, come qui sopra |
| Operatore «non verificabile» | la centrale operativa non ne parla da 40 minuti, oppure l'evento sulla centrale operativa non ha quel nominativo |
| Il programma non parte | errore di scrittura in `config.json`: `python3 -m json.tool config.json` dice la riga |

Il registro del programma: `journalctl -u lora-commander -n 50`

## Aggiornare il programma

Con Internet, dalla cartella `LoRa-Commander`, su tutti e due i computer. Configurazione, archivio e mappa non vengono toccati:

```
git pull
sudo systemctl restart lora-commander lora-commander-modem
```
