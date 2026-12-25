# La mappa di zona senza Internet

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
