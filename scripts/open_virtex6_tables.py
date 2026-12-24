#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Extract Virtex-6 and shared device tables of Project Combine's 0BSD text database."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_virtex5_block_tables import dsp_tables, ram_table

REV = "234343d23e737e57f2727630e19008b509d7d522"
SHA = "54027585a9a90b86d542e782b93fd07debfd5cc3e68042ce2d1c2df872cda1f5"
PART = "XC6VLX240T-FF1156"


def section(text, head, indent):
    return text.split(head + " {\n", 1)[1].split("\n" + "\t" * indent + "}", 1)[0]


def bits(text, height=64):
    # Project Combine prints both enum fields and vectors most significant first.
    return [~v if inv else v for inv, f, b in re.findall(r"(!?)MAIN\[(\d+)\]\[(\d+)\]", text)
            for v in [height * int(f) + int(b)]]


def choices(lines):
    return {k: int(v, 2) for k, v in re.findall(r"(\S+) = 0b([01]+)", lines)}


def devices(text):
    chips, packages, rows = {}, {}, []
    for model in re.findall(r"^device (\w+) ", text, re.M):
        dev = section(text, "device " + model, 0)
        body = section(text, "chip " + re.search(r"chip (\w+);", dev)[1], 0)
        cols = re.findall(r"^\t\t(io|clblm|clbll|bram|dsp|cfg|gt)\b", body, re.M)
        regs = int(re.search(r"regs (\d+);", body)[1])
        center = int(re.search(r"reg_cfg REG(\d+)", body)[1])
        assert f"reg_clk REG{center}" in body
        mid, height = center*40, regs*40
        cfg = cols.index("cfg")
        holes = [[cfg-6, cfg, mid-40, mid+40]]
        for row in re.findall(r"pcie Y(\d+)", body):
            x = int(re.search(r"bram \+ hard \{[^}]*\}, // X(\d+)", body)[1])
            holes.append([x-3, x+1, int(row), int(row)+20])
        ident = choices(section(text, "device_data " + model, 0))["IDCODE:D0"]
        model = model.upper()
        chips[model] = dict(cols=cols, regs=regs, center=center, mid=mid, height=height,
                            holes=holes, id=ident, park=0xef8000)
        chips[model]["ram_holes"] = [
            [int(x), int(y), int(y) + (10 if kind == "emac" else 20)]
            for group, x in re.findall(r"bram \+ hard \{([^}]*)\}, // X(\d+)", body)
            for kind, y in re.findall(r"(pcie|emac) Y(\d+)", group)]
        sites = {}
        west = [x for x in range(cfg) if cols[x] == "io"]
        east = [x for x in range(cfg, len(cols)) if cols[x] == "io"]
        for x, base in [*zip(reversed(west), [25, 15]), *zip(east, [35, 45])]:
            for y in range(height):
                sites[base+y//40-center, y%40] = [x, y, y%2]
        def count(kind):
            return sum(height - sum(t-b for l, r, b, t in holes if l <= x < r)
                       for x, col in enumerate(cols) if col.startswith(kind))
        luts = count("clb") * 8
        brams = (count("bram") - 10*body.count("emac Y")) // 5
        for pkg, bond in re.findall(r"bond (\w+) = (BOND\d+);", dev):
            part = model + "-" + pkg.upper()
            pads = packages[part] = {pin: sites[int(bank), int(i)] for pin, bank, i in
                                    re.findall(r"pin (\w+) = IOB_(\d+)_(\d+);", section(text, "bond " + bond, 0))}
            assert pads and len(set(map(tuple, pads.values()))) == len(pads)
            speeds = re.findall(rf"combo {pkg} -(\w+);", dev)
            assert speeds
            rows.append(["Virtex-6", model, part, pkg.upper(), luts, len(pads), 32, brams, ",".join(speeds)])
    return chips, packages, rows


def clocks(text):
    """Extract the first two southern BUFGCTRLs, their GIOB inputs and two leaf clocks."""
    bufg = section(text, "tile_class CLK_BUFG_S", 2)
    cmt = section(text, "tile_class CMT", 2)
    hclk = section(text, "tile_class HCLK", 2)

    def locations(line):
        return [[int(row) if row else -1, int(m)*(64 if row else 32)+int(b)]
                for row, m, b in re.findall(r"(?:MAIN\[(\d+)\]|HCLK)\[(\d+)\]\[(\d+)\]", line)]

    def select(tile, name, src):
        loc, group = tile.split("mux " + name + " @", 1)[1].split("}", 1)[0].split(" {")
        n = choices(group)[src]
        return [p for i, p in enumerate(reversed(locations(loc))) if n >> i & 1]

    def bit(tile, name):
        line, = [l for l in tile.splitlines() if l.strip().startswith(name + " ")]
        pos, = locations(line)
        return pos

    pads = {}
    for side, base in (("S", -3), ("N", 1)):
        tile = section(text, "tile_class CLK_BUFG_" + side, 2)
        for lane, direction, index in re.findall(
                r"permabuf CELL\[0\].GIOB\[(\d+)\] = IO_([WE])\[(\d+)\].OUT_CLKPAD;", tile):
            pads[direction+str(base+2*int(index))] = int(lane)
    assert len(pads) == 8
    result = dict(pads=pads, slots=[])
    for g in range(2):
        h, leaf = 11-g, 7-g
        bel = section(bufg, f"bel BUFGCTRL[{g}]", 3)
        ctrl = [bit(bel, "input " + name) for name in ("S0", "CE0", "IGNORE1")]
        ctrl.append(bit(bel, "attribute CREATE_EDGE"))
        assert "attribute PRESELECT_I0 @!" in bel
        mux = re.search(r"input I0 = (\S+);", bel)[1]
        inputs = [ctrl + select(bufg, mux, f"CELL[0].GIOB[{i}]") for i in range(8)]
        rows, leaves = {}, {}
        for side in "WE":
            bel = section(cmt, f"bel BUFHCE_{side}[{h}]", 3)
            rows[side] = [bit(cmt, f"progbuf CELL[20].GCLK_CMT[{g}]"),
                          bit(cmt, f"progbuf CELL[20].HCLK_CMT_{side}[{h}]"),
                          bit(bel, "input CE"), bit(bel, "attribute ENABLE")]
            rows[side] += select(cmt, f"CELL[20].IMUX_BUFHCE_{side}[{h}]", f"CELL[20].GCLK_CMT[{g}]")
        for half in "SN":
            tile = hclk.replace("MAIN[", "HCLK[")
            leaves[half] = [bit(tile, f"progbuf N.HCLK_BUF[{h}]")]
            leaves[half] += select(tile, f"{half}.LCLK[{leaf}]", f"N.HCLK_BUF[{h}]")
        result["slots"].append(dict(inputs=inputs, rows=rows, leaves=leaves, leaf=leaf))
    return result


def output(db, n, folder):
    base = folder / f"open_virtex{n}"
    rows = db.pop("rows")
    with base.with_suffix(".tsv").open("w", encoding="ascii", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow("family device part package luts ios clocks block_rams speeds".split())
        writer.writerows(rows)
    with base.with_suffix(".json.gz").open("wb") as f:
        with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as out:
            out.write(json.dumps(db, sort_keys=True, separators=(",", ":")).encode())


def extract(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError(f"expected databases/virtex6.txt at {REV}")
    text = raw.decode()
    chips, packages, rows = devices(text)
    db = dict(chips=chips, packages=packages, rows=rows, mux={}, links={}, bel={},
              clocks=clocks(text),
              drive={k: choices(section(text, "row " + k + "_12", 2)) for k in ("LVCMOS25",)})
    inter = section(text, "tile_class INT", 2)
    for name, field, body in re.findall(r"mux (\S+) @(.*) \{\n([^}]+)\}", inter):
        db["mux"][name] = [bits(field), choices(body)]
    db["buffers"] = dict(re.findall(r"permabuf (\S+) = (\S+);", inter))
    for kind in ("PASS_W", "PASS_E", "PASS_S", "PASS_N"):
        db["links"][kind] = dict(re.findall(r"pass (\S+) = (\S+);", section(text, "connector_class " + kind, 2)))
    extract_bels(db, text, ("CLBLL", "CLBLM", "IO"), 64)
    db["dsp"] = dsp_tables(text, 6)
    db["ram"] = ram_table(text, 6)
    return db


def extract_bels(db, text, kinds, height):
    for kind in kinds:
        tile = section(text, "tile_class " + kind, 2)
        for name in re.findall(r"\bbel (\S+) \{", tile):
            body = section(tile, "bel " + name, 3)
            if kind == "IO":
                # Each supported I/O BEL uses the corresponding half of the two-row tile.
                i = name[-2]
                body = body.replace(f"MAIN[{i}]", "MAIN").replace(f"CELL[{i}].", "")
            attrs = {}
            for attr, field, group in re.findall(r"attribute (\w+) @([^;\n{]+)(?:;| \{\n([^}]+)\})", body):
                attrs[attr] = [bits(field, height), choices(group)]
            pins = {}
            for pin, wire, inv in re.findall(r"(?:input|output) (\w+) = \^?(\S+?)(?: @(\S+))?;", body):
                pins[pin] = wire.replace("OUT_BEL", "OUT").replace("_TMIN", "")
                if inv:
                    attrs[pin] = [bits(inv, height), {}]
            db["bel"][kind.lower() + "." + name] = [pins, attrs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--database", required=True, type=Path)
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "lib")
    args = ap.parse_args()
    output(extract(args.database), 6, args.out)


if __name__ == "__main__":
    main()
