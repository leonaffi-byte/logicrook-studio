#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Extract a compact subset of Project Combine siliconblue.txt (0BSD)."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re

REVISION = "234343d23e737e57f2727630e19008b509d7d522"
DIGEST = "903b2b029032684ba4b1204965d62938a014d708e128ddd68e185cfdeca77d18"
LIB = Path(__file__).resolve().parents[1] / "lib"
# L-Series 2.42 and P-Series 1.31, Table 2. QFN84 has ball-style names
# in the pinned database, so omit it. LP1K is an independent test target.
PACKAGES = {
    "iCE65L01": "CB81 CB121 CB132 VQ100",
    "iCE65L04": "CB132 CB196 CB284 VQ100",
    "iCE65P04": "CB121 CB196 CB284",
    "iCE65L08": "CB132 CB196 CB284",
    "iCE40LP1K": "CM49",
}
IO = r"D0X(\d+)Y(\d+)\.IOI\[(\d)\]"


def fields(spec):
    # Combine prints bit vectors most significant element first.
    return [64*int(f)+int(b) for f, b in re.findall(r"MAIN\[(\d+)\]\[(\d+)\]", spec)][::-1]


def extract_tile(body):
    mux, buf, attr = {}, [], {}
    for dest, spec, options in re.findall(r"mux (\S+) @([^\n]+) \{([^}]+)\}", body):
        choices = {s: int(v, 2) for s, v in re.findall(r"(\S+) = 0b([01]+),", options)}
        assert fields(spec) and 0 in choices.values()
        mux[dest] = [fields(spec), choices]
    for dest, src, spec in re.findall(r"progbuf (\S+) = (\S+) @([^;]+);", body):
        bit, = fields(spec)
        buf.append([dest, src, bit])
    for bel, text in re.findall(r"bel (\S+) \{(.*?)\n\t\t\t\}", body, re.S):
        for key, spec in re.findall(r"attribute (\w+) @([^;\n{]+)", text):
            attr[f"{bel}.{key}"] = [fields(spec), spec.startswith("!")]
    return dict(mux=mux, buf=buf, attr=attr)


def generate(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError(f"Use siliconblue.txt from {REVISION}")
    text = raw.decode()

    def block(kind, name):
        return re.search(rf"^{kind} {name} \{{(.*?)^\}}", text, re.M | re.S)[1]

    tiles = dict(re.findall(r"^\t\ttile_class (\w+) \{(.*?)^\t\t\}", text, re.M | re.S))
    keep = r"PLB_(?:L04|L08|P01)|IOI_[NEWS]_L0[48]|IOB_[NEWS]_(?:L0[148]|P0[14])|INT_BRAM|COLBUF_(?:L01|IO_[WE])"
    db = dict(tiles={k: extract_tile(v) for k, v in tiles.items() if re.fullmatch(keep, k)},
              chips={}, passes={}, roots={}, ram={})
    for direction, body in re.findall(r"connector_class PASS_(\w) \{([^}]+)\}", text):
        for dst, src in re.findall(r"pass (\S+) = (\S+);", body):
            db["passes"][dst] = [direction, src]
    for name in ("L04", "L08"):
        root = tiles["GB_ROOT_" + name]
        db["roots"][name] = {i: [int(bank), int(f), int(b)] for i, bank, f, b in re.findall(
            r"GLOBAL_ROOT\[(\d)\] @\[CLK\[(\d)\]\[(\d+)\]\[(\d)\]", root)}
        assert len(db["roots"][name]) == 8
    for name in ("L04", "P01"):
        ram = tiles["BRAM_" + name]
        ports = {port: [int(row), wire.replace("_OPTINV", "")] for port, row, wire in
                 re.findall(r"(?:input|output) (\S+) = CELL\[(\d)\]\.(\S+);", ram)}
        init = [int(f)*16+int(b) for f, b in re.findall(r"DATA\[(\d+)\]\[(\d+)\]", ram)]
        assert sorted(init) == list(range(4096))
        db["ram"][name] = dict(ports=ports, init=init[::-1])
    rows = ["family\tdevice\tpart\tpackage"]
    for model, packages in PACKAGES.items():
        dev = block("device", model)
        chip = block("chip", re.search(r"chip (\w+);", dev)[1])
        x, y = [int(re.search(k + r" (\d+);", chip)[1]) for k in ("columns", "rows")]
        bram = list(map(int, re.findall(r"X(\d+)", re.search(r"cols_bram (.*);", chip)[1])))
        sites = re.findall(r"iob " + IO + r" = D0X(\d+)Y(\d+)\.IOB\[(\d)\]", chip)
        physical = {tuple(map(int, p[:3])): list(map(int, p[3:])) for p in sites}
        reserved = {tuple(map(int, p)) for p in re.findall(r"io CFG_\w+ = " + IO, chip)}
        gb = {i: list(map(int, p)) for i, *p in re.findall(r"io GB_IN(\d) = " + IO, chip)}
        root = re.search(r"special GB_ROOT \{([^}]+)\}", chip)[1]
        ingress = [list(map(int, loc)) for loc in re.findall(r"cell D0X(\d+)Y(\d+);", root)]
        # GB_ROOT cell order is SE, NE, EN, WN, NW, SW, WS, ES.
        # Each index uses the corresponding cell's IMUX_IO_EXTRA at zero.
        assert len(ingress) == 8
        pins = {}
        db["chips"][model.upper()] = dict(x=x, y=y, bram=bram, gb=gb, pins=pins, ingress=ingress,
            colbuf=[list(map(int, m)) for m in re.findall(r"row_colbuf Y(\d+) = Y(\d+)\.\.Y(\d+);", chip)])
        for package in packages.split():
            bond = block("bond", re.search(rf"bond {package} = (\w+);", dev)[1])
            pads = {}
            for ball, *p in re.findall(r"pin (\w+) = " + IO + r"\.PAD;", bond):
                loc = tuple(map(int, p))
                if loc in physical and loc not in reserved:
                    pads[ball] = [*loc, *physical[loc]]
            assert pads and len({tuple(p[:3]) for p in pads.values()}) == len(pads)
            pins[package] = pads
            if model.startswith("iCE65"):
                for speed in ("T" if model == "iCE65P04" else "LT"):
                    for temp in "CI":
                        rows.append(f"iCE65\t{model}\t{model.upper()}F-{speed}{package}{temp}\t{package}")
    result = io.BytesIO()
    with gzip.GzipFile(fileobj=result, mode="wb", compresslevel=9, mtime=0) as stream:
        stream.write(json.dumps(db, sort_keys=True, separators=(",", ":")).encode())
    return {"tsv": ("\n".join(rows) + "\n").encode(), "json.gz": result.getvalue()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for ext, data in generate(args.database).items():
        dest = LIB / ("open_ice65." + ext)
        if args.check:
            if dest.read_bytes() != data:
                raise SystemExit(f"Stale {dest}")
        else:
            dest.write_bytes(data)

