# Bollettini via radio, per una centrale senza Internet

**Stato: solo il formato, provato fra due programmi. Non si trasmette ancora nulla**: il codice è in `lora_commander/bulletin.py`.

Una **stazione ponte**, dove Internet funziona, prepara i dati che alla centrale mancano: fiumi, soglie, operatori sentiti da Internet, terremoti.
La centrale li riceve via radio. Il formato non dipende dalla radio né dal modem: basta che passi un pacchetto AX.25 (o 200 byte di testo).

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
{{1Fhuhm712 *10 lip1#280+5 lj4h.462+3 lj4o.63@103 F0ojdRZ0mXg
```

| Pezzo | Significato |
|---|---|
| `{{1` | bollettino, versione 1 |
| `F` | tipo: `F` fiumi, `S` soglie, `O` operatori, `T` terremoti, `R` richiesta |
| `huhm7` | minuto del bollettino dal 1970, in base 36 |
| `1` `2` | pacchetto 1 di 2 (base 36, al massimo 35) |
| voci | separate da uno spazio |
| ultime 11 lettere | firma |

| Tipo | Voce | Esempio |
|---|---|---|
| Fiumi | prima `*` e l'età in minuti della misura; poi codice, stato, livello in cm, variazione in un'ora, `@` età se diversa | `lip1#280+5` |
| Soglie | codice, prima e seconda soglia in cm | `lip1:180:250` |
| Operatori | nominativo, posizione compressa come nell'APRS, minuti trascorsi | `N0CALL-9/5L!!<*e712` |
| Terremoti | minuti trascorsi, posizione, magnitudo, `p` profondità in km, luogo | `60/5L!!<*e73.4p10_2_km_N_Citta` |
| Richiesta | tipo, minuto e numeri dei pacchetti persi | `Fhuhm724` |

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

## Limiti

- Un fiume che non cambia si rimanda solo ogni ora: nel frattempo la centrale vede l'ora della misura precedente.
- Se si perdono **tutti** i pacchetti di un bollettino, la centrale non può saperlo: arriva il prossimo.
- Non ci sono ancora meteo, vulcani e radar della pioggia.
