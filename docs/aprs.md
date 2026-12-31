# APRS

Più strade, separate, che si possono usare insieme:

- **da Internet** (rete APRS-IS), senza radio: qui sotto. Provata sulla rete vera, in sola ricezione;
- **LoRa APRS via radio** a 433.775 MHz, con una scheda in Wi-Fi: [qui](#lora-aprs-a-433775-mhz);
- **via radio** a 144.800 MHz: [più avanti](#aprs-a-144800-mhz-con-una-radio-analogica).

## APRS da Internet

```
APRS-IS (euro.aprs2.net) ── Dire Wolf ── KISS 8001, canale 10 ── LoRa-Commander
```

Nel `config.json` **basta il nominativo**: la password di APRS-IS si calcola da sola e non va scritta da nessuna parte.

```
{"id": "aprs-internet", "name": "APRS da Internet", "driver": "aprs",
 "options": {"callsign": "N0CALL-12", "source": "internet"}}
```

La password dimostra solo che si è scritto il proprio nominativo: usare il proprio, da radioamatori autorizzati.

**Installazione.** Serve Dire Wolf 1.7 o successivo (`ICHANNEL`); Debian 12 ha la 1.6, quindi si compila:

```
sudo apt install git cmake g++ libasound2-dev libudev-dev libhamlib-dev libhamlib-utils
git clone --branch 1.8.1 https://github.com/wb2osz/direwolf.git
cd direwolf && mkdir build && cd build && cmake .. && make -j3 && sudo make install
cd ~/LoRa-Commander
sudo cp config/lora-commander-direwolf.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lora-commander-direwolf
sudo systemctl restart lora-commander
```

`journalctl -u lora-commander-direwolf` deve dire `logresp … verified`. La porta 8001 è chiusa verso la rete dal servizio.

**Cosa si riceve.** Tutto entro 150 km dal centro della Toscana, più il traffico dei nominativi toscani (I5, IK5, IU5, IW5, IZ5…)
ovunque siano, e i messaggi diretti al proprio nominativo. Si cambia con `"filter"` ([sintassi](https://www.aprs-is.net/javAPRSFilter.aspx))
e `"server"` fra le opzioni.

**Dove si vede.**

- Stazioni, meteo e terremoti da Internet compaiono **solo con la mappa Internet**: punti viola, con il nome da vicino.
- **Gli operatori dell'evento aperto:** anche la loro posizione APRS si vede **solo sulla mappa Internet**. Entra però nel registro,
  e nel pannello Evento il contatto vale contro l'avviso di silenzio, con scritto «Internet». Sulle mappe Zona e Quadrati un
  avviso elenca chi ha una posizione più recente da Internet.
- La sigla dell'apparato dice da che rete arriva la stazione: «LoRa APRS», «MeshCom» o «VoLoRa», sempre con «Internet».
- Non fanno suonare gli avvisi.
- I messaggi APRS stanno con gli altri, con scritto «APRS da Internet».
- Le altre stazioni si tengono tre ore, solo in memoria, per non consumare la SD. I messaggi vanno in archivio.

**Non si trasmette nulla:** niente posizione propria, niente risposte, niente ricevute (chi scrive a noi ripeterà il messaggio
qualche volta: se ne vede uno solo), e nulla passa da Internet alla radio.

## LoRa APRS a 433.775 MHz

```
antenna ── scheda LoRa 433 MHz (firmware iGate CA2RXU) ── Wi-Fi, KISS 8001 ── LoRa-Commander
```

**Stato:** provato con una scheda finta che codifica i pacchetti come il firmware 4.0.4. **Non ancora con una scheda vera.**

1. Caricare sulla scheda [LoRa APRS iGate](https://github.com/richonguzman/LoRa_APRS_iGate) dal
   [browser](https://richonguzman.github.io/lora-igate-web-flasher/installer.html).
2. Nella sua pagina: nominativo con un SSID libero, Wi-Fi di casa, 433.775 MHz, SF12, 125 kHz, CR 4/5.
3. **TNC server acceso**, protocollo **KISS**.
4. **APRS-IS spento** e **trasmissione LoRa spenta**. Con APRS-IS acceso la scheda manda anche ciò che prende da Internet: il
   programma lo riconosce dal percorso e lo segna «(Internet)», ma è meglio non averlo.
5. Nel `config.json`, con l'indirizzo della scheda:

```
{"id": "lora-aprs", "name": "LoRa APRS", "driver": "aprs", "network": "LoRa APRS",
 "options": {"host": "192.168.1.60", "callsign": "N0CALL-7"}}
```

La scheda non comunica RSSI e SNR. Con la trasmissione accesa, chiunque sia nella rete di casa può trasmettere dalla porta 8001.
Una scheda già scritta nel `config.json` ma non ancora in uso si lascia ferma con `"enabled": false`.

## APRS a 144.800 MHz: solo ricevere

```
radio ── scheda audio USB (SCU-17 o simile) ── Dire Wolf ── KISS 8011 ── LoRa-Commander
```

**Stato:** provato con segnali veri il 28 dicembre 2026, con un'interfaccia USB con scheda audio Burr-Brown e doppia seriale CP2105: oltre
30 stazioni in pochi minuti. Solo ricezione.

Basta l'audio: niente PTT, e il CAT è facoltativo. La frequenza e il modo si scelgono a mano sulla radio: **144.800 MHz, FM**. Il nome della scheda audio è la parola dopo «card N:» in `arecord -l`.

```
{"id": "vhf", "name": "APRS 144.800", "driver": "aprs",
 "options": {"callsign": "N0CALL-8", "audio": "CODEC"}}
```

```
sudo cp config/lora-commander-direwolf-radio.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lora-commander-direwolf-radio
sudo systemctl restart lora-commander
```

È un Dire Wolf separato da quello di Internet: ciò che si sente via radio **non viene rilanciato ad APRS-IS** (niente iGate) e nulla si
trasmette. Le stazioni si vedono su tutte le mappe, come ogni dato via radio.

**Livello audio.** Nella pagina Motore, **Taratura e debug** mostra ogni secondo il livello di adesso e quello degli ultimi pacchetti, con
le barre colorate, senza fermare l'ascolto. Si regola sulla radio o sull'interfaccia (uscita DATA/USB, manopola RX):

| Livello dei pacchetti | Colore | |
|---|---|---|
| sotto 5 | rosso | troppo basso (limite di Dire Wolf) |
| 5-29 | giallo | un po' basso: vicino al fruscio di fondo |
| **30-90** | **verde** | giusto; l'ideale è 50 |
| 91-110 | giallo | un po' alto |
| sopra 110 | rosso | troppo alto (limite di Dire Wolf): il suono si taglia |

La stessa finestra mostra la scheda audio, le porte seriali e le ultime righe di Dire Wolf. I livelli stanno in memoria
(`/run/lora-commander-radio`), non sulla SD.

**Qualsiasi radio.** Nella stessa finestra, sotto «Radio», si scelgono la scheda audio e il PTT: nessuno, seriale su RTS, su DTR o su
entrambi, via CAT, scheda USB CM108 o VOX. Il CAT è facoltativo: senza, la frequenza si sceglie sulla radio.

- La **trasmissione è spenta** finché non si mette la spunta. Da spenta, l'uscita audio è muta e la porta del PTT non viene aperta.
- Accesa, chi apre la pagina può inviare messaggi APRS con il nominativo della scheda. Il programma trasmette solo i messaggi scritti da un
  operatore, le ricevute e, se acceso, il [beacon di posizione](#beacon-di-posizione-con-la-frequenza-qsy). Niente ripetizione di pacchetti altrui.
- **Prova il PTT** manda la radio in trasmissione per circa un secondo: serve a capire se la linea è RTS o DTR.
- **Attenzione:** Linux, aprendo una porta seriale, alza per un attimo RTS e DTR. Con il PTT su quelle linee la radio dà un colpo di
  portante quando si prova il PTT, si accende la trasmissione, parte Dire Wolf o si cerca il CAT sulla porta sbagliata. Per questo la porta
  scelta per il PTT non si può usare per il CAT.
- La scelta sta nell'archivio e in `radio.json`, da cui Dire Wolf la rilegge: si riavvia da solo.

**Livello audio verso la radio.** Dire Wolf esce sempre al massimo: il livello si decide con il cursore, che è il volume della scheda audio
(`amixer`). Resta salvato e si reimposta all'avvio. Il Raspberry non può misurare la deviazione, quindi si procede così:

1. PTT salvato e trasmissione **spenta** (da accesa la scheda audio è di Dire Wolf).
2. Cursore basso, poi **Trasmetti un pacchetto di prova**: circa 2,5 secondi, con il nominativo della scheda, quando la frequenza è libera.
   C'è per il PTT su RTS o DTR e per il VOX.
3. Si alza poco per volta finché la finestra dice quale ripetitore l'ha ripetuto. Più su non serve: il suono si distorce.

**Stato:** provato con una radio vera il 29 dicembre 2026, PTT su RTS della porta «Standard» di una CP2105: il pacchetto di prova è stato ripetuto
da tre ripetitori. Con la scheda Burr-Brown il volume al 64% (-27 dB) non bastava, al 74% (-20 dB) sì. Un messaggio scritto dalla
pagina è stato ripetuto da due digipeater e confermato in 9 secondi da un Yaesu FT5D;
a un messaggio del FT5D la ricevuta automatica è partita subito. **Non ancora provati** con una radio vera: il PTT via CAT, CM108 e VOX.

**CAT con Hamlib.** Serve `sudo apt install libhamlib-utils`. Nella stessa finestra si scelgono porta, radio e velocità; **Cerca la radio**
prova a riconoscerla da sola (Yaesu). Con una CP2105 il CAT è la porta «Enhanced»; la «Standard» di solito è quella del PTT e per il CAT non si può scegliere.
La scelta resta nell'archivio. Il programma legge solo frequenza e modo e avvisa se non è su 144.800 MHz.

Si usa `rigctl` tenuto dentro il programma, non `rigctld`: provato con Hamlib 4.5.4, `rigctld -P NONE` con il modello FT-817 manda lo stesso
alla radio il comando di trasmissione. Con alcuni modelli Hamlib, collegandosi, può cambiare impostazioni CAT della radio (per esempio il
tempo di attesa del CAT). **Stato:** provato con una radio finta.

**ModemManager.** Il servizio per i modem cellulari prova ogni seriale appena collegata, e su un'interfaccia radio può azionare il PTT. Con
una CP2105 (`lsusb`: `10c4:ea70`) gli si dice di ignorarla:

```
sudo cp config/78-lora-commander-radio.rules /etc/udev/rules.d/
sudo udevadm control --reload
```

La regola vale da quando si ricollega l'interfaccia.

## APRS a 144.800 MHz con una radio analogica

```
radio (FT-817) ── SCU-17 (USB) ─┬─ scheda audio ── Dire Wolf (modem AX.25) ── KISS 8001 ── LoRa-Commander
                                └─ porta seriale ── rigctld (Hamlib) ───────── 4532 ──────┘
```

Dire Wolf modula e demodula e chiede il PTT a `rigctld`; LoRa-Commander riceve le trame da Dire Wolf, mostra
posizioni e messaggi e sintonizza la radio. La seriale la apre solo `rigctld`.

**Stato:** provato con audio generato, Dire Wolf 1.7, Hamlib 4.5.5 e radio finta. **Con una radio vera è provata
solo la ricezione, nel modo qui sopra: CAT, PTT e trasmissione no.**

### Installazione sul Raspberry Pi

```
sudo apt install direwolf libhamlib-utils
ls -l /dev/serial/by-id/     # le due porte seriali della SCU-17
arecord -l                   # la scheda audio
```

La SCU-17 ha due porte seriali, «Enhanced» (CAT) e «Standard» (PTT). Su Linux di solito la Enhanced è quella
che finisce con `if00`, ma va verificato: se `rigctld` non risponde, provare l'altra.

### Radio

Modello Hamlib: FT-817 **1020**, FT-818 **1041** (altre radio: `rigctl -l`). Seriale 8N2; la velocità deve
essere quella del menu CAT della radio (di fabbrica 4800). Sull'FT-817 il programma sceglie il modo `PKTFM`
(cioè PKT, l'audio passa dal connettore dati); nel menu va scelta la velocità packet a 1200.

**Cavi:** non verificati. Servono l'audio e il PTT sul connettore DATA e il CAT sul connettore ACC: controllare
sul manuale della SCU-17 quali cavi sono nella confezione per l'FT-817.

### Avvio

```
rigctld -m 1020 -r /dev/serial/by-id/…-if00-port0 -s 4800 -T 127.0.0.1
direwolf -c config/direwolf.conf -t 0
python3 -m lora_commander --config config.json
```

Nel `config.json`:

```
{"id": "vhf", "name": "APRS 144.800", "driver": "aprs",
 "options": {"callsign": "N0CALL-10", "tx": false, "rig": {"frequency": 144800000, "mode": "PKTFM"}}}
```

Regolare il volume di ricezione (`alsamixer`) finché Dire Wolf segnala un «audio level» intorno a 50.

### Trasmettere

La trasmissione è **spenta**: si accende con `"tx": true` e il proprio nominativo. Da quel momento chi entra nella
pagina può far trasmettere la radio: cambiare la password di fabbrica e, con `--host 0.0.0.0`, usare solo una
rete di casa fidata (la pagina è in HTTP, non cifrata).
Dire Wolf accetta collegamenti KISS da tutta la rete: chiudere la porta 8001 nel firewall.

- Senza destinatario il testo parte come bollettino `BLN0`; con un nominativo è un messaggio APRS.
- Un messaggio a un nominativo parte numerato: sotto si legge **Ripetuto da** (il primo digipeater da cui lo si risente) e poi **Consegnato**,
  quando l'apparato risponde con la ricevuta (ack). La consegna vale come contatto dell'operatore.
- **Senza ricevuta il messaggio si ritrasmette da solo, fino a 3 volte**: dopo circa 30 secondi, poi 60, poi 120. Un minuto dopo l'ultima risulta «Nessuna
  conferma». Si ferma alla prima ricevuta, e il numero resta lo stesso: chi l'ha già ricevuto di norma non lo vede doppio. Le attese crescono, con qualche
  secondo a caso, per non caricare di più una frequenza affollata. Sotto l'esito si legge quante volte è stato trasmesso. I bollettini a tutti non si ripetono.
- A chi scrive al nostro nominativo via radio si risponde **da soli** con la ricevuta, altrimenti ripeterebbe il messaggio. Solo a trasmissione
  accesa: una ogni 15 secondi al massimo, e non più di cinque per messaggio.
- Se la radio perde la ricevuta ma un iGate la porta su APRS-IS, vale lo stesso: serve la scheda APRS-IS. Dopo un riavvio del programma le ripetizioni
  non riprendono e la ricevuta non viene più abbinata.
- La propria posizione parte solo con il beacon acceso: [qui sotto](#beacon-di-posizione-con-la-frequenza-qsy).
- Sono gestite le trame AX.25 «UI» (APRS). Il packet connesso (BBS) non c'è.

## Beacon di posizione con la frequenza (QSY)

Nella pagina Motore, **Beacon di posizione APRS**: vale per la radio con scheda audio, è **spento** finché non lo si accende e trasmette solo se la
trasmissione della radio è permessa. Il commento comincia con la frequenza su cui si ascolta, così le radio Yaesu e Kenwood con il tasto QSY o TUNE possono
passarci. Il formato è quello della [specifica APRS](http://www.aprs.org/info/freqspec.txt), uguale a quello di un Yaesu FTM-400:

```
=4342.66N/01054.00E-430.237MHz Toff +160 Centrale operativa
```

| Parte | Significato |
|---|---|
| `430.237MHz` | frequenza; 430,2375 si tronca a 430.237, come fa lo Yaesu |
| `Toff`, `T077`, `C077`, `D023` | nessun tono, CTCSS in trasmissione, CTCSS anche in ricezione, DCS. Il tono è senza decimali |
| `+160`, `-060`, `-000` | spostamento del ripetitore in decine di kHz: +1,6 MHz, -0,6 MHz, simplex |

- **Posizione**: un punto scelto sulla mappa o scritto a mano, oppure quella della scheda MeshCom.
- **Intervallo** da 10 minuti a 1 ora. Salvando con il beacon acceso, quello nuovo parte subito; un riavvio del programma non ne aggiunge.
- **Trasmetti adesso** manda il pacchetto salvato, anche a beacon spento. La pagina dice quando è partito e chi lo ha ripetuto.
- Il beacon parte da solo, quindi **non vale come contatto** dell'operatore con lo stesso nominativo.
- Chiunque può leggerlo, e un iGate che lo sente lo pubblica su Internet, anche se qui Internet è spento.

**Stato:** provato in aria il 31 dicembre 2026: il beacon è stato ripetuto da un digipeater e uno Yaesu ha preso con il tasto QSY la frequenza simplex.
**Lo spostamento non è stato applicato** nella prova a 145,500 MHz con +0,6: da rifare con le coppie di un ripetitore vero (così trasmetterebbe a 146,100, fuori
dalla banda europea). I manuali APRS di FTM-200 e FTM-350 dicono solo che il QSY imposta la frequenza, senza parlare di tono e spostamento.
