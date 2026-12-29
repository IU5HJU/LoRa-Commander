# Bollettini via radio, per una centrale senza Internet

**Stato: ponte e centrale funzionano fra due programmi collegati da un finto modem. In radio non è ancora stato provato nulla.** Il ponte trasmette solo
con il permesso acceso nella pagina Motore; altrimenti prepara i pacchetti e li mostra nella pagina Motore, senza nemmeno collegarsi al modem.

Il codice è in `lora_commander/bulletin.py` (formato) e `lora_commander/drivers/bulletin.py` (schede).

Una **stazione ponte**, dove Internet funziona, prepara i dati che alla centrale mancano: fiumi, soglie, operatori sentiti da Internet, terremoti.
La centrale li riceve via radio. Il formato non dipende dalla radio né dal modem: basta che passi un pacchetto AX.25 (o 200 byte di testo).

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
- Il ponte manda gli operatori **dell'evento aperto sul ponte**: l'evento va aperto con gli stessi nominativi da tutte e due le parti.

## Le regole

- **Testo leggibile da tutti**, nessuna cifratura. La firma dice chi ha scritto, non nasconde nulla.
- **Ogni pacchetto vale da solo.** Uno perso toglie solo le voci scritte lì; quelle vecchie restano, con la loro ora.
- **Vale il dato più recente.** Un vecchio pacchetto registrato e ritrasmesso da qualcuno non cambia nulla.
- **Prima le soglie superate**, che si ripetono in fondo; poi gli operatori, i fiumi cambiati, i terremoti. Ogni ora tutto, con i valori delle soglie.
- **La centrale può chiedere** i pacchetti persi: il ponte rimanda solo quelli, se sono dell'ultima ora.
- **Le radio DMR del gruppo non partono mai**: il programma le scarta, perché qui chiunque può leggere.

## Il pacchetto

Un pacchetto UI (controllo `03`, PID `F0`), al massimo 200 byte. Comincia con `{{`, il formato libero sperimentale dell'APRS: gli altri programmi APRS lo ignorano.

```
{{1Fu9j91c11 *10 lip1#280+5 1sbr7=62+3 eVWlp68OaC4
```

| Pezzo | Significato |
|---|---|
| `{{1` | bollettino, versione 1 |
| `F` | tipo: `F` fiumi, `S` soglie, `O` operatori, `T` terremoti, `R` richiesta |
| `u9j91c` | secondi del bollettino dal 1970, in base 36 |
| `1` `2` | pacchetto 1 di 2 (base 36, al massimo 35) |
| voci | separate da uno spazio |
| ultime 11 lettere | firma |

| Tipo | Voce | Esempio |
|---|---|---|
| Fiumi | prima `*` e l'età in minuti della misura; poi codice, stato, livello in cm, variazione in un'ora, `@` età se diversa | `lip1#280+5` |
| Soglie | codice, prima e seconda soglia in cm | `lip1:180:250` |
| Operatori | nominativo, posizione compressa come nell'APRS, secondi trascorsi | `N0CALL-9/5L!!<*e7300` |
| Terremoti | ora (secondi dal 1970, base 36), posizione, magnitudo, `p` profondità in km, luogo | `u9j69c/5L!!<*e73.4p10_2_km_N_Citta` |
| Richiesta | tipo, ora del bollettino e numeri dei pacchetti persi | `Fu9j91c24` |

Stato dei fiumi: `=` senza soglie, `.` sotto, `!` oltre la prima, `#` oltre la seconda. Codice: per gli idrometri `TOS0…` le sette cifre finali in base 36,
per gli altri `~` e il codice intero.

**La firma** è un HMAC-SHA256 con una chiave condivisa di almeno 16 caratteri, sul testo `NOMINATIVO>pacchetto`, ridotto a 64 bit in base64. Vale quindi solo con il
nominativo di chi ha firmato. La chiave si porta a mano, mai via radio né su GitHub. Chi ha la chiave può firmare: se si perde un apparato, va cambiata su tutti.

## Quanto dura

Con 195 idrometri, 9 apparati e 4 terremoti: 34 pacchetti, 6,1 KB la prima volta e ogni ora; negli altri invii solo ciò che è cambiato. Durate **calcolate, non misurate in radio**:

| Velocità | Tutto | Primo pacchetto, con le soglie superate |
|---|---|---|
| 9600 | 6 s | meno di 1 s |
| 1200 | 48 s | 2 s |
| 300 | 3 min | 6 s |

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
- Non ci sono ancora meteo, vulcani e radar della pioggia.
