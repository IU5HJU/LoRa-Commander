#!/usr/bin/env python3
"""Crea lora_commander/data/comuni.csv (nome;provincia;lat;lon) da IT.zip di GeoNames.

    curl -O https://download.geonames.org/export/dump/IT.zip
    python3 tools/comuni.py IT.zip lora_commander/data/comuni.csv
Dati GeoNames, licenza CC BY 4.0: https://www.geonames.org
"""
import io
import sys
import zipfile


def main(source: str, target: str) -> None:
    towns, names = {}, {}
    with zipfile.ZipFile(source) as archive:
        for line in io.TextIOWrapper(archive.open("IT.txt"), "utf-8"):
            f = line.rstrip("\n").split("\t")
            code, province = f[12], f[11]
            if f[7] not in ("ADM3", "PPLA3", "PPLA2", "PPLA", "PPLC") or not code or len(province) != 2:
                continue
            names.setdefault((code, province), set()).add(f[1])
            if f[6] == "P" or (code, province) not in towns:  # meglio il centro abitato che il centro del territorio
                towns[code, province] = (float(f[4]), float(f[5]))
    rows = sorted(f"{name};{province};{towns[code, province][0]:.4f};{towns[code, province][1]:.4f}"
                  for (code, province), group in names.items() for name in group)
    with open(target, "w", encoding="utf-8") as out:
        out.write("# Comuni italiani, da GeoNames (https://www.geonames.org), licenza CC BY 4.0\n" + "\n".join(rows) + "\n")
    print(len(towns), "comuni,", len(rows), "nomi")


if __name__ == "__main__":
    main(*sys.argv[1:3])
