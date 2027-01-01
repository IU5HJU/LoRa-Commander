#!/usr/bin/env python3
"""Crea lora_commander/data/aeroporti.csv (codice;nome;lat;lon;quota in metri) da airports.csv di OurAirports: Europa e Mediterraneo.

    curl -O https://davidmegginson.github.io/ourairports-data/airports.csv
    python3 tools/aeroporti.py airports.csv lora_commander/data/aeroporti.csv
Dati OurAirports, di pubblico dominio: https://ourairports.com/data/
"""
import csv
import re
import sys


def main(source: str, target: str) -> None:
    rows = []
    with open(source, encoding="utf-8") as file:
        for a in csv.DictReader(file):
            if re.fullmatch(r"(?:[LE][A-Z]|DA|DT|GM|HL)[A-Z]{2}", a["ident"]) and a["type"] in ("large_airport", "medium_airport"):
                name = (a["municipality"] or a["name"]).split("(")[0].replace(";", ",").strip()
                name = {"Rome": "Roma"}.get(name, name)
                rows.append(f"{a['ident']};{name};{float(a['latitude_deg']):.4f};{float(a['longitude_deg']):.4f};{round(float(a['elevation_ft'] or 0) * 0.3048)}")
    with open(target, "w", encoding="utf-8") as out:
        out.write("# Aeroporti, da OurAirports (https://ourairports.com/data/), pubblico dominio\n" + "\n".join(sorted(rows)) + "\n")
    print(len(rows), "aeroporti")


if __name__ == "__main__":
    main(*sys.argv[1:3])
