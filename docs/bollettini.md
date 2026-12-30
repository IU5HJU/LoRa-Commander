# Bollettini via radio fra centrale operativa e comando avanzato

**Stato: lo scambio funziona fra due programmi collegati da un finto modem. In radio non è ancora stato provato nulla.** Un computer trasmette solo con il permesso
acceso nella pagina Motore; altrimenti riceve, prepara i pacchetti e li mostra lì. Pensato e provato per **due** postazioni.

Il codice è in `lora_commander/bulletin.py` (formato) e `lora_commander/drivers/bulletin.py` (schede).

**Centrale operativa** e **comando avanzato** hanno lo stesso programma e fanno la stessa cosa: ognuno manda ciò che sa e unisce ciò che riceve. Si sceglie chi è
chi da un menù nella pagina Motore; cambiano solo i nomi mostrati e chi comincia a parlare. Il comando avanzato
può non avere **nient'altro** che la radio dei bollettini. Il formato non dipende dalla radio né dal modem: basta che passi un pacchetto AX.25 (o 200 byte di testo).

## Come si accende

Installazione del comando avanzato passo per passo: [centrale.md](centrale.md) ([PDF](centrale.pdf)).

Dalla pagina **Motore**, *Configurazione della radio dei bollettini*: centrale operativa o comando avanzato, nominativo, chiave, modem, scheda audio, PTT e il permesso di trasmettere.
La scelta sta in `bollettini.json`, leggibile solo dal proprio utente, e vale più del `config.json`. Il modem è il servizio
[lora-commander-modem](../config/lora-commander-modem.service), che riparte da solo a ogni salvataggio. Senza il permesso di trasmettere Dire Wolf non riceve
né l'uscita audio né il PTT. Scheda audio, porte e nominativi delle altre radio non si possono scegliere.

Finché dalla pagina non si salva niente vale una scheda del `config.json`, da una parte `bridge` e dall'altra `central`, con la **stessa chiave**:

```json
{"id": "ponte", "name": "Bollettini", "driver": "bulletin",
 "options": {"role": "bridge", "callsign": "N0CALL-10", "key": "almeno 16 caratteri a caso", "port": 8021, "speed": 9600, "tx": false}}
```

| Opzione | Significato |
|---|---|
| `role` | `bridge` = centrale operativa, `central` = comando avanzato |
| `callsign`, `key` | nominativo e chiave della firma |
| `host`, `port` | il modem: Dire Wolf o un TNC con KISS su TCP. Di base `127.0.0.1` e `8021` |
| `speed` | velocità del modem in bit/s (di base 1200): serve a calcolare quanto dura una trasmissione, non regola il modem |
| `burst` | durata massima di una trasmissione in Tempo Reale, in secondi (di base 30) |
| `tx` | `true` per trasmettere. Senza, la centrale operativa è in prova e il comando avanzato non chiede i pacchetti persi |

## Che cosa parte

| Voce | Che cosa contiene |
|---|---|
| Evento | nome, operatori, apparati seguiti, idrometri scelti |
| Operatori | posizione e ultimo contatto di ogni apparato, da qualunque rete della centrale operativa; anche senza posizione |
| Radio DMR | ID, nome, gruppo, posizione e ultimo contatto delle radio sentite nelle ultime 24 ore, e quelle dell'evento mai sentite. **Mai la frequenza** |
| Messaggi | quelli degli operatori, scritti o ricevuti, ultime 12 ore, al massimo 40 |
| Punti | quelli messi a mano sulla mappa della centrale operativa, e quali sono stati tolti |
| Strade | gli avvisi delle ultime 3 ore, con il loro testo |
| Fiumi e soglie | tutti gli idrometri della Toscana |
| Meteo | le misure delle stazioni sentite nelle ultime 3 ore |
| Vulcani, terremoti | l'ultimo avviso di ogni vulcano; i terremoti da M 2,5 dell'ultimo giorno |
| Altre stazioni | quelle che non sono operatori, ultima ora, al massimo 150. **Di base spenta**: sono molte |

- Ogni voce ha una **spunta** nella pagina Motore, *Che cosa manda questo computer*, con quanto spazio e quanto tempo occupa.
- Nomi e posizioni degli idrometri sono già nel programma: un comando avanzato che non ha mai visto Internet li conosce.
- Un invio normale non occupa più di metà dei 15 minuti: ciò che non ci sta parte con il successivo.
- **I messaggi partono in chiaro**, come sono già passati sulle loro reti.

## Quando si trasmette

- **Normale**: ogni 15 minuti, e **subito** (controllo ogni 5 secondi) quando un fiume supera una soglia o un punto sulla mappa viene messo, cambiato o tolto.
- **A turno**: finita la trasmissione dell'altro, chi non parla da più di 7 minuti e mezzo risponde con il suo bollettino. Comincia la centrale operativa. Mentre l'altro
  parla si aspetta; se l'altro tace, si va avanti da soli.
- **Tempo Reale**, casella nella pagina Motore, una per computer: una trasmissione piena dietro l'altra.
  1. Prima le soglie appena superate, poi gli operatori che si sono mossi, poi i fiumi e i terremoti nuovi.
  2. Lo spazio che resta si riempie a rotazione con ciò che non si manda da più tempo: chi si collega adesso, o ha perso dei pacchetti, riceve tutto senza chiedere.
  3. Le soglie superate tornano circa ogni minuto.
  4. Se l'altro si è sentito negli ultimi 10 minuti, dopo ogni trasmissione gli si lascia il turno. Se tace, solo una breve pausa ogni dieci.

Tempo Reale **tiene occupata la frequenza quasi sempre**: chi altro la usa passa solo nelle pause.

## Lo scambio e i doppioni

Il codice è in `lora_commander/bridge_data.py` (`_news`, `told`) e `hub.py` (`merge_points`).

| Dato | Quando è lo stesso | Quale vale |
|---|---|---|
| Operatori, radio DMR, altre stazioni | stesso apparato | la posizione più recente |
| Messaggi | stesso mittente, destinatario e testo (senza accenti), entro 5 minuti | uno solo, con tutte le strade |
| Fiumi, meteo | stessa stazione | la misura più recente |
| Terremoti, vulcani, strade | stesso evento, luogo e ora vicini | uno solo, con tutte le fonti |
| Punti | stesso numero, dato a caso quando il punto nasce e uguale dappertutto | l'ultima modifica |

- **Non si rimanda** ciò che è arrivato con i bollettini, né ciò che l'altro ha già detto uguale o più recente. Due eccezioni:
  - gli operatori e le radio dell'evento si dicono sempre, con l'ultimo contatto: così un silenzio per tutti e due si riconosce;
  - punti e messaggi tornano se l'altro ha perso l'archivio: vedi il riassunto.
- **L'evento** ha un numero e un'ora di apertura. Quando una persona dice che i due eventi sono lo stesso, il programma se lo ricorda e i punti diventano comuni.
  Basta farlo da una parte; se si fa da tutte e due va bene lo stesso.
- **Chi è stato tolto** si riconosce perché manca da un elenco arrivato intero. Si propone, non si toglie da solo; «Lascia così» si ricorda.
- **Orologi diversi di più di 3 minuti**: i punti non si uniscono, perché «l'ultima modifica» non vuol dire più niente. Le età («sentito 5 minuti fa») si contano
  dall'ora di chi riceve, così un operatore che tace non sembra presente. Un pacchetto rimandato in ritardo resta vecchio: conta la differenza fra gli orologi, non il ritardo.

## Il riassunto: si rimanda solo ciò che manca

In fondo a ogni bollettino c'è **un pacchetto solo** (`H`) che dice due cose. Il codice è in `bulletin.py` (`Central.summary`, `Bridge.heard`, `Bridge.tell`).

1. **«Ho ricevuto questi, fino a quest'ora».** L'altro lo confronta con ciò che ha mandato e rimanda subito solo il resto. Così si scoprono anche i bollettini persi per intero.
2. **«Questi fiumi non sono cambiati, la misura è di 12 minuti fa».** Con l'impronta dei dati: chi riceve aggiorna l'ora solo se i suoi sono proprio quelli.

| Che cosa succede | Che cosa parte |
|---|---|
| Tutto a posto | solo le novità, gli operatori, le radio dell'evento e il riassunto |
| Un pacchetto o un bollettino perso | solo le voci che c'erano dentro |
| Il comando avanzato ha una scheda SD nuova | tutto, appena si fa sentire: ogni archivio ha una sigla a caso, e la sua è cambiata |
| Ha ripristinato una copia più vecchia | ciò che è arrivato dopo quella copia |
| Riparte chi manda | solo le novità: ciò che è stato confermato è in archivio |
| L'altro tace da 40 minuti, o non ha il permesso di trasmettere | tutto, ogni ora |

- Prima di rispondere si chiedono i pacchetti persi: così il riassunto è giusto. Le soglie superate non aspettano.
- Ogni cosa si ridice comunque ogni 12 ore. Le radio DMR ferme che non sono dell'evento, ogni mezz'ora.
- **Con disturbo** (qualcosa si è perso nell'ultima ora) operatori, radio dell'evento e riassunto partono due volte nello stesso bollettino.
- **Appena acceso**, finché l'altro non si sente, si richiama dopo 2, 4 e 8 minuti invece di aspettarne 15.
- In Tempo Reale il riassunto parte ogni 5 minuti.
- Un programma più vecchio lo ignora, e non mandandolo riceve tutto ogni ora come prima.

## Che cosa si fa con ciò che arriva

- Vale per tutti e due i computer. Un dato arrivato vale solo se è **più recente** di quello che c'è già, e la pagina dice «dalla centrale operativa» o «dal comando avanzato».
- L'**allarme dei fiumi suona** anche senza Internet. Se il comando avanzato non ha mai ricevuto le soglie, vale lo stato detto dalla centrale operativa.
- Senza Internet, un operatore di cui l'altra postazione parla si segue da lì: se tace lui diventa allarme, se tace lei da 40 minuti torna «non verificabile».
- L'**evento dell'altra postazione** si apre anche qui con un tocco, con operatori, apparati e idrometri. Se poi là si aggiunge o si toglie qualcuno, la pagina lo dice e
  si fa anche qui con un altro tocco. Non succede mai da solo.
- I **punti** dell'altra postazione si vedono subito; diventano modificabili quando l'evento è lo stesso.
- I dati dei bollettini si vedono **anche sulle mappe Zona e Quadrati**, che non hanno bisogno di Internet, e dicono da dove vengono.
- Gli avvisi di meteo e terremoti suonano anche per i dati arrivati così. Se il computer non ha una sua posizione, la distanza del terremoto si conta
  dall'operatore più vicino.
- L'**ora dell'altra postazione** serve a controllare l'orologio: un computer rimasto spento, senza Internet, può ripartire con l'ora sbagliata.
- Dopo un riavvio si ritrova tutto quello che era arrivato.

## Le fonti dei dati, con la spunta

Pulsante **Strati**, *Fonti dei dati…*: per ogni fonte (ogni scheda, Centro Funzionale, INGV, bollettini) una spunta per ogni strato che può riempire.
Esempi:

- solo bollettini: niente da toccare, le altre fonti non ci sono;
- bollettini e APRS 144.800: si lasciano accese tutte e due, e ogni dato arriva dalla più recente;
- una rete dà posizioni sbagliate: si toglie la spunta *Stazioni e operatori* solo a quella.

Le spunte valgono per tutte le postazioni e cambiano **solo ciò che si vede**. Contatti degli operatori, messaggi e avvisi usano sempre tutte le fonti: una spunta
tolta per sbaglio non spegne un allarme. Finché una fonte è spenta, sulla mappa c'è scritto quale.

## Le regole

- **Testo leggibile da tutti**, nessuna cifratura. La firma dice chi ha scritto, non nasconde nulla.
- **Ogni pacchetto vale da solo.** Uno perso toglie solo le voci scritte lì; quelle vecchie restano, con la loro ora.
- **Vale il dato più recente.** Un vecchio pacchetto registrato e ritrasmesso da qualcuno non cambia nulla.
- **Prima le soglie superate**, che si ripetono in fondo; poi evento, operatori, messaggi, punti, strade, fiumi, meteo, vulcani, terremoti, soglie, altre stazioni.
  Ogni volta solo ciò che è cambiato o che all'altro manca; ogni ora tutto se l'altro non risponde.
- **Si possono chiedere** i pacchetti persi, con il permesso di trasmettere: l'altro rimanda solo quelli, se sono dell'ultima ora.
- **Le radio DMR partono complete**, in chiaro come sono già sulla loro frequenza; la frequenza invece non parte. Chi non le vuole mandare toglie la spunta.
- Con più reti DMR, il numero della rete (`G2`) è quello della centrale operativa: se anche il comando avanzato riceve il DMR, le reti vanno aggiunte nello stesso ordine.

## Il pacchetto

Un pacchetto UI (controllo `03`, PID `F0`), al massimo 200 byte. Comincia con `{{`, il formato libero sperimentale dell'APRS: gli altri programmi APRS lo ignorano.

```
{{1Fu9j91c11 *10 lip1#280+5 1sbr7=62+3 eVWlp68OaC4
```

| Pezzo | Significato |
|---|---|
| `{{1` | bollettino, versione 1 |
| `F` | tipo: `E` evento, `O` operatori, `D` radio DMR, `M` messaggi, `P` punti, `A` strade, `F` fiumi, `S` soglie, `W` meteo, `V` vulcani, `T` terremoti, `N` altre stazioni, `R` richiesta, `H` riassunto |
| `u9j91c` | secondi del bollettino dal 1970, in base 36 |
| `1` `2` | pacchetto 1 di 2 (base 36, al massimo 35) |
| voci | separate da uno spazio |
| ultime 11 lettere | firma |

| Tipo | Voce | Esempio |
|---|---|---|
| Fiumi | prima `*` e l'età in minuti della misura; poi codice, stato, livello in cm, variazione in un'ora, `@` età se diversa | `lip1#280+5` |
| Soglie | codice, prima e seconda soglia in cm | `lip1:180:250` |
| Evento | prima numero, ora di apertura, `+` aperto o `-` chiuso, nome; poi `=` operatore con i suoi apparati, `+` idrometro | `2/u9j69c+_Piena =N0CALL:N0CALL-9 +lip1` |
| Operatori, altre stazioni | nominativo, posizione compressa come nell'APRS, secondi trascorsi, `-` di quanto è più vecchia la posizione. `!!!!!!!!` = posizione sconosciuta | `N0CALL-9/5L!!<*e7300-60` |
| Radio DMR | come nell'evento, posizione, secondi trascorsi o `?` se mai sentita, nome e gruppo | `DMR9001/5L!!<*e7300_Alfa\|GRUPPO_1` |
| Messaggi | ora, mittente, destinatario, testo | `u9j69c/N0CALL-9>N1CALL\|Tutto_bene` |
| Punti | evento e numero, posizione, tipo, ora, nome e nota; `-` se tolto | `2.7/5L!!<*e7xu9j69c_Ponte\|chiuso` |
| Strade | ora e testo del messaggio, che il comando avanzato legge con le stesse regole | `u9j69c_A1_Firenze-Roma:_code` |
| Meteo | stazione, posizione, secondi trascorsi, misure in decimi, luogo. `t` temperatura, `h` umidità, `r` `R` pioggia, `w` `g` `d` vento, raffica, direzione, `p` `q` pressione | `N0CALL-3/5L!!<*e7300t125h860` |
| Vulcani | ora, posizione, colore (`g` `y` `o` `r`), tipo (`a` aviazione, `c` Protezione Civile, `n` non detto), nome | `u9j69c/5L!!<*e7oa_Stromboli` |
| Terremoti | ora (secondi dal 1970, base 36), posizione, magnitudo, `p` profondità in km, `x` esercitazione, `?` ora non detta, luogo | `u9j69c/5L!!<*e73.4p10_2_km_N_Citta` |
| Riassunto | sigla dell'archivio e ora dell'ultimo bollettino ricevuto, `?` se i fiumi non tornano; i bollettini ricevuti con i tipi interi, o i pacchetti arrivati; `=` impronta, età in minuti e, due bit per idrometro, quale età vale | `k3x9/u9j91c u9j91c:EODF124 =a8Kd2:12,22:BZk` |
| Richiesta | tipo, ora del bollettino e numeri dei pacchetti persi | `Fu9j91c24` |

Nei testi gli spazi diventano `_` e gli accenti si perdono; uno troppo lungo finisce con `...`.

Stato dei fiumi: `=` senza soglie, `.` sotto, `!` oltre la prima, `#` oltre la seconda. Codice: per gli idrometri `TOS0…` le sette cifre finali in base 36,
per gli altri `~` e il codice intero.

**La firma** è un HMAC-SHA256 con una chiave condivisa di almeno 16 caratteri, sul testo `NOMINATIVO>pacchetto`, ridotto a 64 bit in base64. Vale quindi solo con il
nominativo di chi ha firmato. La chiave si porta a mano, mai via radio né su GitHub. Chi ha la chiave può firmare: se si perde un apparato, va cambiata su tutti.

## Quanto dura

Con i dati veri del 30/12/2026 (194 idrometri, 6 apparati, 26 misure meteo, 9 strade, 5 punti, 4 terremoti, 2 vulcani): 50 pacchetti, 8,6 KB la prima volta;
negli altri invii solo ciò che è cambiato. Con anche 34 radio DMR e 14 pacchetti di strade: 68 la prima volta, 5 quando l'altro ha già tutto (finto modem). Con le altre stazioni, 65 pacchetti. Durate **calcolate, non misurate in radio**:

| Velocità | Tutto | Primo pacchetto, con le soglie superate |
|---|---|---|
| 9600 | 9 s | meno di 1 s |
| 1200 | 67 s | 2 s |
| 300 | 4,5 min | 6 s |

Le due tabelle che seguono sono di prima che si aggiungessero evento, messaggi, punti, strade, meteo e vulcani: con tutto acceso i tempi si allungano di circa metà.

Media di 60 prove, con pacchetti persi a caso:

| Persi | Fiumi con un solo invio | Con al massimo 3 richieste | Dati sbagliati |
|---|---|---|---|
| 10% | 91% | 100% | 0 |
| 30% | 71% | 96% | 0 |
| 50% | 52% | 81% | 0 |

In Tempo Reale, con 195 idrometri e 10 operatori. **Tempo simulato, non radio**:

| Velocità | Canale occupato | Tutto ricevuto, senza perdite | Tutto ricevuto, 30% perso | Un operatore si muove: il comando avanzato lo sa dopo (tipico) |
|---|---|---|---|---|
| 9600 | 96% | 6 s | 23 s | 6 s |
| 1200 | 98% | 27 s | 80 s | 26 s |
| 300 | 98% | 103 s | 255 s | 50 s |

## Le prove di guasto

Con i programmi veri, ma **tempo e canale radio finti**: attese, trasmissioni sovrapposte, pacchetti persi. 194 idrometri, 9 operatori che si muovono ogni 2 minuti.
Si rifanno con `python3 -m tests.test_bulletin_faults 1200 0.4 4 7` (velocità, perdite, ore, sequenza casuale).

Da quanto è vecchia, al comando avanzato, la posizione di un operatore (senza Tempo Reale, un bollettino ogni 15 minuti):

| Prova | Tipico | Nel 95% dei casi | Massimo | Canale occupato |
|---|---|---|---|---|
| 9600, 1200 o 300, senza perdite | 8-9 min | 15 min | 17 min | 0,3% · 1,7% · 6,2% |
| 1200, 20% perso | 8 min | 15 min | 17 min | 3% |
| 1200, 40% perso | 8-10 min | 15-27 min | 33 min | 4-7% |
| 9600, 40% perso, anche a raffiche di un minuto | 8-17 min | 15-30 min | 32 min | 0,5-0,9% |
| 1200, 20% perso, Tempo Reale | 2 min | 3 min | 4 min | 85% |

In tutte: nessuna misura sbagliata, nessun punto perso alla fine. Provati anche riavvii ripetuti, scheda SD nuova, un'ora e mezza di spegnimento e orologi diversi di 10 minuti.

## Limiti

- Il programma non sa quando il modem ha davvero finito di trasmettere: lo calcola. Se il modem aspetta che la frequenza sia libera, i pacchetti fanno coda e arrivano
  più vecchi. Da misurare in radio, e se serve si abbassa `speed`.

- Un fiume che non cambia prende l'ora nuova dal riassunto solo se la sua età è fra le tre più comuni (il 30/12/2026, 183 idrometri su 194 ne avevano due). Gli altri ogni ora.
- Se si perdono **tutti** i pacchetti di un bollettino, chi lo ha mandato lo scopre al prossimo riassunto dell'altro, di solito entro 15 minuti.
- Il **radar della pioggia** non c'è: è un'immagine, troppo grande per questo canale. Al suo posto restano le misure di pioggia delle stazioni.
- Un testo modificato dall'altra parte torna senza accenti e, se era lungo, accorciato.
- Due punti messi a mano nello stesso posto dalle due parti restano due: se ne toglie uno.
- Con **tre o più** postazioni non è provato: «l'altra postazione» è l'ultima che si è sentita.
- Lo sfondo della mappa va copiato prima ([centrale.md](centrale.md), passo 4).
