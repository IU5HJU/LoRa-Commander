/*
 * Copyright (c) 2026 IU5HJU Michele
 * SPDX-License-Identifier: ISC
 *
 * dmr-ricevi: riceve un ripetitore DMR debole e legge le posizioni delle radio Hytera.
 *
 *   rtl_sdr -f (frequenza + 50 kHz) -s 240000 -g 49 - | dmr-ricevi -L posizioni.txt | dsd-fme -fs -i - ...
 *
 * Legge il segnale grezzo, lo filtra stretto e lo passa demodulato (48 kHz, 16 bit) a dsd-fme su stdout, gia' con il
 * filtro previsto dallo standard: quello di dsd-fme e' diverso e, da solo, sbaglia anche con un segnale perfetto.
 * Intanto decodifica da solo i messaggi di posizione, tenendo conto di quanto era incerto ogni simbolo:
 * cosi' si leggono messaggi che le decisioni secche di dsd-fme perdono. Le posizioni vanno nel file di -L,
 * nello stesso formato di dsd-fme. Su stderr dice anche la potenza (dBFS, rispetto al massimo della chiavetta) e quanti
 * dei 20 bit di tipo di ogni pacchetto erano sbagliati: cosi' si calcola il BER.
 *
 * Formati: ETSI TS 102 361-1 (sincronismo, slot type, BPTC, codice 3/4, CRC). Posizione Hytera: servizio 08, tipo C003
 * (ricavata da trasmissioni vere): richiesta (4), indirizzo radio (4), otto caratteri, GPS (40, ASCII); o tipo A002, con
 * l'esito (2) al posto degli otto caratteri.
 *
 * Compilare: gcc -O3 -march=native -ffast-math -o dmr-ricevi dmr-ricevi.c -lm
 */
#include <complex.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define TAPS 241       //filtro di canale, a 240 kHz
#define CUT 4200.0     //meta' larghezza del canale, Hz
#define SPS 10         //campioni per simbolo, a 48 kHz
#define BURST 1440     //30 ms
#define BLOCK 9600     //campioni complessi letti ogni volta, 40 ms: multiplo di 24 e di 5
#define HOLD 48000     //campioni demodulati tenuti in memoria
#define MERGE 10.0     //secondi entro cui una ripetizione completa il messaggio di prima

//tabelle del codice 3/4 e di Golay (20,8)
static const uint8_t interleave[98] = {
0, 1, 8,   9, 16, 17, 24, 25, 32, 33, 40, 41, 48, 49, 56, 57, 64, 65, 72, 73, 80, 81, 88, 89, 96, 97,
2, 3, 10, 11, 18, 19, 26, 27, 34, 35, 42, 43, 50, 51, 58, 59, 66, 67, 74, 75, 82, 83, 90, 91,
4, 5, 12, 13, 20, 21, 28, 29, 36, 37, 44, 45, 52, 53, 60, 61, 68, 69, 76, 77, 84, 85, 92, 93,
6, 7, 14, 15, 22, 23, 30, 31, 38, 39, 46, 47, 54, 55, 62, 63, 70, 71, 78, 79, 86, 87, 94, 95};
static const int8_t staticX[8][8] =
{
	{ 1,-3,-3,1,3,-1,-1,3 },
	{ -3,1,3,-1,-1,3,1,-3 },
	{ -1,3,3,-1,-3,1,1,-3 },
	{ 3,-1,-3,1,1,-3,-1,3 },
	{ -3,1,1,-3,-1,3,3,-1 },
	{ 1,-3,-1,3,3,-1,-3,1 },
	{ 3,-1,-1,3,1,-3,-3,1 },
	{ -1,3,1,-3,-3,1,3,-1 }
};
static const int8_t staticY[8][8] =
{
	{ -1,3,-1,3,-3,1,-3,1 },
	{ -1,3,-3,1,-3,1,-1,3 },
	{ -1,3,-1,3,-3,1,-3,1 },
	{ -1,3,-3,1,-3,1,-1,3 },
	{ -3,1,-3,1,-1,3,-1,3 },
	{ -3,1,-1,3,-1,3,-3,1 },
	{ -3,1,-3,1,-1,3,-1,3 },
	{ -3,1,-1,3,-1,3,-3,1 }
};
static const uint8_t golay[160] = {
        1, 0, 0, 0, 0, 0, 0, 0,    0, 0, 1, 1,  1, 1, 0, 1,  1, 0, 1, 0,
        0, 1, 0, 0, 0, 0, 0, 0,    1, 1, 0, 1,  1, 0, 0, 1,  1, 0, 0, 1,
        0, 0, 1, 0, 0, 0, 0, 0,    0, 1, 1, 0,  1, 1, 0, 0,  1, 1, 0, 1,
        0, 0, 0, 1, 0, 0, 0, 0,    0, 0, 1, 1,  0, 1, 1, 0,  0, 1, 1, 1,
        0, 0, 0, 0, 1, 0, 0, 0,    1, 1, 0, 1,  1, 1, 0, 0,  0, 1, 1, 0,
        0, 0, 0, 0, 0, 1, 0, 0,    1, 0, 1, 0,  1, 0, 0, 1,  0, 1, 1, 1,
        0, 0, 0, 0, 0, 0, 1, 0,    1, 0, 0, 1,  0, 0, 1, 1,  1, 1, 1, 0,
        0, 0, 0, 0, 0, 0, 0, 1,    1, 0, 0, 0,  1, 1, 1, 0,  1, 0, 1, 1,
};

static const char * path = NULL;
static float fm[HOLD + 4096];
static long base = 0;  //numero del campione fm[0]
static int have = 0;
static float power[HOLD / 480];  //potenza media ogni 10 ms

typedef struct { uint8_t data[8][16]; unsigned mask; double when; } Message;
typedef struct { Message now, before; } Slot;
static Slot slots[2];

static unsigned crc9 (const uint8_t * b)
{
  unsigned r = 0;
  for (int i = 0; i < 135; i++) { int v = i < 128 ? b[16 + i] : b[i - 128]; r = ((r << 1) ^ (((r >> 8 & 1) ^ v) ? 0x59 : 0)) & 0x1FF; }
  return r;
}

//codice 3/4: il percorso piu' vicino ai 98 simboli ricevuti
static void trellis (const float * s, uint8_t * bits)
{
  float d[98], m[8];
  uint8_t from[49][8];
  for (int i = 0; i < 98; i++) d[interleave[i]] = s[i];
  for (int i = 0; i < 8; i++) m[i] = i ? 1e9 : 0;
  for (int j = 0; j < 49; j++)
  {
    float n[8];
    for (int q = 0; q < 8; q++) n[q] = 1e18;
    for (int p = 0; p < 8; p++) for (int q = 0; q < 8; q++)
    {
      float a = d[2*j] - staticX[p][q], b = d[2*j+1] - staticY[p][q], v = m[p] + a*a + b*b;
      if (v < n[q]) { n[q] = v; from[j][q] = p; }
    }
    memcpy (m, n, sizeof m);
  }
  for (int j = 48, state = 0; j >= 0; j--)
  {
    if (j < 48) for (int k = 0; k < 3; k++) bits[j*3+k] = state >> (2-k) & 1;
    state = from[j][state];
  }
}

static void say (const char * text) { if (write (2, text, strlen (text)) < 0) exit (0); }

//ddmm.mmmm in gradi, -1 se impossibile
static double degrees (const uint8_t * p, int n, double max)
{
  char s[16], * end;
  memcpy (s, p, n); s[n] = 0;
  if (s[0] < '0' || s[0] > '9') return -1;
  double v = strtod (s, &end); int deg = (int)(v / 100); double min = v - deg * 100, out = deg + min / 60;
  return *end || min >= 60 || out > max ? -1 : out;
}

static int number (const uint8_t * p, double scale)
{
  char s[4] = {p[0], p[1], p[2], 0}, * end;
  if (s[0] < '0' || s[0] > '9') return 0;
  double v = strtod (s, &end);
  return *end ? 0 : (int)(v * scale + .5);
}

//g: A/V, hhmmss, ddmmyy, N/S, ddmm.mmmm, E/W, dddmm.mmmm, nodi (3), direzione (3)
static void position (unsigned radio, const uint8_t * g, double when)
{
  static struct { unsigned radio; uint8_t gps[40]; double when; } last[64];
  static int next = 0;
  char line[200];
  for (int i = 0; i < 64; i++)  //lo stesso messaggio ripetuto perche' la conferma non e' arrivata
    if (last[i].radio == radio && when - last[i].when < 60 && !memcmp (last[i].gps, g, 40)) return;
  last[next].radio = radio; last[next].when = when; memcpy (last[next].gps, g, 40); next = (next + 1) % 64;

  double lat = degrees (g + 14, 9, 90), lon = degrees (g + 24, 10, 180);
  if (g[0] != 'A' || (g[13] != 'N' && g[13] != 'S') || (g[23] != 'E' && g[23] != 'W') || lat < 0 || lon < 0)
  {
    snprintf (line, sizeof line, "\n Hytera LP; Radio: %u; No valid position;\n", radio);
    say (line);
    return;
  }
  if (g[13] == 'S') lat = -lat;
  if (g[23] == 'W') lon = -lon;
  int kmh = number (g + 34, 1.852), dir = number (g + 37, 1);
  snprintf (line, sizeof line, "\n Hytera LP; Radio: %u; Lat: %.5f; Lon: %.5f; Spd: %d km/h; Dir: %d;\n", radio, lat, lon, kmh, dir);
  say (line);
  FILE * f = path ? fopen (path, "a") : NULL;
  if (!f) return;
  char date[32];
  time_t t = time (NULL);
  strftime (date, sizeof date, "%Y/%m/%d\t%H:%M:%S", localtime (&t));
  fprintf (f, "%s\t%08u\t%.5f\t%.5f\t%d\t%d\t\n", date, radio, lat, lon, kmh, dir);
  fclose (f);
}

//un messaggio completo dal blocco 0: 1 se e' una posizione con il controllo giusto
static int complete (const Message * m, double when)
{
  uint8_t d[128] = {0};
  int blocks = 0;
  while (blocks < 8 && m->mask >> blocks & 1) { memcpy (d + blocks * 16, m->data[blocks], 16); blocks++; }
  for (int i = 0; blocks && i < 10; i++)  //dopo l'intestazione UDP, di lunghezza diversa o assente
  {
    const uint8_t * f = d + i, * p = f + 5;
    int n = f[3] << 8 | f[4];
    if ((f[0] & 0x7F) != 0x08 || ((f[1] != 0xC0 || f[2] != 0x03 || n != 56) && (f[1] != 0xA0 || f[2] != 0x02 || n != 50)) || i + 7 + n > blocks * 16) continue;
    unsigned sum = 0;
    for (int k = 1; k < 5 + n; k++) sum += f[k];
    if (f[6+n] != 0x03 || f[5+n] != (uint8_t)((~sum & 0xFF) + 0x33)) continue;
    position (p[5] << 16 | p[6] << 8 | p[7], p + n - 40, when);
    return 1;
  }
  return 0;
}

static void block (Slot * s, int serial, const uint8_t * data, double when)
{
  Message * m = &s->now;
  if (serial > 7) return;
  if (when - m->when > 2 || (m->mask >> serial & 1 && memcmp (m->data[serial], data, 16)) || (serial == 0 && m->mask))
  {
    if (m->mask) s->before = *m;
    m->mask = 0;
  }
  memcpy (m->data[serial], data, 16);
  m->mask |= 1u << serial;
  m->when = when;
  if (complete (m, when)) { m->mask = s->before.mask = 0; return; }
  //i blocchi persi si prendono dalla trasmissione di prima, se quelli in comune sono uguali
  unsigned common = m->mask & s->before.mask;
  if (!common || when - s->before.when > MERGE) return;
  for (int i = 0; i < 8; i++) if (common >> i & 1 && memcmp (m->data[i], s->before.data[i], 16)) return;
  Message both = *m;
  for (int i = 0; i < 8; i++) if (!(m->mask >> i & 1) && s->before.mask >> i & 1) memcpy (both.data[i], s->before.data[i], 16);
  both.mask |= s->before.mask;
  if (complete (&both, when)) m->mask = s->before.mask = 0;
}

//sincronismo dati di un ripetitore, DFF57D75DF5D
static int8_t sync_[24];
static float sync_mean, sync_energy;

static float likeness (const float * x)
{
  float m = 0, a = 0, e = 0;
  for (int k = 0; k < 24; k++) m += x[k*SPS];
  m /= 24;
  for (int k = 0; k < 24; k++) { float v = x[k*SPS] - m; a += v * (sync_[k] - sync_mean); e += v * v; }
  return a / sqrtf (e * sync_energy + 1e-9f);
}

static double decibel (float p) { return 10 * log10 (p / (127.4 * 127.4) + 1e-12); }

static void burst (const float * x, long at, float offset)
{
  float sy[132], st[20], half[98], best = -1e9;
  int word = 0;
  for (int k = 0; k < 132; k++) { float v = x[(k-54)*SPS] - offset; sy[k] = v > 5 ? 5 : v < -5 ? -5 : v; }
  for (int k = 0; k < 5; k++)
  {
    st[2*k] = sy[49+k]; st[2*k+1] = 2 - fabsf (sy[49+k]);
    st[10+2*k] = sy[78+k]; st[11+2*k] = 2 - fabsf (sy[78+k]);
  }
  for (int w = 0; w < 256; w++)
  {
    float v = 0;
    for (int j = 0; j < 20; j++)
    {
      int t = 0;
      for (int q = 0; q < 8; q++) t ^= (w >> (7-q) & 1) & golay[q*20+j];
      v += t ? -st[j] : st[j];
    }
    if (v > best) { best = v; word = w; }
  }
  int wrong = 0;
  for (int j = 0; j < 20; j++)
  {
    int t = 0;
    for (int q = 0; q < 8; q++) t ^= (word >> (7-q) & 1) & golay[q*20+j];
    wrong += t != (st[j] < 0);
  }
  char line[80];
  snprintf (line, sizeof line, "\n Signal; Power: %.1f; Errors: %d;\n", decibel (power[at / 480 % (HOLD / 480)]), wrong);
  say (line);
  if ((word & 15) != 8) return;  //solo i dati a 3/4: il resto e' di dsd-fme

  static long origin = 0;
  static int parity = 0;
  long steps = lround ((at - origin) / (double)BURST);
  parity = (parity + steps) & 1; origin = at;

  uint8_t bits[147], bytes[18];
  memcpy (half, sy, 49 * sizeof (float));
  memcpy (half + 49, sy + 83, 49 * sizeof (float));
  trellis (half, bits);
  unsigned sent = 0;
  for (int q = 0; q < 9; q++) sent = sent << 1 | bits[7+q];
  if (crc9 (bits) != sent) return;  //anche i dati senza conferma, che non hanno questo controllo
  for (int q = 0; q < 18; q++) { bytes[q] = 0; for (int w = 0; w < 8; w++) bytes[q] = bytes[q] << 1 | bits[q*8+w]; }
  block (&slots[parity], bytes[0] >> 1, bytes + 2, at / 48000.0);
}

static void search ()
{
  static long from = 0, last = -99999;
  static float offset = 0, a = 0, b = 0;
  if (from < base + 54 * SPS) from = base + 54 * SPS;
  for (; from < base + have - 80 * SPS; from++)
  {
    const float * x = fm + (from - base);
    float c = likeness (x);
    if (b >= .8f && b > a && b >= c && from - 1 - last > 100 * SPS)
    {
      x--;
      float m = 0;
      for (int k = 0; k < 24; k++) m += x[k*SPS];
      m = m / 24 - sync_mean;
      offset = from - 1 - last > 3 * BURST ? m : .7f * offset + .3f * m;
      last = from - 1;
      burst (x, last, offset);
    }
    a = b; b = c;
  }
}

int main (int argc, char ** argv)
{
  for (int i = 1; i + 1 < argc; i++) if (!strcmp (argv[i], "-L")) path = argv[i+1];
  static const char hex[] = "DFF57D75DF5D";
  for (int i = 0; i < 24; i++)
  {
    int v = hex[i/2] <= '9' ? hex[i/2] - '0' : hex[i/2] - 'A' + 10;
    sync_[i] = ((i & 1) ? v & 3 : v >> 2) == 1 ? 3 : -3;
    sync_mean += sync_[i] / 24.0f;
  }
  for (int i = 0; i < 24; i++) sync_energy += (sync_[i] - sync_mean) * (sync_[i] - sync_mean);

  float h[TAPS], g[81], sum = 0;
  for (int i = 0; i < TAPS; i++)
  {
    double x = i - (TAPS-1) / 2, w = .54 - .46 * cos (2 * M_PI * i / (TAPS-1));
    h[i] = (i == (TAPS-1) / 2 ? 2 * CUT / 240000 : sin (2 * M_PI * CUT / 240000 * x) / (M_PI * x)) * w;
    sum += h[i];
  }
  for (int i = 0; i < TAPS; i++) h[i] /= sum;
  sum = 0;
  for (int i = 0; i < 81; i++)  //coseno rialzato in radice, alfa 0,2
  {
    double t = (i - 40) / (double)SPS, r = .2;
    if (i == 40) g[i] = 1 - r + 4 * r / M_PI;
    else if (fabs (fabs (4 * r * t) - 1) < 1e-9) g[i] = r / sqrt (2) * ((1 + 2/M_PI) * sin (M_PI/4/r) + (1 - 2/M_PI) * cos (M_PI/4/r));
    else g[i] = (sin (M_PI * t * (1-r)) + 4 * r * t * cos (M_PI * t * (1+r))) / (M_PI * t * (1 - 16 * r * r * t * t));
    sum += g[i];
  }
  for (int i = 0; i < 81; i++) g[i] /= sum;

  float complex turn[24], last = 1;
  for (int i = 0; i < 24; i++) turn[i] = cexpf (I * 2 * M_PI * i * 5 / 24);
  static float complex x[TAPS - 1 + BLOCK];
  static float d[80 + BLOCK / 5];
  static uint8_t raw[BLOCK * 2];
  static int16_t audio[BLOCK / 5];
  long samples = 0;
  float tenth = 0, second = 0, best = 0;
  while (fread (raw, 1, sizeof raw, stdin) == sizeof raw)
  {
    for (int i = 0; i < BLOCK; i++) x[TAPS-1+i] = ((raw[2*i] - 127.4f) + I * (raw[2*i+1] - 127.4f)) * turn[i % 24];
    if (have + BLOCK / 5 > HOLD)
    {
      int drop = have - HOLD / 2;
      memmove (fm, fm + drop, (have - drop) * sizeof (float));
      base += drop; have -= drop;
    }
    for (int m = 0; m < BLOCK / 5; m++)
    {
      float complex y = 0;
      for (int i = 0; i < TAPS; i++) y += x[m*5+i] * h[i];
      tenth += crealf (y) * crealf (y) + cimagf (y) * cimagf (y);
      if (++samples % 480 == 0)
      {
        power[(samples / 480 - 1) % (HOLD / 480)] = tenth / 480;
        second += tenth / 480; tenth = 0;
        if (samples % 4800 == 0) { if (second / 10 > best) best = second / 10; second = 0; }
        if (samples % 48000 == 0)  //ogni secondo, il decimo piu' forte: un segnale puo' esserci anche se non si decodifica
        {
          char line[60];
          snprintf (line, sizeof line, "\n Channel; Power: %.1f;\n", decibel (best));
          say (line);
          best = 0;
        }
      }
      float v = cargf (y * conjf (last)); last = y;
      v *= 48000 / (2 * (float)M_PI) / 648;  //1 = 648 Hz di deviazione: i simboli valgono 1 e 3
      d[80+m] = v > 7 ? 7 : v < -7 ? -7 : v;
    }
    for (int m = 0; m < BLOCK / 5; m++)
    {
      float y = 0;
      for (int i = 0; i < 81; i++) y += d[m+i] * g[i];
      fm[have++] = y;
      audio[m] = y * 1500;
    }
    memmove (x, x + BLOCK, (TAPS-1) * sizeof *x);
    memmove (d, d + BLOCK / 5, 80 * sizeof *d);
    if (fwrite (audio, 2, BLOCK / 5, stdout) != BLOCK / 5 || fflush (stdout)) return 0;
    search ();
  }
  return 0;
}
