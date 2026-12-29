"""AX.25 (solo trame UI) e APRS: il minimo per messaggi e posizioni.

Riferimento: APRS Protocol Reference 1.0.1. Le posizioni sono confrontate nelle prove con `decode_aprs` di Dire Wolf.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional


INTERNET_CHANNEL = 10  # canale KISS su cui Dire Wolf consegna i pacchetti di APRS-IS (non 12: 0xC0 è un separatore KISS)


# Sigle degli apparati LoRa APRS ("?" = un carattere qualsiasi), dall'elenco https://github.com/aprsorg/aprs-deviceid
LORA_DEVICES = (
    "APEP?? APJMF2 APLAB0 APLDAG APLDG? APLDH? APLDI? APLDL1 APLDM? APLER? APLEST APLESW APLFG? APLFL? APLG?? APLHB9 "
    "APLHI? APLHM? APLHT1 APLHT2 APLIF? APLJRA APLJRT APLLT? APLO?? APLP1? APLPIK APLPS? APLRF? APLRG? APLRM? APLRS? "
    "APLRT? APLT?? APLU0? APLU1? APLULD APLULT APLVGL APLXY1 APLZA? APLZX? APRFGB APRFGI APRFGL APRFGT APRFGW APSFLG "
    "APSFTL"
).split()
DEVICES = {"APRSMC": "MeshCom", "APZVLR": "VoLoRa"}  # reti che passano i loro nodi ad APRS-IS
_LORA = re.compile("|".join(t.replace("?", ".") for t in LORA_DEVICES))


def device_network(tocall: str) -> Optional[str]:
    """La rete radio di chi trasmette, dalla sigla del suo apparato; None se non lo dice."""
    tocall = tocall.split("-")[0]
    return DEVICES.get(tocall) or ("LoRa APRS" if _LORA.fullmatch(tocall) else None)


def passcode(callsign: str) -> int:
    """Password di APRS-IS: si calcola dal nominativo senza SSID, con l'algoritmo pubblico usato da tutti i programmi APRS."""
    call, code = callsign.upper().split("-")[0], 0x73E2
    for i, char in enumerate(call):
        code ^= ord(char) << (0 if i % 2 else 8)
    return code & 0x7FFF


GENERIC = re.compile(r"(?:WIDE|TRACE|RELAY)\d?(?:-\d+)?")


@dataclass
class Frame:
    source: str
    destination: str
    path: List[str]
    info: bytes
    repeated: List[str] = field(default_factory=list)  # chi l'ha già ripetuto, senza i nomi generici come WIDE1


@dataclass
class Packet:
    kind: str  # "position", "message", "ack", "rej" (ricevute, con number) o "other"
    sender: str
    lat: Optional[float] = None
    lon: Optional[float] = None
    comment: str = ""
    symbol: str = ""  # codice del simbolo: "_" è una stazione meteo
    addressee: str = ""
    text: str = ""
    number: str = ""
    device: str = ""  # sigla dell'apparato (indirizzo di destinazione), se la porta


def _address(raw: bytes) -> str:
    call = "".join(chr(b >> 1) for b in raw[:6]).rstrip()
    ssid = (raw[6] >> 1) & 0x0F
    return f"{call}-{ssid}" if ssid else call


def parse_frame(data: bytes) -> Frame:
    addresses, used, offset = [], [], 0
    while True:
        block = data[offset:offset + 7]
        if len(block) < 7 or len(addresses) > 10:
            raise ValueError("indirizzi AX.25 non validi")
        addresses.append(_address(block))
        if len(addresses) > 2 and block[6] & 0x80:  # bit «già ripetuto»
            used.append(addresses[-1])
        offset += 7
        if block[6] & 1:
            break
    if len(addresses) < 2 or data[offset:offset + 2] != b"\x03\xf0":
        raise ValueError("non è una trama UI")
    return Frame(addresses[1], addresses[0], addresses[2:], data[offset + 2:], [c for c in used if not GENERIC.fullmatch(c)])


def build_frame(source: str, destination: str, path: List[str], info: bytes) -> bytes:
    addresses = [destination, source, *path]
    out = bytearray()
    for index, address in enumerate(addresses):
        call, _, ssid = address.upper().partition("-")
        number = int(ssid or 0)
        if not re.fullmatch(r"[A-Z0-9]{1,6}", call) or not 0 <= number <= 15:
            raise ValueError(f"indirizzo AX.25 non valido: {address}")
        out += bytes(ord(c) << 1 for c in call.ljust(6))
        # destinazione: bit di comando a 1; l'ultimo indirizzo ha il bit di fine
        out.append(0x60 | (0x80 if index == 0 else 0) | number << 1 | (index == len(addresses) - 1))
    return bytes(out) + b"\x03\xf0" + info


def message_info(addressee: str, text: str, number: str = "") -> bytes:
    return f":{addressee:<9}:{text}{'{' + number if number else ''}".encode("utf-8")


def parse(frame: Frame) -> Packet:
    return _parse_info(frame.source, frame.destination, frame.info, depth=0)


def _parse_info(sender: str, destination: str, info: bytes, depth: int) -> Packet:
    packet = _content(sender, destination, info, depth)
    # Un oggetto non è chi lo annuncia, e in Mic-E la destinazione contiene la latitudine.
    if not packet.device and packet.sender == sender and info[:1] not in (b"`", b"'", b"\x1c", b"\x1d", b"}"):
        packet.device = destination
    return packet


def _content(sender: str, destination: str, info: bytes, depth: int) -> Packet:
    other = Packet("other", sender)
    if not info:
        return other
    kind = chr(info[0])
    if kind in "`'\x1c\x1d":
        return _mic_e(sender, destination, info) or other
    text = info.decode("utf-8", errors="replace")
    if kind in "!=":
        return _position(sender, text[1:]) or other
    if kind in "/@":
        return _position(sender, text[8:]) or other
    if kind == ";" and len(text) > 18 and text[10] == "*":  # oggetto attivo
        return _position(text[1:10].strip(), text[18:]) or other
    if kind == ")":  # voce (item)
        match = re.match(r"\)([^!_]{3,9})!", text)
        return (match and _position(match[1].strip(), text[match.end():])) or other
    if kind == ":" and len(text) > 10 and text[10] == ":":
        addressee, body = text[1:10].strip(), text[11:]
        receipt = re.fullmatch(r"(ack|rej)(\w{1,5})(?:\}\w{0,2})?\s*", body)
        if receipt and addressee != sender:
            return Packet(receipt[1], sender, addressee=addressee, number=receipt[2])
        if addressee == sender or re.match(r"(ack|rej)\w{1,5}\}?", body):
            return other  # definizioni di telemetria e ricevute
        body, _, number = body.partition("{")
        return Packet("message", sender, addressee=addressee, text=body.rstrip(), number=number.strip())  # gli Yaesu chiudono con un a capo
    if kind == "}" and depth == 0:  # traffico di terze parti (arrivato da un iGate)
        match = re.match(r"\}([^\s>:,]{1,9})>([^\s>:,]{1,9})[^:]*:", text)  # su Internet ci sono anche SSID con lettere
        if match:
            inner = info[len(match[0].encode("utf-8")):]
            return _parse_info(match[1], match[2], inner, depth=1)
    return other


def _base91(text: str) -> int:
    value = 0
    for char in text:
        digit = ord(char) - 33
        if not 0 <= digit < 91:
            raise ValueError("base91")
        value = value * 91 + digit
    return value


def _position(sender: str, text: str) -> Optional[Packet]:
    try:
        if text[:1].isdigit():  # formato esteso: 4346.00N/01100.00E-commento
            match = re.match(r"(\d\d)([0-5 ][0-9 ]\.[0-9 ]{2})([NS]).(\d{3})([0-5 ][0-9 ]\.[0-9 ]{2})([EW]).", text)
            if not match:
                return None
            # le cifre lasciate vuote (posizione approssimata) valgono zero
            lat = int(match[1]) + float(match[2].replace(" ", "0")) / 60
            lon = int(match[4]) + float(match[5].replace(" ", "0")) / 60
            lat, lon = (-lat if match[3] == "S" else lat), (-lon if match[6] == "W" else lon)
            comment, symbol = text[match.end():], text[match.end() - 1]
        else:  # formato compresso
            if len(text) < 13 or not re.match(r"[/\\A-Za-j]", text):
                return None
            lat = 90 - _base91(text[1:5]) / 380926
            lon = -180 + _base91(text[5:9]) / 190463
            comment, symbol = text[13:], text[9]
            # Stazione meteo: il vento sta nei due caratteri di rotta e velocità; si riscrive come nel formato esteso.
            if symbol == "_" and re.match(r"g[\d. ]{3}t", comment) and "!" <= text[10] <= "z" and (ord(text[12]) - 33) & 0x18 != 0x10:
                comment = f"{(ord(text[10]) - 33) * 4:03d}/{round((1.08 ** (ord(text[11]) - 33) - 1) * 1.150779):03d}{comment}"
    except ValueError:
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    comment = re.sub(r"\|[!-{]{4,14}\|", "", comment)  # telemetria compressa, illeggibile
    return Packet("position", sender, lat=lat, lon=lon, comment=comment.strip(), symbol=symbol)


def _mic_e(sender: str, destination: str, info: bytes) -> Optional[Packet]:
    """Mic-E: la latitudine sta nell'indirizzo di destinazione, la longitudine nel testo."""
    dest = destination.split("-")[0]
    if len(dest) != 6 or len(info) < 9:
        return None
    digits = ""
    for char in dest:
        if char.isdigit():
            digits += char
        elif "A" <= char <= "J":
            digits += str(ord(char) - ord("A"))
        elif "P" <= char <= "Y":
            digits += str(ord(char) - ord("P"))
        elif char in "KLZ":
            digits += "0"
        else:
            return None
    lat = int(digits[:2]) + (int(digits[2:4]) + int(digits[4:]) / 100) / 60
    if dest[3] < "P":
        lat = -lat
    if not 38 <= info[2] <= 97:
        return None
    degrees, minutes, hundredths = info[1] - 28, info[2] - 28, info[3] - 28
    if dest[4] >= "P":
        degrees += 100
    if 180 <= degrees <= 189:
        degrees -= 80
    elif 190 <= degrees <= 199:
        degrees -= 190
    if minutes >= 60:
        minutes -= 60
    if not (0 <= degrees <= 180 and 0 <= minutes < 60 and 0 <= hundredths < 100 and abs(lat) <= 90):
        return None
    lon = degrees + (minutes + hundredths / 100) / 60
    if dest[5] >= "P":
        lon = -lon
    comment = info[9:].decode("utf-8", errors="replace")
    comment = re.sub(r"^[>\]`']?(.{3}\})?", "", comment)  # tipo di apparato e quota
    return Packet("position", sender, lat=lat, lon=lon, comment="".join(c for c in comment if c.isprintable()).strip())
