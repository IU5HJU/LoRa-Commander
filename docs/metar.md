# METAR via radio con la chiavetta SDR

I METAR sono il meteo degli aeroporti. Gli equipaggi li chiedono via radio dati, e la risposta si può leggere senza Internet: temperatura, umidità, vento e pressione.
Nella pagina **Motore → METAR** si sceglie che cosa ascoltare e per quanto, poi **Ascolta adesso**.

- La chiavetta è la stessa delle [radio DMR](dmr.md): durante l'ascolto le loro posizioni non arrivano, poi la ricezione riparte da sola. Le radio restano sulla mappa.
- Ogni METAR va sulla mappa, all'aeroporto, e nella mappa meteo pesa di più delle altre stazioni.
- Dei messaggi si conta solo quanti sono e se vengono da un aereo o da terra. Si tengono solo i METAR.
- Chi lo usa è tenuto a rispettare le norme in vigore e ad avere le autorizzazioni necessarie.

| Sistema | Canali in MHz | Programma |
|---|---|---|
| VDL Mode 2 | 136.725, 136.775, 136.825, 136.875, 136.975 | [dumpvdl2](https://github.com/szpajder/dumpvdl2) |
| ACARS | 131.525, 131.725, 131.825, 131.850 | [acarsdec](https://github.com/f00b4r0/acarsdec) |

**Il limite.** I METAR li trasmettono le stazioni **a terra**, di solito in aeroporto: si ricevono solo se l'antenna ne «vede» una. Gli aerei, in alto, si sentono molto più lontano,
ma loro i METAR li chiedono soltanto.

**Stato:** il 1° gennaio 2027, in circa 7 minuti per sistema, si sono ricevuti 14 messaggi VDL2 e 2 ACARS, tutti da aerei. **Nessuna stazione a terra e nessun METAR.**
La lettura del testo è provata con circa 2000 METAR veri presi da Internet, non ancora con uno arrivato via radio.

## Correggere la pressione delle stazioni

Ogni mezz'ora, se Internet c'è, il programma scarica i METAR dell'Italia dal servizio pubblico [Aviation Weather Center](https://aviationweather.gov/data/api/) della NOAA
e li confronta con la pressione delle stazioni ricevute. La richiesta è uguale per tutti e non dice dove siamo.

- Il confronto si fa con gli aeroporti entro 120 km e sotto i 600 m. Si tengono gli ultimi 48 confronti di ogni stazione.
- Dopo 6 confronti, circa 3 ore, se l'errore è sempre lo stesso la mappa meteo lo toglie. Vale anche senza Internet e dopo un riavvio.
- Se l'errore cambia troppo, o la stazione si sposta di più di 2 km, non si corregge.
- **Motore → METAR** dice quante stazioni si possono correggere e di quanto sbaglia ognuna.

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
