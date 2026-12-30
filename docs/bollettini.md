# Bollettini via radio, per una centrale senza Internet

**Stato: ponte e centrale funzionano fra due programmi collegati da un finto modem. In radio non è ancora stato provato nulla.** Il ponte trasmette solo
con il permesso acceso nella pagina Motore; altrimenti prepara i pacchetti e li mostra nella pagina Motore, senza nemmeno collegarsi al modem.

Il codice è in `lora_commander/bulletin.py` (formato) e `lora_commander/drivers/bulletin.py` (schede).

Una **stazione ponte**, dove Internet, antenne e radio funzionano, prepara tutto ciò che sa. Una **centrale**, o un **comando avanzato**, lo riceve via radio:
può non avere **nient'altro** che la radio dei bollettini. Il formato non dipende dalla radio né dal modem: basta che passi un pacchetto AX.25 (o 200 byte di testo).

## Come si accende

Installazione della centrale passo per passo: [centrale.md](centrale.md) ([PDF](centrale.pdf)).

Dalla pagina **Motore**, *Configurazione della radio dei bollettini*: ponte o centrale, nominativo, chiave, modem, scheda audio, PTT e il permesso di trasmettere.
La scelta sta in `bollettini.json`, leggibile solo dal proprio utente, e vale più del `config.json`. Il modem è il servizio
[lora-commander-modem](../config/lora-commander-modem.service), che riparte da solo a ogni salvataggio. Senza il permesso di trasmettere Dire Wolf non riceve
né l'uscita audio né il PTT. Scheda audio, porte e nominativi delle altre radio non si possono scegliere.

Finché dalla pagina non si salva niente vale una scheda del `config.json`, da una parte `bridge` e dall'altra `central`, con la **stessa chiave**:

```json
{"id": "ponte", "name": "Ponte bollettini", "driver": "bulletin",
 "options": {"role": "bridge", "callsign": "N0CALL-10", "key": "almeno 16 caratteri a caso", "port": 8021, "speed": 9600, "tx": false}}
```

| Opzione | Significato |
|---|---|
| `role` | `bridge` = ponte, `central` = centrale |
| `callsign`, `key` | nominativo e chiave della firma |
| `host`, `port` | il modem: Dire Wolf o un TNC con KISS su TCP. Di base `127.0.0.1` e `8021` |
| `speed` | velocità del modem in bit/s (di base 1200): serve a calcolare quanto dura una trasmissione, non regola il modem |
| `burst` | durata massima di una trasmissione in Tempo Reale, in secondi (di base 30) |
| `tx` | `true` per trasmettere. Senza, il ponte è in prova e la centrale non chiede i pacchetti persi |

## Che cosa parte

| Voce | Che cosa contiene |
|---|---|
| Evento | nome, operatori, apparati seguiti, idrometri scelti |
| Operatori | posizione e ultimo contatto di ogni apparato, da qualunque rete del ponte; anche senza posizione |
| Radio DMR | ID, nome, gruppo, posizione e ultimo contatto delle radio sentite nelle ultime 24 ore, e quelle dell'evento mai sentite. **Mai la frequenza** |
| Messaggi | quelli degli operatori, scritti o ricevuti, ultime 12 ore, al massimo 40 |
| Punti | quelli messi a mano sulla mappa del ponte, e quali sono stati tolti |
| Strade | gli avvisi delle ultime 3 ore, con il loro testo |
| Fiumi e soglie | tutti gli idrometri della Toscana |
| Meteo | le misure delle stazioni sentite nelle ultime 3 ore |
| Vulcani, terremoti | l'ultimo avviso di ogni vulcano; i terremoti da M 2,5 dell'ultimo giorno |
| Altre stazioni | quelle che non sono operatori, ultima ora, al massimo 150. **Di base spenta**: sono molte |

- Ogni voce ha una **spunta** nella pagina Motore del ponte, *Che cosa manda il ponte*, con quanto spazio e quanto tempo occupa.
- Nomi e posizioni degli idrometri sono già nel programma: una centrale che non ha mai visto Internet li conosce.
- In un invio normale il ponte non occupa più di metà dei 15 minuti: ciò che non ci sta parte con il successivo.
- **I messaggi partono in chiaro**, come sono già passati sulle loro reti.

## Quando trasmette il ponte

- **Normale**: ogni 15 minuti, e **subito** (controllo ogni 5 secondi) quando un fiume supera una soglia. Il ponte vede le misure nuove quando le pubblica il Centro Funzionale.
- **Tempo Reale**, casella nella pagina Motore: una trasmissione piena dietro l'altra.
  1. Prima le soglie appena superate, poi gli operatori che si sono mossi, poi i fiumi e i terremoti nuovi.
  2. Lo spazio che resta si riempie a rotazione con ciò che non si manda da più tempo: chi si collega adesso, o ha perso dei pacchetti, riceve tutto senza chiedere.
  3. Le soglie superate tornano circa ogni minuto.
  4. Ogni dieci trasmissioni c'è una breve pausa, perché una centrale possa chiedere. Dopo una richiesta la pausa c'è sempre, per 10 minuti.

Tempo Reale **tiene occupata la frequenza quasi sempre**: chi altro la usa passa solo nelle pause.

## Che cosa fa la centrale

- Un dato del ponte vale solo se è **più recente** di quello che c'è già, e la pagina dice «via radio, dal ponte …».
- L'**allarme dei fiumi suona** anche senza Internet. Se la centrale non ha mai ricevuto le soglie, vale lo stato detto dal ponte.
- Un operatore di cui il ponte parla si segue da lì: se tace lui diventa allarme, se tace il ponte da 40 minuti torna «non verificabile».
- L'**evento del ponte** si apre anche qui con un tocco, con operatori, apparati e idrometri. Se poi sul ponte si aggiunge qualcuno, la pagina lo dice e
  si aggiunge con un altro tocco. Non succede mai da solo, e non toglie mai nessuno.
- I **punti del ponte** si vedono sulla mappa ma si cambiano solo sul ponte.
- I dati dei bollettini si vedono **anche sulle mappe Zona e Quadrati**, che non hanno bisogno di Internet, e dicono «dal ponte».
- Gli avvisi di meteo e terremoti suonano anche per i dati del ponte. Se la centrale non ha una sua posizione, la distanza del terremoto si conta
  dall'operatore più vicino.
- L'**ora del ponte** serve a controllare l'orologio: un computer rimasto spento, senza Internet, può ripartire con l'ora sbagliata.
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
  Ogni volta solo ciò che è cambiato, ogni ora tutto.
- **La centrale può chiedere** i pacchetti persi: il ponte rimanda solo quelli, se sono dell'ultima ora.
- **Le radio DMR partono complete**, in chiaro come sono già sulla loro frequenza; la frequenza invece non parte. Chi non le vuole mandare toglie la spunta.
- Con più reti DMR, il numero della rete (`G2`) è quello del ponte: se anche la centrale riceve il DMR, le reti vanno aggiunte nello stesso ordine.

## Il pacchetto

Un pacchetto UI (controllo `03`, PID `F0`), al massimo 200 byte. Comincia con `{{`, il formato libero sperimentale dell'APRS: gli altri programmi APRS lo ignorano.

```
{{1Fu9j91c11 *10 lip1#280+5 1sbr7=62+3 eVWlp68OaC4
```

| Pezzo | Significato |
|---|---|
| `{{1` | bollettino, versione 1 |
| `F` | tipo: `E` evento, `O` operatori, `D` radio DMR, `M` messaggi, `P` punti, `A` strade, `F` fiumi, `S` soglie, `W` meteo, `V` vulcani, `T` terremoti, `N` altre stazioni, `R` richiesta |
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
| Strade | ora e testo del messaggio, che la centrale legge con le stesse regole | `u9j69c_A1_Firenze-Roma:_code` |
| Meteo | stazione, posizione, secondi trascorsi, misure in decimi, luogo. `t` temperatura, `h` umidità, `r` `R` pioggia, `w` `g` `d` vento, raffica, direzione, `p` `q` pressione | `N0CALL-3/5L!!<*e7300t125h860` |
| Vulcani | ora, posizione, colore (`g` `y` `o` `r`), tipo (`a` aviazione, `c` Protezione Civile, `n` non detto), nome | `u9j69c/5L!!<*e7oa_Stromboli` |
| Terremoti | ora (secondi dal 1970, base 36), posizione, magnitudo, `p` profondità in km, `x` esercitazione, `?` ora non detta, luogo | `u9j69c/5L!!<*e73.4p10_2_km_N_Citta` |
| Richiesta | tipo, ora del bollettino e numeri dei pacchetti persi | `Fu9j91c24` |

Nei testi gli spazi diventano `_` e gli accenti si perdono; uno troppo lungo finisce con `...`.

Stato dei fiumi: `=` senza soglie, `.` sotto, `!` oltre la prima, `#` oltre la seconda. Codice: per gli idrometri `TOS0…` le sette cifre finali in base 36,
per gli altri `~` e il codice intero.

**La firma** è un HMAC-SHA256 con una chiave condivisa di almeno 16 caratteri, sul testo `NOMINATIVO>pacchetto`, ridotto a 64 bit in base64. Vale quindi solo con il
nominativo di chi ha firmato. La chiave si porta a mano, mai via radio né su GitHub. Chi ha la chiave può firmare: se si perde un apparato, va cambiata su tutti.

## Quanto dura

Con i dati veri del 30/12/2026 (194 idrometri, 6 apparati, 26 misure meteo, 9 strade, 5 punti, 4 terremoti, 2 vulcani): 50 pacchetti, 8,6 KB la prima volta e ogni ora;
negli altri invii solo ciò che è cambiato. Con le altre stazioni, 65 pacchetti. Durate **calcolate, non misurate in radio**:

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

| Velocità | Canale occupato | Tutto ricevuto, senza perdite | Tutto ricevuto, 30% perso | Un operatore si muove: la centrale lo sa dopo (tipico) |
|---|---|---|---|---|
| 9600 | 96% | 6 s | 23 s | 6 s |
| 1200 | 98% | 27 s | 80 s | 26 s |
| 300 | 98% | 103 s | 255 s | 50 s |

## Limiti

- Il ponte non sa quando il modem ha davvero finito di trasmettere: lo calcola. Se il modem aspetta che la frequenza sia libera, i pacchetti fanno coda e arrivano
  più vecchi. Da misurare in radio, e se serve si abbassa `speed`.

- Un fiume che non cambia si rimanda solo ogni ora: nel frattempo la centrale vede l'ora della misura precedente.
- Se si perdono **tutti** i pacchetti di un bollettino, la centrale non può saperlo: arriva il prossimo.
- Il **radar della pioggia** non c'è: è un'immagine, troppo grande per questo canale. Al suo posto restano le misure di pioggia delle stazioni.
- La centrale **riceve soltanto**: punti e messaggi scritti lì non tornano al ponte con i bollettini.
- Lo sfondo della mappa va copiato prima ([centrale.md](centrale.md), passo 4).
