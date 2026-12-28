# APRS

Due strade, separate, che si possono usare insieme:

- **da Internet** (rete APRS-IS), senza radio: qui sotto. Provata sulla rete vera, in sola ricezione;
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
- **Gli operatori dell'evento aperto fanno eccezione:** la loro posizione APRS si vede su ogni mappa, con scritto «Internet», ed entra
  nel registro con la provenienza. Il pannello Evento tiene distinto «sentito via radio» da «da Internet»; l'avviso di silenzio
  scatta quando non arriva più nulla da nessuna delle due. Se lo stesso apparato arriva da entrambe si vede un punto solo.
- Non fanno suonare gli avvisi.
- I messaggi APRS stanno con gli altri, con scritto «APRS da Internet».
- Le altre stazioni si tengono tre ore, solo in memoria, per non consumare la SD. I messaggi vanno in archivio.

**Non si trasmette nulla:** niente posizione propria, niente risposte, niente ricevute (chi scrive a noi ripeterà il messaggio
qualche volta: se ne vede uno solo), e nulla passa da Internet alla radio.

## APRS a 144.800 MHz con una radio analogica

```
radio (FT-817) ── SCU-17 (USB) ─┬─ scheda audio ── Dire Wolf (modem AX.25) ── KISS 8001 ── LoRa-Commander
                                └─ porta seriale ── rigctld (Hamlib) ───────── 4532 ──────┘
```

Dire Wolf modula e demodula e chiede il PTT a `rigctld`; LoRa-Commander riceve le trame da Dire Wolf, mostra
posizioni e messaggi e sintonizza la radio. La seriale la apre solo `rigctld`.

**Stato:** provato con audio generato, Dire Wolf 1.7, Hamlib 4.5.5 e radio finta. **Non provato con SCU-17,
FT-817 o un segnale ricevuto in aria.**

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
- Non si inviano né si aspettano le ricevute (ack): chi manda un messaggio numerato lo ripeterà.
- Non si trasmette ancora la propria posizione.
- Sono gestite le trame AX.25 «UI» (APRS). Il packet connesso (BBS) non c'è.
