# Posizioni delle radio DMR con una chiavetta SDR

La funzione DMR è nata per mostrare sulla mappa la posizione delle radio DMR radioamatoriali Motorola (e compatibili) e Hytera.
Il campo della frequenza è libero: in caso di emergenza, la funzione può essere usata anche per localizzare sulla mappa le radio di reti civili.
Chi la usa è tenuto a rispettare le norme in vigore e ad avere le autorizzazioni necessarie. L'autore declina ogni responsabilità per l'uso che ne viene fatto.

Con una chiavetta RTL-SDR si vedono sulla mappa le radio DMR del proprio gruppo che trasmettono la posizione: Motorola (LRRP) e,
con la [patch](../tools/dsd-fme-hytera.patch) qui sotto, Hytera (Location Protocol).
Solo ricezione: la voce non si ascolta e non si registra, e non si trasmette nulla.

**Usarlo solo sulla propria rete, o con il consenso di chi la gestisce.** Sono posizioni di persone, e chi raggiunge la pagina le vede.

La stessa chiavetta può ascoltare a richiesta i METAR e le [navi](ais.md): intanto la ricezione DMR è ferma, e riparte da sola ([metar.md](metar.md)).

DSD Plus esiste solo per Windows. Qui si usa [dsd-fme](https://github.com/lwvmobile/dsd-fme), libero, come programma a parte.

## Installare dsd-fme

Su Raspberry Pi OS a 64 bit; la compilazione richiede pochi minuti:

```sh
sudo apt install cmake build-essential git librtlsdr-dev rtl-sdr libsndfile1-dev libpulse-dev libncurses-dev libcodec2-dev libusb-1.0-0-dev
mkdir ~/dsd-fme && cd ~/dsd-fme
git clone --depth 1 -b ambe_tones https://github.com/lwvmobile/mbelib.git
git init -q src
git -C src fetch --depth 1 https://github.com/lwvmobile/dsd-fme.git 7dd2a43b4c4c426f6d01c16bf6d08e3716ac20b6
git -C src checkout -q FETCH_HEAD
git -C src apply ~/LoRa-Commander/tools/dsd-fme-hytera.patch   # posizioni Hytera: correggere il percorso se il programma è altrove
git -C src apply ~/LoRa-Commander/tools/dsd-fme-segnale.patch  # misura del segnale e del BER
export CMAKE_PREFIX_PATH=$PWD/inst
cmake -S mbelib -B mbelib/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst && make -C mbelib/build -j3 install
cmake -S src -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst -DCMAKE_INSTALL_RPATH=$PWD/inst/lib && make -C build -j3 install
```

Il programma lo cerca in `~/dsd-fme/inst/bin` o fra i comandi del sistema. Se dsd-fme era già installato senza la patch, spostare la cartella
`~/dsd-fme` e ripetere i comandi.

## Segnali deboli

Per una frequenza che si riceve appena serve anche `dmr-ricevi`:

```sh
gcc -O3 -march=native -ffast-math -o ~/dsd-fme/inst/bin/dmr-ricevi ~/LoRa-Commander/tools/dmr-ricevi.c -lm
```

Poi in **Motore** si mette la spunta **Segnale debole** su quella frequenza. Dipende da **come arriva il segnale, non dalla marca delle radio**:

| Il ripetitore si riceve | Spunta |
|---|---|
| bene, con radio Motorola o Hytera | spenta: la ricezione normale legge di più |
| male, e le posizioni non arrivano | accesa, con radio Motorola o Hytera |

### Segnale e BER

Sotto la frequenza c'è una riga, per esempio `Segnale: S7 circa (−105 dBm) · BER 1,2% (buono) · adesso`. Serve a decidere se mettere la spunta:

| La riga dice | Che cosa fare |
|---|---|
| BER sotto il 2%, buono | lasciare la spunta com'è |
| BER dal 2% al 5%, disturbato | provare la spunta |
| BER dal 5% in su, scarso | provare la spunta; se c'è già, serve un segnale migliore |
| Nessun pacchetto DMR riconosciuto, mentre la rete trasmette | provare la spunta |

Dopo qualche minuto si tiene la scelta con il BER più basso e più posizioni. Conta più il BER dei punti S: un segnale forte ma disturbato si legge male.

- **BER**: bit sbagliati fra i 20 che dicono il tipo di ogni pacchetto, contati con la loro correzione d'errore (Golay 20,8), in media sugli ultimi 600 pacchetti, circa 20 secondi
  di trasmissione. Simulando errori noti la stima è giusta fino al 12%; oltre si legge «oltre 12%».
- **Punti S**: S9 = −93 dBm e 6 dB per punto, come si usa sopra i 30 MHz. La chiavetta **non è tarata**: il riferimento è stimato dal suo rumore proprio, misurato il 1° gennaio 2027 su una sola
  chiavetta. Può sbagliare di uno o due punti, ma va bene per confrontare due frequenze o due antenne.
- Se la rete tace, i punti S sono quelli del rumore.
- I limiti del 2% e del 5% sono una scelta di questo programma, non una norma.

Le due misure arrivano da `dsd-fme-segnale.patch` e da `dmr-ricevi`. Senza la patch la riga resta «non ancora misurato», e tutto il resto funziona.

Le posizioni Hytera si leggono in tutti e due i modi, perché la patch di dsd-fme conosce il loro formato. Con radio Hytera vere è provata solo la ricezione con la spunta,
attraverso un ripetitore ricevuto al limite; senza spunta la lettura è provata solo con trasmissioni simulate.
Radio a radio, senza ripetitore, `dmr-ricevi` non riceve: lì la spunta va lasciata spenta.

La pagina **Motore** dice quante risposte arrivano senza GPS agganciato e quali tipi di messaggio non si leggono. Le posizioni cifrate non si leggono.

Formato, misure, prova senza radio e uso fuori da LoRa-Commander: **[HYTERA_GPS_Decoder](https://github.com/IU5HJU/HYTERA_GPS_Decoder)**. Patch, `dmr-ricevi.c` e `hytera_prova.py` sono gli stessi in `tools/`.

Per controllare la ricezione si avvia dsd-fme a mano, con LoRa-Commander fermo (la frequenza è un esempio):

```sh
~/dsd-fme/inst/bin/dsd-fme -fs -i rtl:0:430.100000M:38:0:12:0:2 -o null -V 0 -Z -L posizioni.txt 2>&1 | tee dmr.log
```

Se le radio trasmettono la posizione ma `posizioni.txt` resta vuoto, serve `dmr.log`. Contiene posizioni di persone: non pubblicarlo.

## Usarlo

Nella pagina **Motore**, sezione **Radio DMR**, c'è una scheda per ogni frequenza, fino a 10; **Aggiungi una frequenza** ne prepara un'altra.
Ognuna ha la sua **frequenza in MHz** (campo libero, da 24 a 1766), il suo **nome del gruppo** (campo libero), i suoi nomi delle radio e il tipo di rete:

- **Radioamatoriale**: è la scelta di partenza. Gli ID che sono nell'elenco di RadioID si abbinano da soli al loro nominativo.
- **Civile**: le radio non sono di nessun radioamatore e contano con il loro ID.

La spunta **Da ricevere** esclude una frequenza senza perdere i suoi nomi. Le scelte restano anche dopo un riavvio.

### Più frequenze, una o più chiavette

- **Chiavette quante le frequenze:** ognuna resta sulla sua, senza salti. Si collegano e basta; se se ne aggiunge o toglie una, la divisione si rifà da sola.
- **Meno chiavette che frequenze:** si salta da una all'altra. Nelle reti Motorola la centrale chiede la posizione a una radio dopo l'altra: si resta
  per **2 giri di interrogazione**, contati dalle richieste della centrale o dalle risposte delle radio, poi si cambia.
- «Segnale DMR» vuol dire almeno 3 pacchetti senza errori e con lo stesso codice colore in 2 secondi, o una posizione: il rumore non conta.
- Si cambia prima se non c'è segnale DMR per 60 secondi, o se in 2 minuti nessuno chiede o manda posizioni; in ogni caso dopo 5 minuti.
- **Priorità**, su una sola frequenza: a ogni salto si ripassa da lei. Con A prioritaria: A, B, A, C, A… Se le chiavette sono più di una ma non
  bastano, la prioritaria ne ha una tutta sua.

Mentre si ascolta una frequenza **le posizioni mandate sulle altre si perdono**: la radio si aggiorna al turno dopo.

Lo stesso ID su due frequenze sono due radio diverse: nell'evento quelle dalla seconda frequenza in poi si scrivono con il numero della rete, `DMR1234G2`.

Sotto c'è una riga per ogni radio ricevuta. **L'ID si vede sempre**; accanto si può mettere un **nome** di 8 caratteri al massimo.

**Nell'evento.** Il tasto **Aggiungi all'evento** fa entrare la radio con il suo ID, come un operatore: ha i suoi avvisi di silenzio e le sue
righe nel registro. **Aggiungi all'evento tutte le radio delle reti civili** lo fa per quelle sentite nelle ultime 24 ore;
quelle delle reti radioamatoriali si aggiungono una per una, perché possono esserci anche estranei.
Si può anche scrivere `DMR1234` fra gli operatori, nella pagina principale.

**Se si spegne un gruppo**, o lo si toglie, le sue radio spariscono dalla mappa e dall'evento, senza allarmi. Le posizioni già ricevute restano nel registro.
Quando si riaccende, le radio tornano sulla mappa; nell'evento si rimettono con **Aggiungi all'evento tutte le radio delle reti civili**, o una per una se la rete è radioamatoriale.
Restano nell'evento i radioamatori abbinati a una radio, che si sentono anche in altri modi, e le radio che riceve l'altra postazione.

**Abbinare una radio a un radioamatore.** Basta scrivere come nome il suo **nominativo**, per esempio IU0ABC: da quel momento ogni posizione vale
come contatto di quell'operatore, anche se di lui si segue solo un altro apparato. Se la radio era nell'evento con il suo ID, al suo posto entra
l'operatore. Con un altro nome l'abbinamento finisce.

**Aggiungi radio** serve a prepararne una non ancora ricevuta.

## L'elenco degli ID radioamatoriali

Una volta alla settimana il programma scarica da [RadioID.net](https://radioid.net) l'elenco pubblico degli ID (circa 5 MB) e lo tiene in
`radioid.db`, così funziona anche senza Internet. Conserva solo ID e nominativo, non i nomi delle persone.
Sulle reti civili l'elenco **non abbina nulla da solo**, perché un ID civile può coincidere per caso con quello di un radioamatore: accanto alla radio
compare solo il suggerimento «Per RadioID è …: abbina».

Queste impostazioni stanno nell'archivio del Raspberry, non nei file del progetto.

Sulla mappa le radio sono punti come le altre stazioni, su ogni mappa perché arrivano via radio. Sono verde acqua; dopo 10 minuti
senza notizie compare l'età della posizione, dopo un'ora diventano grigie. Si vedono tutte, anche nella vista dell'evento.
Quelle nell'evento hanno i colori degli operatori. Si nascondono da **☰ Strati → Radio DMR**, tranne quelle nell'evento.

## Da sapere

- L'ora mostrata è quella di ricezione. Una radio senza GPS agganciato può mandare una posizione vecchia o nessuna.
- Le posizioni fuori dall'Italia e dintorni si scartano: vengono da pacchetti rovinati. Il Motore dice quante.
- Alcuni pacchetti rovinati hanno una posizione, o un ID, che sembra buono. Per questo restano **in attesa di conferma**, fuori dalla mappa e dal
  registro e senza valere come contatto: le posizioni che chiedono più di 300 km/h, quelle a più di 100 km dalle altre radio della rete, e la prima
  di una radio mai sentita. Le conferma una seconda trasmissione, entro un'ora e 20 km. Il Motore elenca gli ID in attesa.
- Per una radio con un nome, o già nell'evento, la prima posizione vale subito, se non è lontana dal gruppo.
- Ogni chiavetta riceve **una frequenza** alla volta, e i dati cifrati non si leggono.
- Resta solo l'ultima posizione di ogni radio, visibile per 7 giorni: niente percorsi.
- Una radio che parla ma non manda la posizione non compare e non vale come contatto.
- Una radio può mandare la posizione da sola: vuol dire che è accesa e in portata, non che l'operatore risponde.
- Alle radio DMR non si può scrivere: l'invio agli operatori dell'evento le salta e lo dice.

**Stato:** provato il 29 dicembre 2026 con una chiavetta RTL2838 (R820T) su un Raspberry Pi 4 e due reti DMR vere, saltando da una all'altra.
Più chiavette insieme e la priorità sono provate solo con dati finti.
