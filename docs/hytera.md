# Posizioni GPS delle radio Hytera con dsd-fme, su Linux

*[English version](hytera.en.md)*

[dsd-fme](https://github.com/lwvmobile/dsd-fme) decodifica il DMR con una chiavetta RTL-SDR, su Linux e su Raspberry Pi. Legge le posizioni delle radio Motorola (LRRP),
ma non quelle delle Hytera, che usano un protocollo loro, il **Location Protocol** (LP). Qui ci sono:

| File | A che cosa serve |
|---|---|
| [`dsd-fme-hytera.patch`](../tools/dsd-fme-hytera.patch) | aggiunge a dsd-fme la lettura delle posizioni Hytera |
| [`dmr-ricevi.c`](../tools/dmr-ricevi.c) | riceve i ripetitori deboli, che dsd-fme da solo non legge |
| [`hytera_prova.py`](../tools/hytera_prova.py) | costruisce trasmissioni inventate, per provare tutto senza una radio |

Fanno parte di [LoRa-Commander](../README.md), ma funzionano anche da soli.

**Solo ricezione, e solo sulla propria rete o con il consenso di chi la gestisce.** Sono posizioni di persone: non vanno pubblicate. Le trasmissioni cifrate non si leggono.

## Installare dsd-fme con la patch

La patch si applica alla versione `7dd2a43` di dsd-fme (29 dicembre 2026). Su Raspberry Pi OS o Debian a 64 bit:

```sh
sudo apt install cmake build-essential git librtlsdr-dev rtl-sdr libsndfile1-dev libpulse-dev libncurses-dev libcodec2-dev libusb-1.0-0-dev
git clone https://github.com/IU5HJU/LoRa-Commander.git ~/LoRa-Commander    # se non c'è già
mkdir ~/dsd-fme && cd ~/dsd-fme
git clone --depth 1 -b ambe_tones https://github.com/lwvmobile/mbelib.git
git init -q src
git -C src fetch --depth 1 https://github.com/lwvmobile/dsd-fme.git 7dd2a43b4c4c426f6d01c16bf6d08e3716ac20b6
git -C src checkout -q FETCH_HEAD
git -C src apply ~/LoRa-Commander/tools/dsd-fme-hytera.patch
export CMAKE_PREFIX_PATH=$PWD/inst
cmake -S mbelib -B mbelib/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst && make -C mbelib/build -j3 install
cmake -S src -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst -DCMAKE_INSTALL_RPATH=$PWD/inst/lib && make -C build -j3 install
gcc -O3 -march=native -ffast-math -o inst/bin/dmr-ricevi ~/LoRa-Commander/tools/dmr-ricevi.c -lm
```

## Provarlo senza una radio

```sh
cd /tmp
python3 ~/LoRa-Commander/tools/hytera_prova.py prova.wav
~/dsd-fme/inst/bin/dsd-fme -fs -i /tmp/prova.wav -o null -V 0 -L /tmp/posizioni.txt 2>&1 | grep Hytera
```

Deve comparire almeno la radio inventata 9001, a 43.71100 10.90000. La trasmissione contiene anche un rapporto `A002` e una radio senza GPS agganciato.

## Usarlo

La frequenza è un esempio. Le posizioni finiscono in `posizioni.txt`, nello stesso formato delle Motorola: data, ora, ID, latitudine, longitudine, km/h, direzione.

**Segnale forte:**

```sh
~/dsd-fme/inst/bin/dsd-fme -fs -i rtl:0:430.100000M:38:0:12:0:2 -o null -V 0 -L posizioni.txt
```

**Segnale debole da un ripetitore.** La chiavetta si sintonizza 50 kHz sopra, perché al centro ha un disturbo suo:

```sh
rtl_sdr -f 430150000 -s 240000 -g 49 - | ~/dsd-fme/inst/bin/dmr-ricevi -L posizioni.txt | ~/dsd-fme/inst/bin/dsd-fme -fs -l -i - -o null -V 0 -L posizioni.txt
```

Una posizione letta da tutti e due i programmi compare due volte.

## Il formato

Il messaggio LP sta dentro i dati DMR, di solito dopo un'intestazione UDP compressa (SAP 3) o senza (SAP 10). La patch lo cerca per contenuto e controllo, qualunque intestazione lo porti.

| Byte | Contenuto |
|---|---|
| 1 | servizio: `08`, oppure `88` con conferma |
| 2 | tipo di messaggio |
| 2 | lunghezza del contenuto, *n* |
| *n* | contenuto |
| 1 | controllo: somma dei byte da «tipo» a fine contenuto, bit invertiti, più `33` esadecimale |
| 1 | fine: `03` |

Il contenuto comincia con il numero della richiesta (4 byte) e l'indirizzo della radio (4 byte: gli ultimi 3 sono l'ID). Poi dipende dal tipo:

| Tipo | Che cos'è | Dopo l'indirizzo | Letto |
|---|---|---|---|
| `A001` | richiesta di posizione | niente | sì |
| `A002` | risposta | esito (2 byte), poi il GPS | sì, provato solo con trasmissioni costruite |
| `C003` | **rapporto periodico** | 8 byte di significato non noto (visti tutti `FF`, o `0` in ASCII senza GPS agganciato), poi il GPS | **sì, con radio vere** |
| altri | emergenza, rapporti a condizione, con RSSI | | no: dsd-fme ne scrive il tipo e il contenuto |

Il GPS sono 40 caratteri ASCII:

| Caratteri | Esempio | Contenuto |
|---|---|---|
| 1 | `A` | `A` valida, `V` GPS non agganciato |
| 6 | `120000` | ora UTC |
| 6 | `010127` | data, ggmmaa |
| 1 + 9 | `N` `4342.6600` | latitudine, gradi e minuti |
| 1 + 10 | `E` `01054.0000` | longitudine, gradi e minuti |
| 3 | `10.` | velocità in **nodi**: per 1,852 diventa km/h |
| 3 | `090` | direzione in gradi |

Un messaggio `C003` completo, con radio (9001) e posizione inventate:

```
08 C003 0038 00000001 0C002329 FFFFFFFFFFFFFFFF
   413132303030303031303132374E343334322E363630304530313035342E3030303031302E303930 ED 03
```

## Come si è trovato

I tipi di messaggio e il GPS sono documentati dal progetto [ok-dmrlib](https://github.com/OK-DMR/ok-dmrlib). La posizione del GPS dentro `C003` viene da trasmissioni vere:
tutti gli 11 messaggi completi esaminati superavano il CRC DMR a 32 bit e il controllo LP, e l'ID nel messaggio era quello della radio che trasmetteva.

La rete arrivava debole, e dsd-fme non leggeva niente. Le cause:

1. **Troppo rumore in ingresso.** `dmr-ricevi` filtra il canale a circa 8,4 kHz.
2. **Il filtro di dsd-fme non è quello dello standard DMR** (coseno rialzato in radice, alfa 0,2). Con un segnale perfetto non filtrato prima leggeva 15 messaggi su 24; con il filtro giusto, 24 su 24.
3. **Decisioni secche.** dsd-fme sceglie ogni simbolo e dimentica quanto era incerto. `dmr-ricevi` ne tiene conto nel codice correttore 3/4.
4. **Tutto o niente.** dsd-fme butta il messaggio al primo errore. `dmr-ricevi` controlla ogni blocco e completa i mancanti con la ripetizione.

Con la rete vera, a circa 8 dB sul fondo, i blocchi integri sono passati da circa 3 a circa 70 su 100.

Con trasmissioni costruite, messaggi letti su 12:

| Rapporto segnale/rumore in 12,5 kHz | dsd-fme, solo filtro di canale | dsd-fme dopo `dmr-ricevi`, con `-l` | `dmr-ricevi` |
|---|---|---|---|
| 16 dB | 11 | 12 | 12 |
| 12 dB | 7 | 11 | 12 |
| 10 dB | 0 | 7 | 12 |
| 9 dB | 0 | 1 | 12 |
| 7 dB | 0 | 0 | 11 |

## Limiti

- `dmr-ricevi` riceve solo i ripetitori. Radio a radio serve dsd-fme con la patch, non provato con radio vere in quel modo.
- `C003` è provato su **una sola rete**: altri modelli o versioni potrebbero usare un formato diverso.
- La velocità in nodi viene dalla documentazione di ok-dmrlib. La strada fatta fra due posizioni è coerente con i nodi e, in 5 casi su 16, troppa se fossero km/h; manca il confronto con un tachimetro.

**Se una radio Hytera non si legge**, serve la riga `Hytera LP; Opcode: … not decoded` di dsd-fme. Contiene ID e posizione della radio: non pubblicarla senza averli cambiati.

## Ringraziamenti

- [dsd-fme](https://github.com/lwvmobile/dsd-fme) di lwvmobile, e gli autori di DSD
- [ok-dmrlib](https://github.com/OK-DMR/ok-dmrlib), per la documentazione del Location Protocol
- ETSI TS 102 361-1, lo standard DMR

Lavoro di IU5HJU, sviluppato con l'aiuto di Claude (Anthropic).
