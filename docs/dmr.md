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

Nella pagina **Motore**, sezione **Radio DMR**:

- **Frequenza in MHz**: campo libero, da 24 a 1766.
- **Nome del gruppo**: campo libero; all'inizio è «GRUPPO 1». Compare sulla mappa davanti a ogni radio.
- **Ricezione accesa**: la scelta resta anche dopo un riavvio.

Sotto c'è una riga per ogni radio ricevuta. **L'ID si vede sempre.** Si possono aggiungere:

- **Nome**, facoltativo, al massimo 8 caratteri: sulla mappa si legge «GRUPPO 1 · 1234 Alfa».
- **Come sta nell'evento**:
  - **Non nell'evento**, com'è all'inizio: si vede sulla mappa e basta. Il traffico DMR di base è civile, quindi una radio non è legata al
    nominativo di nessuno.
  - **Nell'evento con il suo ID**: la radio conta da sola, come un operatore, con i suoi avvisi di silenzio e le sue righe nel registro.
    Si può anche scrivere `DMR1234` fra gli operatori, nella pagina principale.
  - **È di** un operatore dell'evento, se chi la usa è un radioamatore: si legge «1234 Alfa · N0CALL», e ogni posizione vale come contatto
    di quell'operatore, anche se di lui si segue solo un altro apparato. Un operatore può avere più radio. L'abbinamento resta negli
    eventi successivi.

**Aggiungi radio** serve a prepararne una non ancora ricevuta.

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
