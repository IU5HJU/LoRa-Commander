# LoRa-Commander

Programma per Raspberry Pi che riunisce in un solo posto più schede LoRa con firmware diversi
(MeshCom, VoLoRa, LoRa APRS e altri), collegate via USB, rete, Bluetooth o Wi-Fi, insieme ad APRS a 144.800 e radio DMR.

**Stato, al 2 gennaio 2027:** in servizio su un Raspberry Pi 4.

| Collegamento | Provato |
|---|---|
| MeshCom in Wi-Fi | sì, con una scheda vera |
| MeshCom via Bluetooth | solo contro un nodo finto |
| APRS a 144.800 con una radio | sì, in ricezione e in trasmissione |
| APRS da Internet | sì, sola ricezione |
| Radio DMR con chiavetta SDR | sì, sola ricezione |
| METAR via radio con chiavetta SDR | si sentono gli aerei e una stazione a terra; nessun METAR ricevuto finora |
| Navi (AIS) con chiavetta SDR | sì, a richiesta: navi fino a 102 km ([docs/ais.md](docs/ais.md)) |
| LoRa APRS a 433 MHz | solo con una scheda finta |
| Bollettini via radio | solo fra due programmi, non ancora in radio |
| VoLoRa | il driver non c'è ancora |

## Provarlo

Serve Python 3.9 o successivo; nessuna libreria da installare (solo il Bluetooth ne chiede una) e nessuna
connessione a Internet.

```
git clone https://github.com/IU5HJU/LoRa-Commander.git
cd LoRa-Commander
python3 -m lora_commander
```

Poi si apre <http://127.0.0.1:8080>: utente **`lora`**, password **`commander`**. Senza `--config` partono
tre schede simulate.

| Opzione | A cosa serve |
|---|---|
| `--config config.json` | elenco delle schede (vedi `config.example.json`) |
| `--host 0.0.0.0` | rende la pagina raggiungibile dal telefono nella rete di casa |
| `--port 8080` | porta della pagina |
| `--db lora-commander.db` | file con lo storico dei messaggi |
| `--scan-bt` | elenca i nodi MeshCom vicini via Bluetooth ed esce |
| `--map zona.pmtiles` | mappa di zona senza Internet, `.pmtiles` o `.mbtiles` (di base `mappa.pmtiles`, se c'è) |

La password di fabbrica è scritta qui, quindi la conoscono tutti: si cambia in `config.json` con
`"web": {"user": "...", "password": "..."}`. La pagina è in HTTP, non cifrata: chi ascolta la rete può
leggere la password. Usarla solo nella rete di casa, non esporla su Internet.

Con `"web": {"login": false}` la pagina non chiede la password: chiunque sia nella rete può leggere e inviare
messaggi, quindi far trasmettere le schede vere. Adatto alle prove con schede simulate.

## Le due pagine

- **Pagina principale** (`/`), per l'operatore: mappa, evento, messaggi e fiumi da seguire. Terremoti, vulcani e strade sono sulla mappa; in
  elenco solo quelli ricevuti via radio senza una posizione. Del resto dice solo i problemi: INGV non raggiungibile, una scheda non collegata, la copia su chiavetta in errore, le stazioni meteo in giallo o rosso.
- **Motore** (`/motore`), dal pulsante in alto a destra: schede, chiavetta, orologio, fonti Internet, ultima misura meteo di ogni stazione,
  terremoti, vulcani, strade e stazioni ascoltate, con ricerca e scelta fra radio e Internet. **In mappa** porta al punto sulla pagina principale.
  **Taratura e debug** mostra con barre colorate il livello audio della radio APRS, le porte seriali e il CAT con Hamlib: [docs/aprs.md](docs/aprs.md).

Gli avvisi con suono funzionano solo nella pagina principale: durante un evento va lasciata aperta quella.

## Filtri di ricezione

Come nell'app MeshCom, sopra i messaggi c'è una scheda per **Tutto**, **Diretti**, **A tutti** e per ogni gruppo. Con il
pulsante **Filtri** si sceglie che cosa ricevere: messaggi a tutti, diretti a me, diretti fra altre stazioni, gruppi. Se si
scelgono dei gruppi si vedono solo quelli; se non se ne sceglie nessuno si vedono tutti, come nel nodo MeshCom.

- Aprendo la scheda di un gruppo il destinatario si compila da solo con quel gruppo; uscendone si svuota, cioè «A tutti».
  Un destinatario scritto a mano non viene cambiato: conviene sempre guardarlo prima di inviare.
- All'inizio non si nasconde nulla; la scelta vale per il solo browser in cui si fa.
- I filtri cambiano solo ciò che si vede: tutto resta in archivio, e meteo e posizioni si usano comunque. Una riga dice
  quanti messaggi sono nascosti. Quelli inviati da qui si vedono sempre.
  I filtri cercano negli ultimi 5000 messaggi.
- In Wi-Fi la scheda passa al programma tutti i messaggi. In Bluetooth passa solo quelli ammessi dai gruppi impostati
  nella scheda stessa (`--setgrc`, `--nomsgall`).

**Un messaggio, più strade.** Lo stesso messaggio può arrivare via radio e da Internet, o da due reti. Si vede **una volta sola**, con tutte
le provenienze, per esempio «APRS 144.800 + APRS da Internet»; per rispondere si usa quella via radio. Uno nostro che torna indietro dice
«risentito da…». Vale se mittente, destinatario e testo sono uguali, entro 5 minuti (10 per i nostri). Se qualcuno scrive due volte la stessa
cosa per la stessa strada, i messaggi restano due. Le copie restano in archivio.

**Messaggi tecnici.** I ripetitori APRS mandano di continuo la descrizione della loro telemetria (`PARM.`, `UNIT.`, `EQNS.`, `BITS.`): nell'elenco
non si vede, ma resta in archivio. Un messaggio diretto a noi si vede sempre, qualunque cosa contenga.

Toccando un messaggio ricevuto si risponde a chi l'ha scritto. Dalla scheda **Diretti** non si può inviare senza
destinatario, per non scrivere a tutti per sbaglio.

## Evento di protezione civile

Nel riquadro **Evento** si scrivono il nome (per esempio «Alluvione Empoli») e i nominativi degli operatori in campo. Finché
l'evento è aperto, la scheda **Evento** mostra solo:

- i messaggi degli operatori, a chiunque siano diretti, e quelli inviati da qui;
- i messaggi **diretti a noi**, da chiunque arrivino. Se chi scrive non è nell'evento, sotto il messaggio si sceglie
  **Aggiungi all'evento** o **Blocca**; il numero sulla scheda dice quanti nominativi aspettano una decisione.

Anche la **mappa** segue la scheda: in **Evento** ci sono solo gli operatori e la nostra stazione;
nelle altre schede ci sono tutti. Le etichette del meteo restano, si tolgono con il pulsante **Meteo**.

| In mappa | Significato |
|---|---|
| Verde | operatore sentito di recente |
| Giallo con ⚠ | **preallarme**: non si sente da oltre 45 minuti |
| Rosso con ⚠ | **allarme**: non si sente da oltre 75 minuti |
| Viola con ? | **non verificabile**: manca Internet e si sentiva solo da lì. Non è un allarme, ma va chiamato via radio |
| Grigio | un suo apparato che non si sente, mentre un altro sì |

MeshCom di fabbrica manda la posizione ogni 30 minuti: a 45 ne è mancata una, a 75 due di fila. Se gli apparati in campo trasmettono più
spesso si possono abbassare, ma mai sotto il loro intervallo: anche chi sta bene diventerebbe giallo.

Preallarme e allarme hanno anche un avviso sulla mappa, in ogni scheda. I minuti si scrivono in **⚙ Impostazioni**, in alto a destra:
valgono per tutte le postazioni e restano dopo un riavvio; se un evento è aperto, il cambio finisce nel registro. Chi non si è
mai sentito risulta «in attesa del primo contatto»: il suo tempo parte da quando lo si aggiunge o si
riapre l'evento. Anche per chi si era già sentito, il silenzio di prima che lo si aggiungesse non conta: ha gli stessi minuti di tempo
per farsi sentire. Aggiungerlo di nuovo, o cambiare il suo apparato, fa ripartire il conto; ma cambiare apparato a chi è già in preallarme
o in allarme non lo scusa.

In Impostazioni c'è anche la spunta **«Avvisa con suono e riquadro»**, spenta di base, per l'allarme rosso. Vale solo per il browser in
cui la si mette. Suona una volta per ogni operatore che va in allarme; il riquadro resta fino a «Ho visto» o finché l'operatore non
torna a sentirsi, e se poi tace di nuovo avvisa ancora. La pagina deve restare aperta, con il volume alzato.

**Quale apparato seguire.** Un nominativo vale per tutti i suoi apparati, ma un nodo fisso a casa trasmette sempre e nasconderebbe il
silenzio di chi è in campo. Con il menu sotto l'operatore, o scrivendo per esempio `N0CALL-9`, mappa, avviso di silenzio e
posizioni nel registro seguono **solo quell'apparato** (anche più d'uno: `N0CALL-9 N0CALL-7`). I messaggi si vedono comunque da
tutti, ma quelli scritti da un altro apparato non contano come contatto. L'avviso vale così anche per un proprio apparato in campo.
Una **stazione meteo APRS** trasmette anche se l'operatore non c'è: la sua posizione e le sue misure non valgono come contatto, a meno di sceglierla nel menu.

Accanto al nome c'è l'ultimo contatto (messaggio, posizione, misura o conferma di consegna) e, se è più vecchia, l'età della posizione. **Un nodo
MeshCom di fabbrica manda la posizione ogni 30 minuti**: per questo il preallarme parte da 45.
Per accorgersi prima di un silenzio conviene accorciare quell'intervallo sugli apparati in campo, per esempio `--postime 600` (10 minuti; il minimo è 300).

Anche la **conferma di consegna** di un nostro messaggio diretto vale come contatto: la manda l'apparato del destinatario, quindi è acceso e
raggiungibile. Non dice però che l'operatore abbia letto.

**Scrivere a tutti gli operatori.** MeshCom non ha un invio riservato a un elenco di nominativi: un gruppo lo legge chiunque l'abbia
impostato, e nessuno conferma. Il programma manda invece un **messaggio diretto a ognuno**, e ogni destinatario conferma.

- La spunta **«Scrivi solo agli operatori dell'evento»** si accende da sola quando c'è un evento aperto e a ogni caricamento della pagina.
  Finché c'è, si scrive soltanto a loro: a tutti o a uno scelto dal menu. Toccando il messaggio di un operatore si risponde a lui.
- Senza spunta torna il campo libero. Se il destinatario manca, il programma **chiede conferma** prima di scrivere a tutta la rete.
- **La rete la sceglie il programma**, per ognuno: quella dove si sente **via radio** l'apparato scelto nell'evento; se non se n'è scelto uno, quella
  dell'ultimo apparato sentito. Così chi è in MeshCom e chi è in APRS ricevono lo stesso messaggio con un solo **Invia**.
- Sotto il campo si legge, prima di inviare, chi lo riceve e per quale rete, e in rosso chi non è raggiungibile, chi tace da troppo o se si scrive
  a un apparato diverso da quello scelto. **Modifica elenco** serve a escludere qualcuno o a cambiare apparato e rete. Il numero deve essere
  giusto: `N0CALL-11` non riceve un messaggio per `N0CALL`. Chi non si è mai sentito via radio resta fuori, se non si scrive il suo apparato.
  Le stazioni meteo APRS non ricevono messaggi: non si propongono, a meno di sceglierle nell'evento.
- Il testo deve stare in tutte le reti dei destinatari: con qualcuno in APRS il massimo è **67 caratteri per tutti** (accenti e simboli valgono di più).
- I messaggi partono **uno alla volta su ogni rete**, per non intasare il canale: il successivo alla conferma, o dopo 20 secondi, e con al massimo
  tre ancora in attesa. Le schede lavorano insieme, e un guasto ferma solo la sua. **Ferma** blocca quelli non partiti. Si può fare un solo invio agli
  operatori alla volta; i messaggi singoli restano possibili.
- **Rispondendo** a un messaggio si usa la rete da cui è arrivato. Se era arrivato da Internet, quella proposta.
- Nella pagina è un messaggio solo, con l'esito di ognuno. **Ritenta chi manca** riscrive a chi non l'ha ricevuto, dopo che la scheda ha
  finito le sue ripetizioni (circa 3 minuti). Chi si sente anche su un'altra rete si ritenta di là, se non si sceglie diversamente: non parte mai da solo.
- Se il programma si riavvia, la fila non riprende da sola. Si ferma anche se l'evento viene chiuso.
- **Diretto non vuol dire riservato**: viaggia in chiaro, chi ascolta la frequenza può leggerlo.
- Il registro contiene ogni messaggio, con il suo esito, e l'operazione.

**Punti sulla mappa.** Con **Aggiungi un punto** si tocca la mappa e si scrivono tipo, nome e nota: sala radio, centro operativo, area di
attesa, strada o ponte chiuso, allagamento, argine da sorvegliare, pericolo, altro. Stanno sul Raspberry: si vedono **anche senza
Internet**, su ogni sfondo e da tutte le postazioni. La matita li modifica, li sposta o li toglie. Quando l'evento si chiude spariscono
dalla mappa, ma restano nel registro, anche quelli tolti, con gli orari.

**Scarica registro** crea un file Excel (`.xlsx`, si apre anche con LibreOffice), a evento aperto o chiuso, con i fogli:
riassunto, operatori (ultimo messaggio e ultima posizione), messaggi con orario ed esito, posizioni ricevute durante
l'evento, terremoti e vulcani ricevuti via radio (con orario, provenienza e testo), operazioni (chi è stato aggiunto, bloccato o tolto, e quando), punti messi sulla mappa, **chilometri** di ogni apparato giorno per giorno e **tracce** punto per punto, con soste e velocità media. Comprende anche chi è stato tolto e i diretti a noi
di chi è stato bloccato. Una stazione ferma è registrata al massimo ogni 10 minuti.
Nel registro di una giornata il foglio Operatori mostra l'elenco **com'era quel giorno**, con gli apparati seguiti allora; chi è stato tolto quel giorno c'è, con l'orario. Il file contiene nominativi, testi e
posizioni: va trattato come riservato.

I chilometri sono la somma delle linee rette fra le posizioni ricevute, dall'apertura dell'evento: la strada vera è più lunga. Quelli fatti dopo più di mezz'ora
senza posizioni sono contati, ma segnati a parte. Per le radio DMR ci sono anche i chilometri in auto e a piedi e i minuti ferma, giorno per giorno, e il movimento
di ogni punto, con le regole della mappa: sono una stima. A un operatore con più apparati si dà il valore più alto, non la somma: spesso viaggiano insieme.

Regole:

- L'evento è sul Raspberry ed è **uguale per tutte le postazioni**: quando uno lo apre, le altre passano alla scheda
  Evento. Se ne può aprire uno alla volta; chiuso, si può riaprire con i suoi operatori.
- Il nominativo vale per tutti gli apparati, se non se ne sceglie uno: `N0CALL` comprende `N0CALL-7` e `N0CALL-11`.
- Si vedono anche i messaggi delle 24 ore prima dell'apertura, perché spesso si apre a cose iniziate.
- Chi è bloccato sparisce solo dalla scheda Evento. Nulla si cancella: il resto si trova in **Tutto**, e una riga dice
  quanti messaggi sono fuori dall'evento.
- Il nominativo che arriva via radio non è verificato: chiunque può trasmettere con un nominativo altrui.

## Quando manca Internet

Il programma controlla ogni minuto se c'è Internet. Se manca, in alto compare **un solo avviso viola**: da quando, a che ora sono fermi i fiumi e
quali operatori non si possono più verificare.

- **Operatori.** Chi si sentiva solo da Internet diventa viola, «non verificabile», e **non passa mai ad allarme da solo**: siamo noi a non
  sentirlo più. Chi si sentiva via radio segue le regole di sempre, preallarme e allarme. Basta risentirlo via radio e torna verde.
- **Quando Internet torna**, chi è viola ha il tempo del preallarme per farsi risentire; dopo valgono le regole di sempre.
- **Fiumi, terremoti e vulcani** restano gli ultimi scaricati, con la loro età, anche dopo un riavvio. Con un evento aperto i fiumi si
  aggiornano anche se nessuno guarda la pagina. I nuovi superamenti di soglia però non si possono sapere.
- **La mappa Internet** passa da sola allo sfondo di zona, e torna a OpenStreetMap quando può.
- Se è fermo solo APRS-IS, l'avviso lo dice e gli operatori seguono le stesse regole.

**Bollettini via radio**: centrale operativa e comando avanzato, due computer con lo stesso programma, si scambiano evento, operatori, messaggi, punti, fiumi, meteo, strade,
terremoti e vulcani, ogni 15 minuti o in Tempo Reale, senza doppioni. A uno dei due può bastare la radio dei bollettini. L'allarme dei fiumi torna a suonare. Provato fra due programmi, **non ancora in radio**: vedi [docs/bollettini.md](docs/bollettini.md); per installare il comando avanzato, [docs/centrale.md](docs/centrale.md) ([PDF](docs/centrale.pdf)).

## L'orologio

Il Raspberry non ha una pila: senza Internet, dopo uno spegnimento, riparte con un'ora vecchia, e con lei tutti gli orari di
messaggi ed eventi. Se l'ora non è sincronizzata compare un avviso in alto:

- **giallo**: non è sincronizzata, ma coincide con quella del dispositivo che si sta usando e, se si conosce, della rete;
- **rosso**: è sbagliata di oltre 3 minuti rispetto al dispositivo o all'ora trasmessa dalla rete MeshCom (servono almeno
  due orari concordi: uno solo potrebbe essere falso o in ritardo).

Il programma avvisa ma non cambia l'ora. Per correggerla a mano, con l'ora UTC (in Italia una in meno, due d'estate):

```
sudo timedatectl set-ntp false
sudo date -u -s "2026-12-28 05:30:00"
```

Quando torna Internet: `sudo timedatectl set-ntp true`. Se all'apertura o alla chiusura di un evento l'ora non è
sincronizzata, lo dice anche il registro. Gli orari del registro sono quelli italiani; per un altro fuso si aggiunge
`"timezone": "Europe/Vienna"` in `config.json`.

## APRS da Internet

Con Dire Wolf si ricevono stazioni, meteo e messaggi APRS della Toscana e dintorni **senza radio**. Nel `config.json` basta il
proprio nominativo: la password di APRS-IS si calcola da sola. Questi dati si vedono solo con la mappa Internet, e non si
trasmette nulla: [docs/aprs.md](docs/aprs.md).

## LoRa APRS

Una scheda LoRa a 433 MHz con il firmware iGate CA2RXU, collegata in Wi-Fi, porta sulla mappa le stazioni LoRa APRS sentite via
radio: [docs/aprs.md](docs/aprs.md#lora-aprs-a-433775-mhz).

## APRS a 144.800 con una radio

Con Dire Wolf e una scheda audio (SCU-17 o simile) le stazioni APRS ricevute compaiono sulla mappa, e a trasmissione accesa si inviano messaggi con ripetitore e conferma:
[docs/aprs.md](docs/aprs.md).

## Radio DMR con una chiavetta SDR

La funzione DMR è nata per mostrare sulla mappa la posizione delle radio DMR radioamatoriali Motorola (e compatibili) e Hytera.
Il campo della frequenza è libero: in caso di emergenza, la funzione può essere usata anche per localizzare sulla mappa le radio di reti civili.
Chi la usa è tenuto a rispettare le norme in vigore e ad avere le autorizzazioni necessarie. L'autore declina ogni responsabilità per l'uso che ne viene fatto.

Con una chiavetta RTL-SDR e dsd-fme si vedono sulla mappa le radio DMR del proprio gruppo che trasmettono la posizione (Motorola e, con una patch, Hytera), anche su più frequenze. Frequenze e nomi dei gruppi
si scrivono nella pagina **Motore**. Solo ricezione, senza voce: istruzioni e limiti in [docs/dmr.md](docs/dmr.md).

La patch di dsd-fme per le radio Hytera e il ricevitore per i segnali deboli si usano anche da soli: [HYTERA_GPS_Decoder](https://github.com/IU5HJU/HYTERA_GPS_Decoder).

## La mappa

Il pulsante **Strati** sceglie che cosa si vede: punti dell'evento, meteo, vento, terremoti, vulcani, strade e, sulla mappa Internet, pioggia e temperatura.

La mappa resta sempre visibile: di fianco su schermo largo, in alto sul telefono. Lo sfondo **Zona** usa il
file della mappa che sta sul Pi e non richiede Internet; senza file, o fuori zona, disegna i quadrati dei locatori.
**Fonti dei dati**: dal pulsante Strati si sceglie con una spunta quale fonte riempie ogni strato. Cambia solo ciò che si vede: contatti e avvisi usano sempre tutto.

**Zona e Quadrati mostrano solo ciò che arriva via radio** (anche con i bollettini), ed è scritto sui pulsanti: lo sfondo di OpenStreetMap e i dati della
rete, anche quelli degli operatori dell'evento, stanno solo sulla mappa **Internet**. Se la posizione più recente di un operatore è
quella da Internet, un avviso sulla mappa lo dice. Con il gateway del nodo MeshCom acceso, anche ciò che il nodo riceve dal server
MeshCom è segnato «(Internet)» (con il nodo collegato via Bluetooth non si può distinguere). Come preparare il file: [docs/mappa.md](docs/mappa.md).

### Tracce dei mezzi

Con **Strati → Tracce dei mezzi** si vede la strada fatta da chi si muove: una linea con un pallino per ogni posizione, che sfuma con il
tempo. L'idea viene dalla mappa del reflector di VoLoRa. Si sceglie quanto indietro guardare: 15 minuti, 1 ora, 6 ore, 24 ore, 7 giorni.

- Ogni traccia ha il suo **colore** e un cartellino con il nome. Il colore lo sceglie il programma: più due mezzi passano vicini, più i colori sono
  diversi. Sono dieci, quindi si ripetono fra mezzi lontani. Sono uguali su tutte le postazioni e cambiano solo se due mezzi vicini si confondono.
- Toccando il cartellino, un pallino o il simbolo la traccia si ingrossa e viene sopra alle altre. Accanto si apre un piccolo riquadro.
- Per un **pallino** il riquadro dice chi era (nominativo o ID) e quando era lì, e per quanto si è fermato. Per il **simbolo** o il cartellino dice
  che cos'è la stazione e perché, i chilometri della traccia, e ha **Segui**:
  la mappa si sposta a ogni sua posizione nuova.
- I punti li tiene il programma, non il browser: si vedono anche aprendo la pagina dopo e da un'altra postazione. Non si cancellano.
- Ha una traccia chi si è allontanato di almeno 250 m. Sotto i 50 m di spostamento non si aggiunge un punto: è l'incertezza del GPS da fermi.
- Linea **tratteggiata**: più di mezz'ora senza posizioni. Fra due punti la linea è sempre dritta: la strada fatta non si conosce.
- Le posizioni impossibili (salti isolati, più di 300 km/h) non si uniscono alla traccia.
- In **Evento** ci sono solo le tracce degli operatori, della nostra stazione e delle radio DMR. Sulle mappe solo radio ci sono solo i punti arrivati via radio;
  quelli da Internet, sulla mappa Internet. Di chi non è nell'evento i punti da Internet si tengono solo in memoria, fino al riavvio.

### Mezzo, a piedi o postazione fissa

Una stazione entra in mappa con il simbolo di sempre. Quando si sa che cos'è, nel simbolo compare un'**auto**, una **persona** o una **casa**; il colore
continua a dire lo stato. Lo decide il programma da come si muove, e lo aggiorna a ogni posizione:

- **Mezzo**: ha superato i 6 km/h. Parcheggiato, resta un mezzo. Conta la linea retta fra le posizioni, meno il possibile errore del GPS.
- **A piedi**: si sposta, ma sempre sotto i 6 km/h, per almeno un quarto d'ora. Chi era su un mezzo passa a piedi dopo mezz'ora a passo d'uomo.
- **Postazione fissa**: almeno un'ora entro 150 metri, senza essersi mai mossa.
- **SSID**: `-9` è sempre un mezzo. `-8` (barca o secondo mezzo) e `-7` (portatile) valgono solo finché il movimento non dice altro. Gli altri non si
  usano: da `-10` in su le reti LoRa non seguono la tabella APRS.
- **Radio DMR**: sono portatili, chi le usa gira in auto e poi scende. Il simbolo dice come si muovono **adesso**: in auto, a piedi (da dieci minuti e 150 metri a
  passo d'uomo) o **ferma** (due barre: si era mossa, ma da dieci minuti è nello stesso posto; in auto o in un edificio non si può sapere). Il riquadro del
  pallino dice anche come ci è arrivata. Un controllo di pochi minuti, o vicino all'auto, si vede solo come ferma; un'auto in coda può sembrare a piedi.
- Una posizione isolata e lontana non cambia il ruolo: si aspetta quella dopo. Con posizioni rare un mezzo lento può sembrare a piedi.
- Si guardano gli ultimi 7 giorni. Le stazioni sentite solo da Internet, fuori dall'evento, dopo un riavvio si analizzano da capo.

## Il meteo

**Via radio, senza Internet.** Sulla mappa ogni stazione che trasmette dati meteo ha un'etichetta, per esempio
`7° · 0 mm · 12 km/h`; toccandola si vedono tutti i valori, da dove vengono e da quanto tempo. I dati arrivano:

- dai **sensori dei nodi** MeshCom (temperatura, umidità, pressione);
- dai **messaggi** che cominciano con `METEO`, come
  `METEO Bientina(Pi) - Temp: 7°C Umid: 91% Pioggia: 0.0mm Vento: 0Km/h Pressione: 1008.13mb`.

Dopo un'ora l'etichetta diventa **grigia**, con l'età del dato; dopo un giorno sparisce. Sono valori scritti da chi li
trasmette: il programma scarta solo quelli impossibili.

**Aeroporti.** Sulla mappa Internet gli aeroporti vicini alle stazioni ricevute hanno un'etichetta con il METAR ufficiale, per esempio
`✈ Firenze · 14° · 62% · 22 km/h · 1010 hPa`; da lontano si accorcia. Si tolgono con il pulsante **Meteo** o da **Fonti dei dati**, e non fanno scattare avvisi.

**Vento.** Il pulsante **Vento** mostra una freccia per ogni stazione che lo misura, sia APRS sia dai messaggi `METEO` e `WX`. La
freccia **punta dove va il vento**; toccandola si legge da dove viene. Un cerchio vuol dire calma, o direzione non trasmessa.

| Freccia | Vento |
|---|---|
| Azzurra | debole, sotto 20 km/h |
| Blu scuro | moderato, da 20 km/h |
| Arancione | forte, da 40 km/h |
| Rossa | molto forte, da 62 km/h |
| Grigia | dato più vecchio di un'ora |

Conta il vento medio, non la raffica. Come tutto il resto, le stazioni ricevute da Internet si vedono solo sulla mappa Internet.

L'etichetta diventa **gialla** o **rossa**, e la stazione compare nella pagina, in «Meteo: situazioni da guardare», quando un valore raggiunge queste soglie:

| | Gialla | Rossa |
|---|---|---|
| Pioggia | 10 mm | 30 mm |
| Pioggia da mezzanotte | 50 mm | 100 mm |
| Vento | 40 km/h | 62 km/h |
| Raffica | 60 km/h | 90 km/h |
| Gelo | 0 °C o meno | -5 °C o meno |

Sono soglie di questo programma (`ALERTS` in `weather.py`), **non** le allerte ufficiali della Protezione Civile. I messaggi
non dicono in quanto tempo è caduta la «Pioggia». Dopo un'ora il dato è vecchio: l'etichetta torna grigia, con il solo
bordo colorato.

Con la spunta **«Avvisa con suono e riquadro»**, in **⚙ Impostazioni**, ogni soglia rossa fa suonare la pagina e apre un
riquadro in alto, che resta finché non si preme «Ho visto» o la situazione finisce. È spenta di base e vale per il solo
browser in cui si mette. La pagina deve restare aperta e, dopo averla ricaricata, va toccata una volta: prima i browser
bloccano il suono.

Un dato va in mappa solo se si conosce la **posizione** della stazione. Altrimenti resta in archivio (30 giorni) e compare
appena la posizione arriva, da qualunque scheda; le posizioni si ricordano per 90 giorni. Se una stazione non manda la posizione, si può scrivere in
`config.json` (latitudine, longitudine):

```
"positions": {"N0CALL-1": [43.71, 10.62]}
```

**Da Internet, solo sulla mappa Internet:** pioggia ora, in 1 ora e in 24 ore, e temperatura, dalla piattaforma
[Radar-DPC](https://dpc-radar.readthedocs.io) della Protezione Civile. La legenda dice di quando sono i dati.
Sono dati informativi, non convalidati, e non sostituiscono i bollettini di allerta.

**Un'immagine troppo vecchia non si disegna:** la pioggia di ore fa sembrerebbe quella di adesso. Spariscono anche i colori della legenda, e al loro posto un avviso
dice da quando i dati sono fermi e se il servizio non è aggiornato.

| Strato | Non si disegna dopo |
|---|---|
| Pioggia ora | 30 minuti |
| Pioggia in 1 ora | 1 ora |
| Pioggia in 24 ore | 2 ore |
| Temperatura | 3 ore |

Il programma ricontrolla ogni due minuti, mentre si guarda la mappa Internet: quando arrivano dati nuovi le immagini tornano da sole. Intanto per la pioggia restano le misure delle stazioni.

**Mappa meteo.** Da **Strati** si sceglie temperatura, umidità o pressione con le isobare: il programma la calcola da solo con le misure dell'ultima ora,
**anche senza Internet**. Sulle mappe solo radio usa solo ciò che arriva via radio.

- Ogni stazione si confronta con le vicine, entro 60 km. Chi è troppo diversa si esclude: spesso è un sensore in casa o non tarato, ma può essere anche una stazione di
  montagna, fredda davvero. La legenda dice quante sono; passandoci sopra con il mouse si leggono quali.
- I METAR pesano di più e non si escludono. Sulla mappa Internet arrivano dalla rete; via radio si ricevono a richiesta con la chiavetta SDR: [docs/metar.md](docs/metar.md).
- **Pressione corretta.** Finché Internet c'è il programma misura, con i METAR, di quanto sbaglia ogni stazione; poi toglie l'errore **anche quando Internet manca**.
  Le etichette mostrano sempre il valore trasmesso. Temperatura e umidità non si correggono. La logica, con un esempio: [docs/metar.md](docs/metar.md#correggere-la-pressione-delle-stazioni).
- Lontano dalle stazioni resta vuota: lì non si sa. La quota non si conosce, quindi la temperatura vale per la pianura.
- È una stima, non una previsione né un dato ufficiale. In **Fonti dei dati** si sceglie quali fonti usare nel calcolo.

Ogni dato dice **da quale rete arriva** (MeshCom, APRS / packet AX.25…). Si leggono i testi che cominciano con `METEO` o `WX` e
i pacchetti meteo APRS. Se la stazione non manda la posizione ma nel testo c'è un locatore (`JN53os`), si usa quello.

## I terremoti

Il pulsante **Terremoti** sulla mappa mostra gli ultimi 3 giorni. Il cerchio cresce con la magnitudo ed è rosso nella prima
ora, arancione nel primo giorno, poi ocra. Toccandolo si vedono luogo, orario, profondità e **tutte le provenienze**.

- **Via radio, su ogni mappa:** i messaggi di qualunque rete che parlano di un terremoto e ne danno la magnitudo, per esempio
  `TERREMOTO M 3.1 - 3 km E Acquasanta Terme (AP) - 28/12/2026 01:35 ora ITA - Prof. 17 km`. L'ordine non conta. Un orario
  senza indicazioni vale come ora italiana.
- **Da Internet, solo sulla mappa Internet:** quelli dell'[INGV](https://terremoti.ingv.it), da magnitudo 2, per l'Italia e
  dintorni (licenza CC BY 4.0), aggiornati ogni due minuti mentre la si guarda.
- Lo stesso terremoto segnalato da più reti o stazioni è uno solo, con l'elenco di chi l'ha segnalato.
- Se il messaggio dà solo il nome del luogo, la posizione si ricava **senza Internet** da un elenco dei comuni italiani e il
  bordo è tratteggiato. Se il luogo non è certo il terremoto non è in mappa: per 24 ore si legge nella pagina principale, poi nel Motore.
- I testi con «esercitazione», «test» o «prova» sono grigi e marcati ESERCITAZIONE.
- Un messaggio radio non è un dato ufficiale: chiunque può trasmetterlo.

Con la spunta **«Avvisa con suono e riquadro»**, in **⚙ Impostazioni**, la pagina avvisa per quelli **ricevuti via
radio, da magnitudo 4 ed entro 150 km** dalla propria stazione, avvenuti nelle ultime 24 ore; suona se il messaggio è arrivato
nell'ultima ora. Funziona con qualunque mappa aperta. È spenta di base e vale per il solo browser in cui la si mette. Non avvisa per
i terremoti senza posizione, né finché la scheda non ha una posizione (trasmessa o in `positions`). Le esercitazioni avvisano, ma
marcate. **Non è un allarme anticipato:** arriva quando qualcuno ha già trasmesso il messaggio.

I comuni vengono da [GeoNames](https://www.geonames.org) (CC BY 4.0); `tools/comuni.py` rifà l'elenco.

## I fiumi

Sulla mappa **Internet**, lo strato **Fiumi** mostra gli idrometri della Toscana (Centro Funzionale della Regione), aggiornati ogni
cinque minuti mentre la si guarda; le misure sono ogni 15 minuti circa.

| Colore | Livello |
|---|---|
| Verde scuro | sotto le soglie |
| Arancione | oltre la soglia 1 |
| Rosso | oltre la soglia 2 |
| Blu grigio | idrometro senza soglie |
| Grigio chiaro | misura più vecchia di due ore |

La freccia dice se il livello è salito o sceso di almeno 3 cm nell'ultima ora. Il livello è misurato dallo zero di ogni idrometro, quindi può essere negativo e non si confronta fra un posto e l'altro.

**Seguire una stazione.** Nell'elenco **Fiumi**, con la mappa Internet, c'è una spunta accanto a ogni stazione, a ogni fiume e a ogni zona di
allerta. Se ne possono scegliere quante si vuole, anche lontane tra loro; la ricerca trova fiume, stazione, zona o provincia. Quando una
stazione spuntata supera una soglia la pagina avvisa con suono e riquadro, una volta per la soglia 1 e una per la 2, con **qualunque
mappa** aperta. L'avviso finisce quando il livello scende 5 cm sotto la soglia. Le
stazioni senza soglie non si possono spuntare. Se i dati si fermano, anche per una sola stazione seguita, una scritta sulla mappa lo dice.

Con un **evento aperto** le stazioni scelte sono dell'evento: tutte le postazioni seguono le stesse, da qualunque si mettano o tolgano le
spunte. Restano dopo un riavvio, e il registro riporta quali sono state aggiunte o tolte e quando. Le scelte fatte prima in un browser non entrano
da sole: la pagina chiede se aggiungerle. **Senza evento** la scelta vale per il solo browser in cui si fa.

Sono dati **non validati** e **non sostituiscono le allerte ufficiali**. Si leggono da una pagina web: se la Regione ne cambia le
colonne, lo strato si ferma e lo dice, senza mostrare numeri sbagliati. Posizioni degli idrometri: Regione Toscana, licenza CC BY-SA.

## Le strade

Il pulsante **Strade** mostra con un rombo gli avvisi sulla percorribilità ricevuti **via radio**, su ogni mappa: rosso strada chiusa, arancione
incidente o code, giallo rallentamenti o lavori. Toccandolo si leggono strada, tratto, direzione, provenienza e testo.

- Si riconoscono messaggi che cominciano con la strada, come `A1 Roma-Napoli: code causa incidente dalle 23:49 tra Ceprano e Pontecorvo dir.
  Napoli.` o `SP12 chiusa per frana a Vernio`. Un messaggio successivo sullo stesso tratto aggiorna l'avviso.
- **La posizione è indicativa:** i messaggi non portano coordinate, quindi si ricava dai comuni nominati (fra due comuni, il punto a metà) e non è
  il punto sulla strada. Se il luogo non è certo l'avviso si legge solo nel Motore.
- **La fine di un problema di solito non viene comunicata:** in mappa un avviso resta 3 ore dopo l'ultimo messaggio, nel Motore 24 ore. L'assenza
  di avvisi non vuol dire che la strada sia libera.
- Non è una fonte ufficiale. Non c'è avviso sonoro, e da Internet non si scarica nulla.

## I vulcani

Il pulsante **Vulcani** mostra un triangolo per vulcano, del colore dell'ultimo avviso: verde, giallo, arancione o rosso.

- **Il colore di un VONA è il codice per l'aviazione** (rischio di cenere in volo), **non l'allerta per la popolazione**
  della Protezione Civile. I due livelli possono essere diversi e restano separati, ognuno con la sua scritta.
- **Via radio, su ogni mappa:** messaggi come `VULCANI: STROMBOLI [ARANCIONE] 21/12/2026 20:22 ora ITA - … - INGV VONA`.
  Restano 30 giorni, o fino a un avviso più recente. Se l'avviso successivo non è stato ricevuto, il colore può essere superato:
  guardare sempre la data.
- **Da Internet, solo sulla mappa Internet:** l'elenco dei
  [comunicati VONA dell'INGV](https://www.ct.ingv.it/index.php/monitoraggio-e-sorveglianza/prodotti-del-monitoraggio/comunicati-vona),
  riletto ogni dieci minuti. È una pagina web, non un servizio per programmi: se cambia, la pagina scrive «INGV non raggiungibile».
- Provenienze, esercitazioni e luoghi sconosciuti funzionano come per i terremoti.

**Altre reti.** Meteo, terremoti, vulcani e strade si riconoscono nel nucleo, quindi valgono per ogni driver, presente e futuro. Il nome della
rete viene dal driver (`network`) e si può cambiare per una scheda in `config.json`, per esempio `"network": "LoRa APRS"`.

## Collegare una scheda MeshCom in Wi-Fi

Pi e scheda devono stare nella stessa rete, meglio se con indirizzi fissi (prenotati sul router).

1. Sulla scheda (console, app o pagina web del nodo), con l'indirizzo del **Pi**:
   ```
   --extudpip 192.168.1.10
   --extudp on
   ```
2. Sul Pi, copiare `config.example.json` in `config.json` e mettere in `host` l'indirizzo della **scheda**.
3. `python3 -m lora_commander --config config.json --host 0.0.0.0`

La scheda resta **In attesa** finché non manda il primo messaggio o la prima posizione. La porta UDP
**1799** del Pi deve essere libera (la usano anche altri programmi per MeshCom) e aperta nel firewall.

Sotto ogni messaggio inviato compare lo stato: ripetuto, arrivato a un gateway, **✓ Consegnato** o
**✗ Nessuna conferma**. La conferma del destinatario c'è solo per i messaggi diretti, non per i gruppi. ✗ non
vuol dire per forza "non ricevuto": può essersi persa solo la conferma. Serve un firmware recente, come il 4.41a;
via Bluetooth lo stato non è ancora mostrato.

I messaggi automatici dell'ora (`{CET}...`) non vengono mostrati.
UDP non ha password: chi è sulla stessa rete può fingersi la scheda.

## Collegare una scheda MeshCom via Bluetooth

Non serve il Wi-Fi: basta che la scheda sia a pochi metri dal Pi. **Il nodo accetta un solo collegamento
Bluetooth:** finché è collegato il Pi, l'app sul telefono resta fuori, e viceversa.

1. Sul Pi, la libreria Bluetooth (non serve l'abbinamento, cioè il pairing):
   ```
   sudo apt install python3-bleak
   ```
2. Sulla scheda, dalla console seriale, impostare un PIN: senza, chiunque sia vicino può collegarsi e
   trasmettere. Se il Bluetooth fosse spento, `--ble on`.
   ```
   --btcode 123456
   ```
3. Chiudere l'app sul telefono e cercare la scheda (compare come `MC-xxxx-NOMINATIVO`):
   ```
   python3 -m lora_commander --scan-bt
   ```
4. In `config.json`, con il nominativo o l'indirizzo Bluetooth in `device`:
   ```
   {"id": "meshcom", "name": "MeshCom di casa", "driver": "meshcom-bt",
    "options": {"device": "N0CALL-1", "pin": 123456}}
   ```

Se la scheda si allontana o si spegne, il Pi riprova da solo. I messaggi arrivati nel frattempo restano nella
memoria del nodo, finché c'è posto, e vengono letti al nuovo collegamento.

## Avvio automatico all'accensione

Il file [config/lora-commander.service](config/lora-commander.service) fa partire il programma con il
Raspberry Pi e lo riavvia se si blocca. Prevede l'utente `pi` e la cartella `/home/pi/LoRa-Commander`: se sono
diversi, cambiarli nel file.

1. Preparare `config.json` (da `config.example.json`), **cambiando la password**: il servizio rende la pagina
   raggiungibile da tutta la rete di casa. Poi renderlo leggibile solo al proprio utente:
   ```
   chmod 600 config.json
   ```
2. Installare e avviare il servizio:
   ```
   sudo cp config/lora-commander.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now lora-commander
   ```

| Comando | A cosa serve |
|---|---|
| `systemctl status lora-commander` | stato |
| `sudo journalctl -u lora-commander -f` | registro in diretta |
| `sudo systemctl restart lora-commander` | riavvia, dopo una modifica a `config.json` |
| `sudo systemctl disable --now lora-commander` | ferma e toglie l'avvio automatico |

Le schede simulate scrivono di continuo nello storico: se si usano solo quelle, conviene tenerlo in memoria
con l'opzione `--db` indicata nel file, per non consumare la scheda SD.

## Copia automatica su chiavetta USB

L'archivio sta sulla SD, che si può guastare. Con questi tre file la copia parte **appena si inserisce una chiavetta** e poi
ogni ora:

```
sudo cp config/lora-commander-copia.{service,timer} /etc/systemd/system/
sudo cp config/99-lora-commander-copia.rules /etc/udev/rules.d/
sudo systemctl daemon-reload
sudo udevadm control --reload
sudo systemctl enable --now lora-commander-copia.timer
```

- **Se la chiavetta manca non si ferma nulla.** Appena la si inserisce si recuperano anche i giorni saltati. Durante un evento la pagina
  avvisa se l'ultima copia ha più di 3 ore.
- La pagina **Motore** dice quando è stata fatta l'ultima copia e se c'è un problema. Quando scrive «ultima copia…
  adesso» la chiavetta si può togliere: fuori dalla copia non è mai in uso.
- Va bene una chiavetta comune (FAT32, exFAT, NTFS, ext4). **Non viene formattata** e i suoi file non si toccano: le copie
  stanno nella cartella `LoRa-Commander-copie`, con le istruzioni per il ripristino. Restano gli ultimi 14 giorni.
- Nella sottocartella `registri` c'è il **registro Excel di ogni evento**, aperto o chiuso, e uno per ogni giornata. I registri
  degli eventi e delle giornate in corso si riscrivono a ogni copia (per aggiungere appunti, salvarli con un altro nome) e non si cancellano mai da soli.
- La prima chiavetta inserita diventa quella delle copie. Le altre si ignorano, così i dati non finiscono sulla chiavetta di
  un ospite; per usarne un'altra basta crearci la cartella `LoRa-Commander-copie`.
- Le copie **non sono cifrate** e contengono nominativi, testi e posizioni: la chiavetta va custodita. `config.json`, che
  contiene la password, non viene copiato.
- Per ripristinare servono il file `.db` più recente **e** la cartella `archivio`: vedi sotto e il `LEGGIMI.txt` sulla chiavetta.
- Per farla subito: `sudo systemctl start lora-commander-copia`. L'esito è in `journalctl -u lora-commander-copia`.

### Eventi che durano settimane o mesi

L'archivio attivo tiene le posizioni degli ultimi **7 giorni**, più messaggi e operazioni di tutto l'evento. Le giornate più vecchie
diventano un file compresso ciascuna (`archivio/evento-…/posizioni-2027-01-15.csv.gz`), sulla SD **e** sulla chiavetta.

- Nessuna posizione si cancella: si tolgono dall'archivio attivo solo dopo aver riletto i due file e averli trovati uguali.
- **Senza chiavetta non si toglie niente**: l'archivio attivo cresce e si alleggerisce alla prima copia riuscita.
- Il registro generale ha tutti i messaggi e, oltre 30.000 posizioni, solo quelle delle giornate più recenti: lo dice nel primo foglio.
  Le altre sono nei **registri di ogni giornata**, dal menu accanto a **Scarica registro** o sulla chiavetta.
- Anche a evento chiuso nulla si cancella da solo. La pagina avvisa se sulla SD resta meno del 10% di spazio.

## Prove

```
python3 -m unittest
```

Il progetto e i prossimi passi sono in [docs/progetto.md](docs/progetto.md).
