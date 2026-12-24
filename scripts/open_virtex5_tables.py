#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Extract Virtex-5 and shared device tables of Project Combine's 0BSD text database."""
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
SHA = "17b65e5d9ae3a4edcd42c0133ec3becb7f6ae698548c5717e2bd6661c98aaeac"
PART = "XC5VLX110T-FF1136"


def section(text, head, indent):
    return text.split(head + " {\n", 1)[1].split("\n" + "\t" * indent + "}", 1)[0]


def bits(text, height=64):
    # Project Combine prints both enum fields and vectors most significant first.
    return [~v if inv else v for inv, f, b in re.findall(r"(!?)MAIN\[(\d+)\]\[(\d+)\]", text)
            for v in [height * int(f) + int(b)]]


def choices(lines):
    return {k: int(v, 2) for k, v in re.findall(r"(\S+) = 0b([01]+)", lines)}


def io_sites(chip, n):
    """Invert ExpandedDevice::get_io_info at each non-hole I/O pair."""
    cols, mid, height = chip["cols"], chip["mid"], chip["height"]
    cfg = cols.index("cfg")
    west = cols.index("io")
    banks = {4: [7, 5], 6: [7, 9, 5], 8: [7, 11, 9, 5],
             10: [7, 11, 13, 9, 5], 12: [7, 11, 15, 13, 9, 5]}
    sites = {}
    for x, kind in enumerate(cols):
        if kind not in ("io", "cfg"):
            continue
        for y in range(height):
            if n == 5:
                r = (y - mid) // 20
                if x == cfg:
                    if -60 <= y-mid < 60 and not (-30 <= y-mid < -10 or 10 <= y-mid < 30):
                        continue
                    bank = (-2*r-2 if r <= -4 else 2*r-1 if r >= 3 else -2*r if r < 0 else 1+2*r)
                else:
                    bank = (9-4*r if r < 0 else 11+4*r) + int(x != west)
                index = y % (10 if bank <= 4 else 20)
            elif x != cfg:
                bank = banks[chip["regs"]][y//32] + int(x != west)
                index = y % 32
            else:
                lo, hi = chip["iob"]
                if y < lo or y >= hi or mid-8 <= y < mid+8:
                    continue
                if y < lo+8 or y >= hi-8:
                    bank, index = (4 if y < mid else 3), y % 8
                else:
                    bank = 2 if y < mid else 1
                    near = y < lo+24 if y < mid else y >= hi-24
                    index = y % 8 if mid-16 <= y < mid+16 else y % 16 + (8 if near else 24)
            for i in (0, 1):
                assert (bank, 2*index+i) not in sites
                sites[bank, 2*index+i] = [x, y, i]
    return sites


def devices(text, n):
    chips, packages, rows = {}, {}, []
    refs = Path(__file__).resolve().parents[1] / f"results/open-virtex{n}/references.csv"
    with refs.open() as f:
        references = list(csv.DictReader(f))
    for ref in references:
        model = ref["device"]
        dev = section(text, "device " + model.lower(), 0)
        body = section(text, "chip " + re.search(r"chip (\w+);", dev)[1], 0)
        cols = re.findall(r"^\t\t(io|clblm|clbll|bram|dsp|cfg|gt)\b", body, re.M)
        regs = int(re.search(r"regs (\d+);", body)[1])
        center = int(re.search(r"reg_cfg REG(\d+)", body)[1])
        assert f"reg_clk REG{center}\n" in body + "\n"
        holes = [list(map(int, a)) for a in re.findall(r"ppc X(\d+):X(\d+) Y(\d+):Y(\d+)", body)]
        size = 4*n
        mid, height = center*size, regs*size
        chip = chips[model] = dict(cols=cols, regs=regs, center=center, mid=mid, height=height,
                                  holes=holes, id=int(ref["idcode"], 16), park=int(ref["park_far"], 16))
        chips[model]["ram_holes"] = [
            [int(x), int(y), int(y) + (10 if kind == "emac" else 40)]
            for group, x in re.findall(r"bram \+ hard \{([^}]*)\}, // X(\d+)", body)
            for kind, y in re.findall(r"(pcie|emac) Y(\d+)", group)]
        if n == 4:
            chip["dcm"] = list(map(int, re.findall(r"dcm Y(\d+)", body)))
            chip["sysmon"] = list(map(int, re.findall(r"sysmon Y(\d+)", body)))
            cfg = chip["dcm"] + list(map(int, re.findall(r"ccm Y(\d+)", body)))
            chip["iob"] = [max(y for y in cfg if y < mid)+4, min(y for y in cfg if y >= mid)]
        else:
            chip["iob"] = [mid-30, mid+30]
        sites = io_sites(chip, n)
        def count(kind):
            return sum(height - sum(t-b for l, r, b, t in holes if l <= x < r)
                       for x, col in enumerate(cols) if col.startswith(kind))
        luts = count("clb") * 8
        brams = (count("bram") - 40*body.count("pcie Y") - 10*body.count("emac Y")) // n
        for pkg, bond in re.findall(r"bond (\w+) = (BOND\d+);", dev):
            part = model + "-" + pkg.upper()
            pads = packages[part] = {pin: sites[int(bank), int(i)] for pin, bank, i in
                                    re.findall(r"pin (\w+) = IOB_(\d+)_(\d+);", section(text, "bond " + bond, 0))}
            assert pads and len(set(map(tuple, pads.values()))) == len(pads)
            speeds = re.findall(rf"combo {pkg} -(\d+);", dev)
            assert speeds
            rows.append([f"Virtex-{n}", model, part, pkg.upper(), luts, len(pads), 32, brams, ",".join(speeds)])
        assert ref["part"] in packages
    return chips, packages, rows


def clock_tables(text, n):
    """Encode only the dedicated CLKPAD -> I0 path and its row enables."""
    height = 320//n
    bufg = section(text, "tile_class CLK_BUFG", 2)
    hrow = section(text, "tile_class CLK_HROW", 2)
    horizontal = section(text, "tile_class HCLK", 2)
    result = {}
    def position(s):
        if s.startswith("HCLK"):
            return [-1, bits(s.replace("HCLK", "MAIN"), 32)[0]]
        row, minor, bit = map(int, re.findall(r"\d+", s))
        return [row, minor*height+bit]

    def select(tile, mux, src):
        fields, group = tile.split("mux " + mux + " @", 1)[1].split("}", 1)[0].split(" {")
        value = choices(group)[src]
        locs = re.findall(r"(?:MAIN|HCLK)(?:\[\d+\])+", fields)
        return [position(loc) for i, loc in enumerate(reversed(locs)) if value >> i & 1]

    def support(tile, wire):
        line, = [line for line in tile.splitlines() if "wire_support " in line and wire in line.split("@")[0]]
        return line.split("@")[1]

    if n == 4:
        result["global_term"] = bits(support(section(text, "tile_class CLK_TERM", 2), "GCLK[0]"), 80)
        result["row_term"] = bits(support(section(text, "tile_class HCLK_TERM", 2), "HCLK_ROW[0]"), 32)
    for side in "SN":
        iob = section(text, "tile_class CLK_IOB_" + side, 2)
        for slot in range(2):
            g = (16 if side == "N" else 0) + slot
            bel = section(bufg, f"bel BUFGCTRL[{g}]", 3)
            mux = re.search(r"input I0 = (\S+);", bel)[1]
            lane = 2*slot
            cell = 0 if side == "S" else 2*n
            assert f"pass IMUX_BUFG_I[{lane}] = IMUX_BUFG_O[{lane}];" in text
            ctrl = select(bufg, mux, f"CELL[{cell}].IMUX_BUFG_I[{lane}]")
            if n == 4:
                # ML401 also enables the common I0/I1 and OUT_BUFG support bits.
                for wire in (mux, f"CELL[8].OUT_BUFG[{g}]"):
                    ctrl.extend(position(loc) for loc in re.findall(r"MAIN(?:\[\d+\])+", support(bufg, wire)))
            for name in ("CE0", "S0", "IGNORE1", "PRESELECT_I0"):
                loc = re.search(rf"(?:input|attribute) {name} .*?@!?(\S+);", bel)[1]
                ctrl.append(position(loc))
            pads = [select(iob, f"CELL[0].IMUX_BUFG_O[{lane}]", f"CELL[{i}].OUT_CLKPAD")
                    for i in range(16 if n == 4 else 10)]
            enable = position(re.search(rf"progbuf W.GCLK_BUF\[{g}\] = W.GCLK\[{g}\] @(\S+);", hrow)[1])
            rows = {}
            for h in ([3, 2] if n == 4 else [0, 1]):
                for direction in "WE":
                    rows[direction+str(h)] = [enable] + select(hrow, f"{direction}.HCLK_ROW[{h}]", f"W.GCLK_BUF[{g}]")
            result[side+str(slot)] = dict(ctrl=ctrl, pads=pads, rows=rows)
    result["horizontal"] = {i: bits(loc, 32)[0] for i, loc in
                            re.findall(r"progbuf HCLK\[(\d+)\] = HCLK_ROW\[\d+\] @(\S+);", horizontal)}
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
        raise ValueError(f"expected databases/virtex5.txt at {REV}")
    text = raw.decode()
    chips, packages, rows = devices(text, 5)
    db = dict(chips=chips, packages=packages, rows=rows, mux={}, links={}, bel={},
              clocks=clock_tables(text, 5),
              drive={k: choices(section(text, "row " + k + "_12", 2)) for k in ("LVCMOS25", "LVCMOS33")})
    inter = section(text, "tile_class INT", 2)
    for name, field, body in re.findall(r"mux (\S+) @(.*) \{\n([^}]+)\}", inter):
        db["mux"][name] = [bits(field), choices(body)]
    assert len(db["mux"]) == 172
    db["buffers"] = dict(re.findall(r"permabuf (\S+) = (\S+);", inter))
    for kind in ("PASS_W", "PASS_E", "PASS_S", "PASS_N", "INT_BUFS_E", "INT_BUFS_W"):
        db["links"][kind] = dict(re.findall(r"pass (\S+) = (\S+);", section(text, "connector_class " + kind, 2)))
    extract_bels(db, text, ("CLBLL", "CLBLM", "IO"), 64)
    db["dsp"] = dsp_tables(text, 5)
    db["ram"] = ram_table(text, 5)
    return db


def extract_bels(db, text, kinds, height):
    for kind in kinds:
        tile = section(text, "tile_class " + kind, 2)
        for name in re.findall(r"\bbel (\S+) \{", tile):
            body = section(tile, "bel " + name, 3)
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
    output(extract(args.database), 5, args.out)


if __name__ == "__main__":
    main()
