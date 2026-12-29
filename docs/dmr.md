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
- **Nomi delle radio**, facoltativi: una riga per radio, `1234 = Squadra A`. Senza, si vede il numero (ID).
- **Ricezione accesa**: la scelta resta anche dopo un riavvio.

Queste impostazioni stanno nell'archivio del Raspberry, non nei file del progetto.

Sulla mappa le radio sono punti come le altre stazioni, su ogni mappa perché arrivano via radio. Sono verde acqua; dopo 10 minuti
senza notizie compare l'età della posizione, dopo un'ora diventano grigie. Si nascondono da **☰ Strati → Radio DMR**.

## Da sapere

- L'ora mostrata è quella di ricezione. Una radio senza GPS agganciato può mandare una posizione vecchia o nessuna.
- Le posizioni fuori dall'Italia e dintorni si scartano: vengono da pacchetti rovinati. Il Motore dice quante.
- Si riceve **una frequenza** alla volta, e i dati cifrati non si leggono.
- Resta solo l'ultima posizione di ogni radio, visibile per 7 giorni: niente percorsi.
- Le radio DMR non sono ancora abbinate agli operatori dell'evento, quindi non contano per gli avvisi di silenzio e non stanno nel registro.

**Stato:** provato il 29 dicembre 2026 con una chiavetta RTL2838 (R820T) su un Raspberry Pi 4 e una rete DMR vera.
