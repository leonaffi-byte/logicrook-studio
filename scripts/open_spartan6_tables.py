#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Extract Spartan-6 devices, bonds, routing and cell bits of Project Combine's 0BSD text database."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re

REV = "234343d23e737e57f2727630e19008b509d7d522"
SHA = "013c6f0d3a3b7c1be6a345e522f8e0ad1f23ae1d5627b40c89dfb066358e46d9"
# These models already have a route through Silinx. They stay in the data as test devices.
OTHER = re.compile(r"X[CA]6SLX(4|9|16|45)$")
SLICE = re.compile(r"[A-D]6LUT|PRECYINIT|CYINIT|MUX_[A-D](CY0|OUT)|MUX_FF[A-D]|FF_\w+|FF[A-D]_SRINIT")
OLOGIC = ("ENABLE", "FFO_RANK1_BYPASS", "FFT_RANK1_BYPASS", "MUX_O", "MUX_T")
STANDARDS = ("LVCMOS33", "LVCMOS25", "LVCMOS18", "LVCMOS15", "LVCMOS12", "LVTTL")


def section(text, head, indent):
    return text.split(head + " {\n", 1)[1].split("\n" + "\t" * indent + "}", 1)[0]


def bits(text, height=64):
    """Field positions, most significant first. Negative numbers are inverted bits."""
    return [~v if inv else v for inv, f, b in re.findall(r"(!?)MAIN(?:\[\d+\])?\[(\d+)\]\[(\d+)\]", text)
            for v in [height * int(f) + int(b)]]


def choices(lines):
    return {k: int(v, 2) for k, v in re.findall(r"(\S+) = 0b([01]+)", lines)}


def find(tile, head):
    """Bits of the first line that starts with head, and its choices if it has any."""
    line = tile.split("\t" + head + " @", 1)[1]
    field, rest = line.split("\n", 1)
    group = choices(rest.split("}", 1)[0]) if field.endswith("{") else {}
    return bits(field), group


def chip_data(body):
    cols, rows = [], []
    for line in section(body, "\tcolumns", 1).splitlines():
        kind, *extra = [w.strip(" \t,") for w in line.partition("//")[0].split("+")]
        io = {"s": "", "n": ""}
        for word in extra:
            _, side, *part = word.split("_")
            io[side] = {"": "io", "inner": "i", "outer": "o"}[part[0] if part else ""]
        cols.append([kind, io["s"], io["n"]])
    for line in section(body, "\trows", 1).splitlines():
        line = line.partition("//")[0].strip(" \t,")
        if line:
            rows.append(("w" if "io_w" in line else "") + ("e" if "io_e" in line else ""))
    n, width = len(rows), len(cols)
    clk = [c[0] for c in cols].index("clexl_clk")
    assert n % 32 == 0 or n == 80
    # Cells without general routing, cells without logic, and the edges where horizontal wires turn back.
    ints, sites, east, west = [], [[clk, clk+1, n//2, n//2+1]], [], []

    def hole(x0, x1, y0, y1, margin=(0, 0)):
        ints.append([x0, x1, y0, y1])
        sites.append([x0-margin[0], x1+margin[1], y0, y1])
        east.append([x0-1, y0, y1])
        west.append([x1, y0, y1])

    if m := re.search(r"\tgts (\w+) X(\d+)(?:, X(\d+))?;", body):
        kind, a, b = m[1], int(m[2]), m[3] and int(m[3])
        hole(a-1, a+2, n-32, n-16, (1, 1))
        for low in ([False, True] if kind == "quad" else [False]):
            near, far = ((0, 8), (8, 16)) if low else ((n-8, n), (n-16, n-8))
            hole(a-6, a+5, *near)
            hole(a-4, a+3, *far, (1, 1))
            if b is not None:
                hole(b-4, b+7, *near)
                hole(b-2, b+6, *far, (1, 1))
    for x, (_, s, t) in enumerate(cols):
        if s:
            sites.append([x, x+1, 0, 2])
        if t:
            sites.append([x, x+1, n-2, n])
    half = {64: ([8], [24]), 80: ([8], [24]), 128: ([8, 40], [24, 56]), 192: ([8, 40, 72], [24, 56, 88])}[n]
    dcm = half[0] + [n-16-y for y in reversed(half[0])]
    pll = half[1] + [n+16-y for y in reversed(half[1])]
    for y in dcm + pll:
        sites.append([clk, clk+1, y-1, y+1])
    return dict(cols=cols, rows=rows, clk=clk, ints=ints, sites=sites, east=east, west=west, dcm=dcm, pll=pll)


def blocks(text):
    """Pins and settings of the block RAM halves and the DSP cell. Both are four cells high.

    Pins are [row, wire]. Settings are [[row, bit], ...] with the most significant bit first and negative
    numbers for inverted bits.
    """
    result = {}
    for tile, names in (("BRAM", ("BRAM[0]", "BRAM[1]")), ("DSP", ("DSP",))):
        body = section(text, "tile_class " + tile, 2)
        result[tile] = []
        for name in names:
            bel, pins, attrs = section(body, f"bel {name}", 3), {}, {}

            def place(field):
                return [[int(row), ~v if inv else v] for inv, row, f, b in
                        re.findall(r"(!?)MAIN\[(\d+)\]\[(\d+)\]\[(\d+)\]", field) for v in [64*int(f) + int(b)]]

            for attr, field, group in re.findall(r"attribute (\w+) @([^;\n{]+)(?:;| \{\n([^}]+)\})", bel):
                if not attr.startswith("DATA") or "WIDTH" in attr:
                    attrs[attr] = [place(field), {k.lstrip("_"): v for k, v in choices(group).items()}]
            for pin, row, wire, inv in re.findall(
                    r"(?:input|output) (\S+) = \^?CELL\[(\d)\]\.([^; ]+)(?: @(\S+))?;", bel):
                pins[pin] = [int(row), wire.replace("OUT_BEL", "OUT")]
                if inv:
                    attrs["INV." + pin] = [place(inv), {}]
            assert all(field for field, _ in attrs.values())
            result[tile].append([pins, attrs])
            if tile == "BRAM":
                # The contents are regular: 512 words from the top down, 16 data bits below 2 parity bits.
                base = 9360 if name == "BRAM[0]" else 144
                for key, size, low in (("DATA", 16, 0), ("DATAP", 2, 16)):
                    field = re.search(rf"attribute {key} @\[([^\]].*)\];", bel)[1]
                    found = [int(b) for b in reversed(re.findall(r"DATA\[0\]\[(\d+)\]", field))]
                    assert found == [base + 18*(511-w) + low + b for w in range(512) for b in range(size)]
    return result


def count(chip, off):
    """Slices, 18 Kbit block RAMs and multipliers that a model really has."""
    def free(x, y):
        return not any(a <= x < b and c <= y < d for a, b, c, d in chip["sites"])
    height = len(chip["rows"])
    clb = sum(free(x, y) for x, c in enumerate(chip["cols"]) if c[0].startswith("cle") and x not in off["clb"]
              for y in range(height))
    ram, dsp = (sum(free(x, y) and [x, y//16] not in off[kind] for x, c in enumerate(chip["cols"])
                    if c[0].startswith(kind) for y in range(0, height, 4)) for kind in ("bram", "dsp"))
    return 2*clb, ram, dsp


def devices(text):
    chips = {name: chip_data(section(text, "chip " + name, 0)) for name in re.findall(r"^chip (\w+)", text, re.M)}
    bonds, models, packages, rows = {}, {}, {}, []
    for name in re.findall(r"^bond (\w+)", text, re.M):
        bonds[name] = {pin: [side, int(pos), int(i)] for pin, side, pos, i in
                       re.findall(r"pin (\w+) = IOB_([WESN])(\d+)_(\d);", section(text, "bond " + name, 0))}
    for name in re.findall(r"^device (\w+)", text, re.M):
        dev, model = section(text, "device " + name, 0), name.upper()
        chip = re.search(r"chip (\w+);", dev)[1]
        off = dict(clb=[int(x) for x in re.findall(r"disabled clb X(\d+);", dev)],
                   **{kind: [[int(x), int(r)] for x, r in re.findall(rf"disabled {kind} X(\d+) REG(\d+);", dev)]
                      for kind in ("bram", "dsp")})
        ident = int(re.search(r"device_data IDCODE = 0b([01]{32});", dev)[1], 2)
        models[model] = dict(chip=chip, id=ident, off=off["clb"], off_blocks=off["bram"] + off["dsp"])
        slices, ram, dsp = count(chips[chip], off)
        for pkg, bond in re.findall(r"bond (\w+) = (BOND\d+);", dev):
            part = model + "-" + pkg.upper()
            packages[part] = bond
            speeds = re.findall(rf"combo {pkg} -(\w+);", dev)
            assert speeds and bonds[bond]
            if not OTHER.match(model):
                rows.append(["Spartan-6", model, part, pkg.upper(), 4*slices, len(bonds[bond]), 16, ram, dsp,
                             ",".join(speeds)])
    return chips, bonds, models, packages, rows


def clocks(text):
    """Dedicated path from the clock pads through the center buffers to the leaves of each row."""
    # Rows and columns of the cells of the four edge tiles. The base is the center cell on that edge.
    cells = dict(W=[(0, j-2) for j in range(6)], E=[(0, j-2) for j in range(6)],
                 S=[(0, 1), (0, 0), (1, 1), (1, 0)], N=[(0, 0), (0, -1), (1, 0), (1, -1)])
    result = dict(pads={}, buffers=[], muxes=[], rows={}, leaves={})
    for side, place in cells.items():
        tile = section(text, "tile_class CLK_" + side, 2)
        pads = []
        for k in range(8):
            head, = re.findall(rf"\t(mux CELL\[\d\]\.DIVCLK_CLKC\[{k}\]) @", tile)
            field, group = find(tile, head)
            (source, code), = [(s, c) for s, c in group.items() if "OUT_CLKPAD_I" in s]
            cell, iob = map(int, re.fullmatch(r"CELL\[(\d)\]\.OUT_CLKPAD_I\[(\d)\]", source).groups())
            pads.append([*place[cell], iob, field, code])
        result["pads"][side] = pads
    tile = section(text, "tile_class CLKC", 2)
    for k in range(16):
        field, group = find(tile, f"mux N.IMUX_BUFG[{k}]")
        result["muxes"].append([field, {s[5]: c for s, c in group.items() if s.startswith("EDGE_")}])
        assert all(s.endswith(f"DIVCLK_CLKC[{k%8}]") for s in group if s.startswith("EDGE_"))
        bel = section(tile, f"bel BUFGMUX[{k}]", 3)
        # Select is unrouted and reads high. The inverter bit at zero turns it into I0.
        assert re.search(r"input S = \^N\.IMUX_LOGICIN\[\d+\] @!MAIN", bel)
        result["buffers"].append(int(re.search(r"input I0 = N\.IMUX_BUFG\[(\d+)\];", bel)[1]))
        assert f"output O = N.GCLK[{k}];" in bel
    assert sorted(result["buffers"]) == list(range(16))
    tile = section(text, "tile_class HCLK_ROW", 2)
    for side in "WE":
        result["rows"][side] = [[f, g[f"W.GCLK[{i}]"]] for i in range(16)
                                for f, g in [find(tile, f"mux {side}.HCLK_ROW[{i}]")]]
    tile = section(text, "tile_class HCLK", 2)
    for half in "SN":
        result["leaves"][half] = [bits(re.search(
            rf"progbuf {half}\.HCLK\[{i}\] = N\.HCLK_ROW\[{i}\] @(\S+);", tile)[1], 16)[0] for i in range(16)]
    return result


def bels(text, kind, want):
    tile = section(text, "tile_class " + kind, 2)
    result = {}
    for name in re.findall(r"\bbel (\S+) \{", tile):
        allowed = want.get(name.partition("[")[0])
        if not allowed:
            continue
        body = section(tile, "bel " + name, 3)
        pins, attrs = {}, {}
        for attr, field, group in re.findall(r"attribute (\w+) @([^;\n{]+)(?:;| \{\n([^}]+)\})", body):
            if allowed is True or (attr in allowed if isinstance(allowed, tuple) else allowed.fullmatch(attr)):
                attrs[attr] = [bits(field), choices(group)]
        for pin, wire, inv in re.findall(r"(?:input|output) (\w+) = \^?(\S+?)(?: @(\S+))?;", body):
            pins[pin] = wire.replace("OUT_BEL", "OUT")
            if inv:
                attrs[pin] = [bits(inv), {}]
        result[name] = [pins, attrs]
    return result


def extract(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError(f"expected databases/spartan6.txt at {REV}")
    text = raw.decode()
    chips, bonds, models, packages, rows = devices(text)
    db = dict(chips=chips, bonds=bonds, models=models, packages=packages, mux={}, pads={}, bel={}, links={},
              clocks=clocks(text))
    # IO cells use other codes and some other sources. A null entry has no mux there.
    for key, kind in (("mux", "INT"), ("pads", "INT_IOI")):
        body = section(text, "tile_class " + kind, 2)
        found = {name: [bits(field), choices(group)] for name, field, group in
                 re.findall(r"mux (\S+) @(.*) \{\n([^}]+)\}", body)}
        assert all(len(set(group.values())) == len(group) for _, group in found.values())
        db[key] = found if key == "mux" else {
            name: found.get(name) for name in db["mux"] if found.get(name) != db["mux"][name]}
        assert set(found) <= set(db["mux"])
        db["buffers"] = dict(re.findall(r"permabuf (\S+) = (\S+);", body))
    for side in "WESN":
        for kind in ("PASS", "TERM"):
            body = section(text, f"connector_class {kind}_{side}", 2)
            db["links"][kind + side] = dict(re.findall(r"(?:pass|reflect) (\S+) = (\S+);", body))
    for kind in ("CLEXL", "CLEXM"):
        db["bel"][kind] = bels(text, kind, dict(SLICE=SLICE))
    for kind in ("IOI_WE", "IOI_SN"):
        db["bel"][kind] = bels(text, kind, dict(ILOGIC=("ENABLE", "I_DELAY_ENABLE"), OLOGIC=OLOGIC))
    db["bel"]["IOB"] = bels(text, "IOB", dict(IOB=True))
    db["blocks"] = blocks(text)
    # Settings that every published image has, with or without a design.
    corner, side = section(text, "tile_class CNR_SW", 2), section(text, "tile_class CNR_SE", 2)
    row, frame, bit = map(int, re.search(r"attribute REG_BG @\[.*CLK\[(\d+)\]\[(\d)\]\[(\d+)\]\];", text).groups())
    db["blank"] = dict(
        dcm=[row-8, 64*frame+bit],
        sw=[b for name, value in (("VBG_SLOPE_OPTIONS", 12), ("VGG_SLOPE_OPTIONS", 8))
            for i, b in enumerate(reversed(find(corner, "attribute " + name)[0])) if value >> i & 1],
        se=find(side, "attribute GLUTMASK_IOB")[0])
    assert "attribute GLUTMASK_IOB @MAIN[0]" in side
    db["drive"] = {}
    slow = choices(section(text, "row SLEW_SLOW", 2))
    for name in STANDARDS:
        db["drive"][name] = {ma: dict(choices(section(text, f"row {name}_{ma}", 2)), **slow)
                             for ma in re.findall(rf"\trow {name}_(\d+) ", text)}
    return db, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "lib")
    args = ap.parse_args()
    db, rows = extract(args.database)
    with (args.out / "open_spartan6.tsv").open("w", encoding="ascii", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow("family device part package luts ios clocks block_rams multipliers speeds".split())
        writer.writerows(rows)
    with (args.out / "open_spartan6.json.gz").open("wb") as f:
        with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as out:
            out.write(json.dumps(db, sort_keys=True, separators=(",", ":")).encode())


if __name__ == "__main__":
    main()
