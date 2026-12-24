#!/usr/bin/env python3
"""Regenerate the XC7VX485T and XQ7VX485T package bonds using the pinned Project Combine and X-Ray data."""
import argparse
import csv
import hashlib
from pathlib import Path
import re
import urllib.request

import artix7_io
from open_xc7 import PART

ROOT = Path(__file__).resolve().parents[1]
DEVICE = "XC7VX485T"


def render(raw, db):
    maps = artix7_io.io_maps(raw, with_position=True, models=r"x[cq]7vx485t")
    body = re.search(r"^device xc7vx485t \{\n(.*?)^\}", raw.decode("utf-8"), re.M | re.S)
    combos = re.findall(r"combo (\w+) (-\w+);", body[1])
    catalog = sorted((DEVICE + pkg + grade).upper() for pkg, grade in combos)
    parts = (db / "mapping/parts.yaml").read_bytes()
    package = db / PART / "package_pins.csv"
    if (hashlib.sha256(parts).hexdigest() != "56ccd07b6358fc95a549dbd342537fbb1f1643090752d7037e8ce53ad8729fc8"
            or hashlib.sha256(package.read_bytes()).hexdigest() !=
            "231cdd26627298bf7958aa7beec29c616004c8b859cd3a019c6c3c67515f74db"):
        raise ValueError("Unexpected Virtex-7 database revision")
    reference = re.findall(r"^(xc7vx485t\w+-\w+):", parts.decode("ascii"), re.M)
    if (not catalog or catalog != sorted(code.upper() for code in reference)
            or {pkg.upper() for pkg, _ in combos} != {pkg for dev, pkg in maps if dev == DEVICE}):
        raise ValueError("Project Combine and X-Ray disagree on XC7VX485T parts")

    # X-Ray names the commercial reference only. Require identical die,
    # interposer, IDCODE and bond objects for each qualified package. Do
    # not derive any speed suffix by substitution.
    text = raw.decode("utf-8")
    qualified = re.search(r"^device xq7vx485t \{\n(.*?)^\}", text, re.M | re.S)[1]
    for key in ("chip", "interposer"):
        expected = re.search(rf"\b{key} (\w+);", body[1])[1]
        if re.search(rf"\b{key} (\w+);", qualified)[1] != expected:
            raise ValueError(f"Different XQ7VX485T {key}")
    for dev in ("xc7vx485t", "xq7vx485t"):
        match = re.search(rf"^device_data {dev} \{{\n\s*IDCODE:D0 = 0b([01]+);", text, re.M)
        if not match or int(match[1], 2) != 0x03687093:
            raise ValueError(f"Invalid IDCODE for {dev}")
    for pkg, bond in re.findall(r"bond (\w+) = (BOND\d+);", qualified):
        if f"bond ffg{pkg[2:]} = {bond};" not in body[1]:
            raise ValueError(f"Incompatible XQ7VX485T bond for {pkg}")
    qcodes = []
    for pkg, grade in re.findall(r"combo (\w+) (-\w+);", qualified):
        if ("XQ7VX485T", pkg.upper()) not in maps:
            raise ValueError(f"Missing XQ7VX485T package {pkg}")
        qcodes.append(("XQ7VX485T" + pkg + grade).upper())

    # FFG1761 brings out the whole die. Cross-check every reference bond before
    # joining the other packages to physical sites on (bank, position in bank).
    reference = maps[DEVICE, "FFG1761"]
    sites = {}
    with package.open(encoding="ascii", newline="") as stream:
        for row in csv.DictReader(stream):
            if not row["site"].startswith("IOB_"):
                continue
            location = row["bank"], str(int(row["site"].split("Y")[1]) % 50)
            if reference.get(row["pin"]) != location or location in sites:
                raise ValueError(f"Disagreement at {row['pin']}")
            sites[location] = row["site"]
    if len(sites) != 700 or len(reference) != len(sites) or len(set(sites.values())) != len(sites):
        raise ValueError("Incomplete reference package")

    pins = ["package\tpin\tsite"]
    for (_, pkg), bonds in sorted(maps.items()):
        if len(bonds) != len(set(bonds.values())) or not set(bonds.values()) <= sites.keys():
            raise ValueError(f"Inconsistent bonds for {pkg}")
        pins.extend(f"{pkg}\t{ball}\t{sites[position]}" for ball, position in sorted(bonds.items()))
    codes = ["device\tpart", *(f"{DEVICE}\t{code}" for code in catalog)]
    codes.extend(f"XQ7VX485T\t{code}" for code in sorted(qcodes))
    return {"open_xc7.tsv": "\n".join(codes) + "\n", "open_xc7_pins.tsv": "\n".join(pins) + "\n"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True, help="the installed open Virtex-7 kit")
    parser.add_argument("--source", type=Path, help="offline copy of the pinned virtex7.txt")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.source:
        raw = args.source.read_bytes()
    else:
        with urllib.request.urlopen(artix7_io.SOURCE, timeout=60) as stream:
            raw = stream.read()
    for filename, table in render(raw, args.toolchain / "db/virtex7").items():
        target = ROOT / "lib" / filename
        if args.check:
            if target.read_text(encoding="ascii") != table:
                raise SystemExit(f"Stale Virtex-7 index {target}")
        else:
            target.write_bytes(table.encode("ascii"))
        print(f"{filename} has {len(table.splitlines())-1} entries")


if __name__ == "__main__":
    main()
