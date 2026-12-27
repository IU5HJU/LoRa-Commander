# La mappa di zona senza Internet

La mappa è un solo file che sta sul Pi e contiene strade, paesi, edifici, corsi d'acqua e punti utili (ospedali,
vigili del fuoco, municipi, stazioni). Si prepara una volta, con Internet; poi funziona senza.

## Metodo consigliato: PMTiles, direttamente sul Raspberry

[Protomaps](https://docs.protomaps.com/basemaps/downloads) pubblica ogni giorno la mappa del mondo ricavata da
OpenStreetMap. Il suo strumento `pmtiles` ne ritaglia una zona, senza scaricare il resto. Tutta la Toscana con il
massimo dettaglio pesa circa 380 MB; sul Raspberry Pi 4 ha richiesto meno di un minuto (27/12/2026).

1. Scaricare `go-pmtiles_..._Linux_arm64.tar.gz` da https://github.com/protomaps/go-pmtiles/releases ed estrarre `pmtiles`.
2. Nella cartella del programma, con la data di oggi o di ieri (i file restano circa una settimana):
   ```
   ./pmtiles extract https://build.protomaps.com/20261227.pmtiles nuova.pmtiles --bbox=9.65,42.20,12.40,44.50 --maxzoom=15
   ./pmtiles verify nuova.pmtiles && mv nuova.pmtiles mappa.pmtiles
   ```
   `--bbox` è ovest,sud,est,nord in gradi. Con `--dry-run` dice quanto peserebbe, senza scaricare; con `--maxzoom=13`
   pesa circa un quarto.
3. Riavviare il programma: usa `mappa.pmtiles` da solo, oppure il file indicato con `--map`.

Per aggiornare la mappa si ripetono i punti 2 e 3. Il disegno è in `web/vector.js`, la lettura del file in `pmtiles.py`.

## In alternativa: immagini MBTiles, preparate sul PC

Serve un file `.mbtiles` con le tessere della propria zona, preparato una volta sul PC. Il file va copiato sul
Pi come `mappa.mbtiles` nella cartella del programma (oppure indicato con `--map`). Gli strumenti vengono dal
progetto VoLoRa-v3.

I server di `openstreetmap.org` non permettono di scaricare una zona intera, e `tessere_scarica.py` li rifiuta:
serve un server di tessere proprio (per esempio l'immagine Docker `overv/openstreetmap-tile-server` con un
estratto della regione preso da `download.geofabrik.de`; i comandi vanno controllati sulla pagina del progetto).
Con `--jpg` serve anche la libreria Pillow.

```
python3 tools/tessere_scarica.py --url "http://localhost:8080/tile/{z}/{x}/{y}.png" \
    --bbox 10.6,43.2,11.8,44.4 --zoom 5-13 --out tessere --stima      # senza --stima scarica
python3 tools/tessere_zona.py crea tessere mappa.mbtiles --nome "Toscana"
python3 tools/tessere_zona.py controlla mappa.mbtiles
```

`--bbox` è ovest,sud,est,nord in gradi.

La mappa deve citare «© OpenStreetMap contributors» (licenza ODbL): la pagina lo fa da sé.
