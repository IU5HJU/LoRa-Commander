# Navi con la chiavetta SDR (AIS)

Le navi trasmettono da sole posizione, nome, rotta e velocità. Si ricevono senza Internet, con la stessa chiavetta delle [radio DMR](dmr.md).

## Come si usa

1. Pagina **Motore → Navi**: si sceglie per quanto, poi **Ascolta adesso**.
2. Durante l'ascolto le posizioni DMR non arrivano; poi la ricezione riparte da sola. I gruppi restano accesi e le radio restano sulla mappa.
3. Sulla mappa: **Strati → Navi**. Toccando una nave si leggono tipo, velocità, direzione, destinazione, distanza da qui ed età della posizione.

| Simbolo | Significato |
|---|---|
| Sagoma che punta | nave in moto, nella direzione della prua |
| Rombo | nave ferma |
| Grigio | non sentita da mezz'ora |
| Rosso, più grande | segnale di soccorso acceso: uomo in mare, SART, boa EPIRB |

Le navi restano sulla mappa per 24 ore dall'ultima posizione, anche dopo un riavvio. Il colore dice il tipo: la legenda è sotto il pulsante.

## Da sapere

- **Canali:** 161.975 e 162.025 MHz, sempre insieme.
- **Nome e tipo** arrivano ogni 6 minuti circa, la posizione più spesso: all'inizio molte navi hanno solo il numero (MMSI). Servono almeno 15 minuti.
- **Nome e destinazione li scrive l'equipaggio**: possono essere vecchi o sbagliati.
- **Molte barche piccole non trasmettono.** Un tratto di mare vuoto sulla mappa non è per forza vuoto.
- **Fari, boe e stazioni costiere** non si disegnano. Alcuni sono punti virtuali, trasmessi da molto lontano da dove dicono di essere: non indicano la portata.
- **Non è uno strumento per la navigazione**, né per i soccorsi: un segnale di soccorso va sempre riferito alla Guardia Costiera, 1530 o 112.
- Nessun dato va su Internet: l'invio alla rete di AIS-catcher è spento.

## Provato

Il 2 gennaio 2027, da una stazione nell'interno della Toscana a circa 50 km dal mare, in 15 minuti: 527 messaggi, 28 navi, la più lontana a 102 km.
I segnali di soccorso sono provati solo con dati inventati.

## Installare il programma

[AIS-catcher](https://github.com/jvde-github/AIS-catcher), circa 6 minuti su un Raspberry Pi 4:

```sh
sudo apt install cmake build-essential git pkg-config librtlsdr-dev
mkdir ~/ais && cd ~/ais
git clone --depth 1 https://github.com/jvde-github/AIS-catcher.git
cmake -S AIS-catcher -B build -DMINIMAL=ON -DAIRSPY=OFF -DSDRPLAY=OFF -DAIRSPYHF=OFF -DHACKRF=OFF -DHYDRASDR=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst
make -C build -j3 install
```

LoRa-Commander lo cerca nel sistema e in `~/ais/inst/bin`. Provata la versione 0.71, `b7fe3af`.
