# METAR via radio con la chiavetta SDR

I METAR sono il meteo degli aeroporti. Gli equipaggi li chiedono via radio dati, e la risposta si può leggere senza Internet: temperatura, umidità, vento e pressione.
Nella pagina **Motore → METAR** si mette la spunta alle frequenze da ascoltare, si sceglie per quanto, poi **Ascolta adesso**.

- La chiavetta è la stessa delle [radio DMR](dmr.md): durante l'ascolto le loro posizioni non arrivano, poi la ricezione riparte da sola. Le radio restano sulla mappa.
- Si leggono i **METAR** e gli **ATIS**, cioè le informazioni di un aeroporto per chi arriva e chi parte: pista, vento, temperatura, pressione.
- Ogni METAR o ATIS va sulla mappa, all'aeroporto, e nella mappa meteo pesa di più delle altre stazioni.
- Dei messaggi si conta solo quanti sono e se vengono da un aereo o da terra. Si tengono solo METAR e ATIS.
- Chi lo usa è tenuto a rispettare le norme in vigore e ad avere le autorizzazioni necessarie.

| Sistema | Canali in MHz | Programma |
|---|---|---|
| VDL Mode 2 | 136.725, 136.775, 136.825, 136.875, 136.975 | [dumpvdl2](https://github.com/szpajder/dumpvdl2) |
| ACARS | 131.525, 131.725, 131.825, 131.850 | [acarsdec](https://github.com/f00b4r0/acarsdec) |

**Quali frequenze scegliere**

- Quelle dello **stesso sistema** si ascoltano **tutte insieme, di continuo**: toglierne una non fa sentire meglio le altre.
- VDL2 e ACARS sono a circa 5 MHz di distanza e la chiavetta non li copre insieme: se ne scegli da tutti e due, **il tempo si divide a metà**.
- Accanto a ogni frequenza ci sono i messaggi dell'ultimo ascolto, da aerei e da terra: conviene restare dove si sente «da terra».
- La scelta resta nel browser. La prima volta sono spuntate le quattro ACARS.

**Meteo da terra.** La pagina dice anche quanti messaggi da terra parlano di meteo e quante volte un aereo ha chiesto un ATIS. Se restano a zero, da qui il meteo non passa;
se passa ma non si legge, il testo è scritto in un modo che il programma non conosce.

**Quando.** In Italia la misura è di solito ai minuti 20 e 50 (a Pisa 15 e 45) ed è disponibile circa 5-10 minuti dopo: controllato il 2 gennaio 2027 sui METAR di 8 aeroporti in 24 ore.
Via radio però METAR e ATIS partono **quando un equipaggio li chiede**, a qualsiasi minuto.

**Il limite.** I METAR li trasmettono le stazioni **a terra**, di solito in aeroporto: si ricevono solo se l'antenna ne «vede» una. Gli aerei, in alto, si sentono molto più lontano,
ma loro i METAR li chiedono soltanto.

**Stato:** nessun METAR ricevuto via radio finora. Messaggi ricevuti, circa 7 minuti per sistema:

| Quando | VDL2 da aerei | VDL2 da terra | ACARS da aerei | ACARS da terra |
|---|---|---|---|---|
| 1° gennaio 2027 | 14 | 0 | 2 | 0 |
| 2 gennaio 2027, antenna migliore | 1470 | 0 | 21 | **74, tutti su 131.725** |

Poi un'ora intera sulle quattro ACARS, lo stesso giorno: 551 da aerei, 153 da terra, nessun METAR. La lettura degli ATIS è arrivata dopo: provata solo con testi come quelli pubblicati per altri aeroporti nel mondo, non ancora con uno ricevuto qui.

Una stazione a terra quindi si sente: il METAR arriva se un equipaggio lo chiede mentre si ascolta.
La lettura del testo è provata con circa 2000 METAR veri presi da Internet, non ancora con uno arrivato via radio.

## Correggere la pressione delle stazioni

È come un orologio che va sempre 5 minuti indietro: se si sa di quanto sbaglia, si legge l'ora giusta anche senza un altro orologio davanti.

1. **Il riferimento.** La pressione al livello del mare cambia poco da un posto a quello vicino, e gli aeroporti la misurano con barometri tarati.
   Dai METAR degli aeroporti entro 120 km e sotto i 600 m il programma stima quanto dovrebbe segnare la stazione in quel punto: i più vicini contano di più.
2. **Il confronto.** Ogni mezz'ora, se Internet c'è: errore = valore della stazione − valore stimato.
3. **La memoria.** Si tengono gli ultimi 48 confronti di ogni stazione e vale quello centrale (la mediana): un confronto sbagliato non conta. Restano anche dopo un riavvio.
4. **La correzione.** La mappa meteo usa: valore della stazione − errore. Vale anche **senza Internet**.

Un esempio:

| | hPa |
|---|---|
| La stazione `N0CALL-13` segna | 986,2 |
| Errore misurato nei confronti precedenti | −25,0 |
| Valore usato nella mappa: 986,2 + 25,0 | **1011,2** |

Se poi, senza Internet, segna 980,0, la mappa usa 1005,0. Il cambiamento del tempo lo misura la stazione: il METAR è servito solo prima, per scoprire l'errore.

L'errore resta quasi uguale perché di solito il barometro non è tarato, oppure la quota impostata è sbagliata o manca. **Non si corregge** quando:

- i confronti sono meno di 6, cioè circa 3 ore;
- l'errore cambia troppo: non è un difetto fisso;
- la stazione si è spostata di più di 2 km.

La correzione vale solo per i colori e le isobare della mappa meteo: le etichette mostrano sempre il valore trasmesso.
**Motore → METAR** dice quante stazioni si possono correggere e di quanto sbaglia ognuna.

I METAR vengono dal servizio pubblico [Aviation Weather Center](https://aviationweather.gov/data/api/) della NOAA, per l'Italia e i dintorni. La richiesta è uguale per tutti e non dice dove siamo.

**Provato con dati veri**, 27 dicembre 2026 - 1° gennaio 2027: errori imparati fino al giorno prima e controllati sulle 24 ore dopo, 24 stazioni e 1333 misure.
Differenza tipica dagli aeroporti: **da 4,1 a 0,3 hPa**. Per la temperatura la differenza cambia anche di 5 °C da un giorno all'altro: per questo non si corregge.

## Installare i programmi

Su Raspberry Pi OS a 64 bit; pochi minuti:

```sh
sudo apt install cmake build-essential git pkg-config librtlsdr-dev libglib2.0-dev zlib1g-dev
mkdir ~/vdl2 && cd ~/vdl2
export CMAKE_PREFIX_PATH=$PWD/inst PKG_CONFIG_PATH=$PWD/inst/lib/pkgconfig
for p in szpajder/libacars szpajder/dumpvdl2 f00b4r0/acarsdec; do
  n=${p#*/}; git clone --depth 1 https://github.com/$p.git
  cmake -S $n -B build-$n -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst -DCMAKE_INSTALL_RPATH=$PWD/inst/lib && make -C build-$n -j3 install
done
```

Il programma li cerca nel sistema e in `~/vdl2/inst/bin`. Provati: libacars 2.2.3, dumpvdl2 2.7.0, acarsdec `a933b87`.

Posizioni degli aeroporti: [OurAirports](https://ourairports.com/data/), di pubblico dominio; `tools/aeroporti.py` rifà l'elenco.
