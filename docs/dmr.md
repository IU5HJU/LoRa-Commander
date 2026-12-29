# Posizioni delle radio DMR con una chiavetta SDR

Con una chiavetta RTL-SDR si vedono sulla mappa le radio DMR del proprio gruppo che trasmettono la posizione (LRRP).
Solo ricezione: la voce non si ascolta e non si registra, e non si trasmette nulla.

**Usarlo solo sulla propria rete, o con il consenso di chi la gestisce.** Sono posizioni di persone, e chi raggiunge la pagina le vede.

DSD Plus esiste solo per Windows. Qui si usa [dsd-fme](https://github.com/lwvmobile/dsd-fme), libero, come programma a parte.

## Installare dsd-fme

Su Raspberry Pi OS a 64 bit; la compilazione richiede pochi minuti:

```sh
sudo apt install cmake build-essential git librtlsdr-dev rtl-sdr libsndfile1-dev libpulse-dev libncurses-dev libcodec2-dev libusb-1.0-0-dev
mkdir ~/dsd-fme && cd ~/dsd-fme
git clone --depth 1 -b ambe_tones https://github.com/lwvmobile/mbelib.git
git clone --depth 1 https://github.com/lwvmobile/dsd-fme.git src
export CMAKE_PREFIX_PATH=$PWD/inst
cmake -S mbelib -B mbelib/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst && make -C mbelib/build -j3 install
cmake -S src -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst -DCMAKE_INSTALL_RPATH=$PWD/inst/lib && make -C build -j3 install
```

Il programma lo cerca in `~/dsd-fme/inst/bin` o fra i comandi del sistema.

## Usarlo

Nella pagina **Motore**, sezione **Radio DMR**, ci sono due reti separate, ognuna con la sua **frequenza in MHz** (campo libero, da 24 a 1766),
il suo **nome del gruppo** (campo libero) e i suoi nomi delle radio:

- **Rete civile**: è quella normale. Le radio non sono di nessun radioamatore e contano con il loro ID.
- **Rete radioamatoriale**: per i casi eccezionali. Gli ID che sono nell'elenco di RadioID si abbinano da soli al loro nominativo.

La chiavetta è una: dal menu si sceglie quale rete ricevere, o di spegnere. La scelta resta anche dopo un riavvio.

Sotto c'è una riga per ogni radio ricevuta. **L'ID si vede sempre**; accanto si può mettere un **nome** di 8 caratteri al massimo.

**Nell'evento.** Il tasto **Aggiungi all'evento** fa entrare la radio con il suo ID, come un operatore: ha i suoi avvisi di silenzio e le sue
righe nel registro. **Aggiungi all'evento tutte le radio ricevute** lo fa per quelle della rete civile sentite nelle ultime 24 ore.
Si può anche scrivere `DMR1234` fra gli operatori, nella pagina principale.

**Abbinare una radio a un radioamatore.** Basta scrivere come nome il suo **nominativo**, per esempio IU0ABC: da quel momento ogni posizione vale
come contatto di quell'operatore, anche se di lui si segue solo un altro apparato. Se la radio era nell'evento con il suo ID, al suo posto entra
l'operatore. Con un altro nome l'abbinamento finisce.

**Aggiungi radio** serve a prepararne una non ancora ricevuta.

## L'elenco degli ID radioamatoriali

Una volta alla settimana il programma scarica da [RadioID.net](https://radioid.net) l'elenco pubblico degli ID (circa 5 MB) e lo tiene in
`radioid.db`, così funziona anche senza Internet. Conserva solo ID e nominativo, non i nomi delle persone.
Sulla rete civile l'elenco **non abbina nulla da solo**, perché un ID civile può coincidere per caso con quello di un radioamatore: accanto alla radio
compare solo il suggerimento «Per RadioID è …: abbina».

Queste impostazioni stanno nell'archivio del Raspberry, non nei file del progetto.

Sulla mappa le radio sono punti come le altre stazioni, su ogni mappa perché arrivano via radio. Sono verde acqua; dopo 10 minuti
senza notizie compare l'età della posizione, dopo un'ora diventano grigie. Si vedono tutte, anche nella vista dell'evento.
Quelle nell'evento hanno i colori degli operatori. Si nascondono da **☰ Strati → Radio DMR**, tranne quelle nell'evento.

## Da sapere

- L'ora mostrata è quella di ricezione. Una radio senza GPS agganciato può mandare una posizione vecchia o nessuna.
- Le posizioni fuori dall'Italia e dintorni si scartano: vengono da pacchetti rovinati. Il Motore dice quante.
- Si riceve **una frequenza** alla volta, e i dati cifrati non si leggono.
- Resta solo l'ultima posizione di ogni radio, visibile per 7 giorni: niente percorsi.
- Una radio che parla ma non manda la posizione non compare e non vale come contatto.
- Una radio può mandare la posizione da sola: vuol dire che è accesa e in portata, non che l'operatore risponde.
- Alle radio DMR non si può scrivere: l'invio agli operatori dell'evento le salta e lo dice.

**Stato:** provato il 29 dicembre 2026 con una chiavetta RTL2838 (R820T) su un Raspberry Pi 4 e una rete DMR vera.
