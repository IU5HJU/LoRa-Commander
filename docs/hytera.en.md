# GPS positions of Hytera radios with dsd-fme, on Linux

*[Versione italiana](hytera.md)*

[dsd-fme](https://github.com/lwvmobile/dsd-fme) decodes DMR with an RTL-SDR dongle on Linux, Raspberry Pi included. It reads the positions of Motorola radios (LRRP), but not
those of Hytera radios, which use their own **Location Protocol** (LP). This work provides:

| File | Purpose |
|---|---|
| [`dsd-fme-hytera.patch`](../tools/dsd-fme-hytera.patch) | adds Hytera positions to dsd-fme |
| [`dmr-ricevi.c`](../tools/dmr-ricevi.c) | receives weak repeaters that dsd-fme alone cannot read |
| [`hytera_prova.py`](../tools/hytera_prova.py) | builds synthetic transmissions, to test everything without a radio |

They are part of [LoRa-Commander](../README.md) but also work on their own.

**Receive only, and only on your own network or with the consent of its operator.** These are positions of people: do not publish them. Encrypted transmissions are not read.

## Building dsd-fme with the patch

The patch applies to dsd-fme `7dd2a43` (29 December 2026). On 64-bit Raspberry Pi OS or Debian:

```sh
sudo apt install cmake build-essential git librtlsdr-dev rtl-sdr libsndfile1-dev libpulse-dev libncurses-dev libcodec2-dev libusb-1.0-0-dev
git clone https://github.com/IU5HJU/LoRa-Commander.git ~/LoRa-Commander    # if you do not have it yet
mkdir ~/dsd-fme && cd ~/dsd-fme
git clone --depth 1 -b ambe_tones https://github.com/lwvmobile/mbelib.git
git init -q src
git -C src fetch --depth 1 https://github.com/lwvmobile/dsd-fme.git 7dd2a43b4c4c426f6d01c16bf6d08e3716ac20b6
git -C src checkout -q FETCH_HEAD
git -C src apply ~/LoRa-Commander/tools/dsd-fme-hytera.patch
export CMAKE_PREFIX_PATH=$PWD/inst
cmake -S mbelib -B mbelib/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst && make -C mbelib/build -j3 install
cmake -S src -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=$PWD/inst -DCMAKE_INSTALL_RPATH=$PWD/inst/lib && make -C build -j3 install
gcc -O3 -march=native -ffast-math -o inst/bin/dmr-ricevi ~/LoRa-Commander/tools/dmr-ricevi.c -lm
```

## Testing without a radio

```sh
cd /tmp
python3 ~/LoRa-Commander/tools/hytera_prova.py test.wav
~/dsd-fme/inst/bin/dsd-fme -fs -i /tmp/test.wav -o null -V 0 -L /tmp/positions.txt 2>&1 | grep Hytera
```

You should see at least the invented radio 9001 at 43.71100 10.90000. The transmission also contains an `A002` report and a radio without a GPS fix.

## Using it

The frequency is an example. Positions are appended to `positions.txt` in the same format as Motorola ones: date, time, ID, latitude, longitude, km/h, course.

**Strong signal:**

```sh
~/dsd-fme/inst/bin/dsd-fme -fs -i rtl:0:430.100000M:38:0:12:0:2 -o null -V 0 -L positions.txt
```

**Weak repeater.** The dongle is tuned 50 kHz higher, away from its own centre spike:

```sh
rtl_sdr -f 430150000 -s 240000 -g 49 - | ~/dsd-fme/inst/bin/dmr-ricevi -L positions.txt | ~/dsd-fme/inst/bin/dsd-fme -fs -l -i - -o null -V 0 -L positions.txt
```

A position read by both programs appears twice.

## The format

The LP message travels inside DMR data, usually after a compressed UDP header (SAP 3) or without one (SAP 10). The patch finds it by content and checksum, whatever header carries it.

| Bytes | Content |
|---|---|
| 1 | service: `08`, or `88` if reliable |
| 2 | opcode |
| 2 | payload length, *n* |
| *n* | payload |
| 1 | checksum: sum of the bytes from opcode to end of payload, bits inverted, plus `0x33` |
| 1 | end: `03` |

The payload starts with the request id (4 bytes) and the radio address (4 bytes, the last 3 are the radio ID). The rest depends on the opcode:

| Opcode | Meaning | After the address | Decoded |
|---|---|---|---|
| `A001` | position request | nothing | yes |
| `A002` | standard report | result (2 bytes), then GPS | yes, tested with synthetic transmissions only |
| `C003` | **triggered (periodic) report** | 8 bytes of unknown meaning (seen as all `FF`, or ASCII `0` without a fix), then GPS | **yes, with real radios** |
| others | emergency, conditional, with RSSI | | no: dsd-fme prints opcode and content |

GPS data is 40 ASCII characters:

| Characters | Example | Content |
|---|---|---|
| 1 | `A` | `A` valid, `V` no fix |
| 6 | `120000` | UTC time |
| 6 | `010127` | date, ddmmyy |
| 1 + 9 | `N` `4342.6600` | latitude, degrees and minutes |
| 1 + 10 | `E` `01054.0000` | longitude, degrees and minutes |
| 3 | `10.` | speed in **knots** |
| 3 | `090` | course in degrees |

A complete `C003` message, with an invented radio (9001) and position:

```
08 C003 0038 00000001 0C002329 FFFFFFFFFFFFFFFF
   413132303030303031303132374E343334322E363630304530313035342E3030303031302E303930 ED 03
```

## How it was found

Opcodes and GPS data are documented by the [ok-dmrlib](https://github.com/OK-DMR/ok-dmrlib) project. The place of the GPS data inside `C003` comes from real transmissions:
all 11 complete messages examined passed both the 32-bit DMR CRC and the LP checksum, and the ID in the message matched the transmitting radio.

That network was weak, and dsd-fme read nothing. The reasons:

1. **Too much noise at the input.** `dmr-ricevi` filters the channel to about 8.4 kHz.
2. **dsd-fme's filter is not the one in the DMR standard** (root raised cosine, alpha 0.2). With a perfect, unfiltered signal it read 15 messages out of 24; with the right filter in front, 24 out of 24.
3. **Hard decisions.** dsd-fme picks each symbol and forgets how uncertain it was. `dmr-ricevi` uses that information in the rate 3/4 decoder.
4. **All or nothing.** dsd-fme drops the message at the first error. `dmr-ricevi` checks every block and fills the gaps from the retransmission.

On the real network, about 8 dB above the noise floor, intact blocks went from about 3% to about 70%.

With synthetic transmissions, messages read out of 12:

| Signal to noise in 12.5 kHz | dsd-fme, channel filter only | dsd-fme after `dmr-ricevi`, with `-l` | `dmr-ricevi` |
|---|---|---|---|
| 16 dB | 11 | 12 | 12 |
| 12 dB | 7 | 11 | 12 |
| 10 dB | 0 | 7 | 12 |
| 9 dB | 0 | 1 | 12 |
| 7 dB | 0 | 0 | 11 |

## Limits

- `dmr-ricevi` receives repeaters only. Radio to radio needs the patched dsd-fme, not tested that way with real radios.
- `C003` has been tested on **one network only**: other models or firmware may use a different format.
- Speed in knots follows the ok-dmrlib documentation. The distance covered between two positions agrees with knots and, in 5 cases out of 16, is too long for km/h; it has not been compared with a speedometer.

**If a Hytera radio is not decoded**, the dsd-fme line `Hytera LP; Opcode: … not decoded` is what is needed. It contains the radio's ID and position: do not publish it without changing them.

## Credits

- [dsd-fme](https://github.com/lwvmobile/dsd-fme) by lwvmobile, and the DSD authors
- [ok-dmrlib](https://github.com/OK-DMR/ok-dmrlib), for documenting the Location Protocol
- ETSI TS 102 361-1, the DMR standard

Work by IU5HJU, developed with the help of Claude (Anthropic).
