# SPDX-License-Identifier: MPL-2.0
"""Virtex-II geometry from Project Combine public/virtex2/src/{expand,expanded,iob}.rs."""
from functools import lru_cache
import gzip
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from open_spartan3_grid import Grid3
from open_virtex_grid import OPPOSITE

DATABASE = Path(__file__).resolve().parents[1] / "lib/open_virtex2.json.gz"
# Successive pairs give cell and IOI number in IOB order. ALT and CLK use the same order.
ORDER = dict(NW2="030201001110", NE2="030213121110", EN2="131211100100", ES2="131203020100",
             SE2="131211100100", SW2="131203020100", WS2="000102031213", WN2="000110111213",
             NW1="020100", NE1="030201", SE1="020100", SW1="030201")


@lru_cache(None)
def database():
    return json.loads(gzip.decompress(DATABASE.read_bytes()))


def geometry(device, db):
    chip = db["chips"][db["devices"][device]["chip"]]
    cols, rows = len(chip["columns"]), len(chip["rows"])
    g = Grid3(db, cols, rows)
    g.device, g.chip, g.clk, g.mid, g.new = device, chip, chip["clk"], rows // 2, False
    g.start, g.far = {}, []
    g.ram = [c for c, name in enumerate(chip["columns"]) if name.startswith("bram")]
    g.double = db["devices"][device]["data"]["DOUBLE_GRESTORE"] == "true"

    def add(bank, major, count):
        start = len(g.far)
        g.far.extend(bank << 25 | major << 17 | m << 9 for m in range(count))
        return start
    add(0, 0, 4)
    g.west = add(0, 1, 4)
    major = 2
    for c in range(cols):
        if c not in g.ram:
            g.start[c] = add(0, major, 22)
            major += 1
    g.east = add(0, major, 4)
    g.data = {c: add(1, i, 64) for i, c in enumerate(g.ram)}
    for i, c in enumerate(g.ram):
        g.start[c] = add(2, i, 22)
    g.frames, g.frame_bits = len(g.far), 32 + 80 * rows
    return g


def virtex2_grid(device, db=None):
    g = geometry(device, db or database())
    chip, clk, north, east = g.chip, g.clk, g.rows - 1, g.columns - 1
    family = "V2P" if chip["kind"] == "virtex2p" else "V2"
    top = 16 + 80 * g.rows
    g.pads, g.brams, holes, border = {}, 0, set(), set()

    def main(c, r):
        return g.start[c], 16 + 80 * r

    def term(c, r, side):
        if side in "WE":
            return (g.west if c == 0 else g.east), 16 + 80 * r
        return g.start[c], top if r else 4

    def bridge(a, b, side):
        g.pair(g.cell(*a), g.cell(*b), side, "PPC_" + side, "PPC_" + OPPOSITE[side])
        for x, y, end in ((a, b, side), (b, a, OPPOSITE[side])):
            # The vertical turnarounds occupy the adjacent row inside the hole.
            offset = {"N": 1, "S": -1}.get(end, 0)
            g.place("PPC_TERM_" + end, *x, [x, y], [main(x[0], x[1] + offset)])

    for x, end, y, limit in chip["ppc"]:
        for c in range(x, end):
            for r in range(y, limit):
                (border if c in (x, end - 1) or r in (y, limit - 1) else holes).add((c, r))
        for r in range(y + 1, limit - 1):
            bridge((x, r), (end - 1, r), "E")
        for c in range(x + 1, end - 1):
            bridge((c, y), (c, limit - 1), "N")

    logic = {}
    for c, name in enumerate(chip["columns"]):
        for r in range(g.rows):
            if (c, r) in holes:
                continue
            pos = c, r

            def single(kind):
                return g.place(kind, c, r, [pos], [main(c, r)])
            if pos in border:
                single("INT_PPC")
            elif c in g.ram:
                gt = "gt" in name and min(r, north - r) <= 4
                if r in (0, north):
                    single("INT_GT_CLKPAD" if gt else "INT_DCM_" + family)
                    side = "N" if r else "S"
                    if gt:
                        ys = [r] + list(range(north - 4, north) if r else range(1, 5))
                        g.place("GIGABIT_" + side, c, r, [(c, y) for y in ys], [main(c, y) for y in ys])
                        for y, tag in zip(ys, ("_CLKPAD", "0", "123", "123", "123")):
                            g.place("INTF_GT_" + side + tag, c, y, [(c, y)], [main(c, y)])
                    else:
                        edge = term(c, r, side)
                        g.place("DCM_" + family, c, r, [pos], [main(c, r), edge])
                    g.place("DCMCONN_" + side, c, r, [pos], [term(c, r, side)])
                else:
                    single("INT_PPC" if gt else "INT_BRAM")
                    if not gt and r % 4 == 1:
                        g.brams += 1
                        cells = [(c, r + k) for k in range(4)]
                        g.place("BRAM", c, r, cells,
                                [main(*xy) for xy in cells] + [(g.data[c], 16 + 80 * r)])
            elif c in (0, east) and r in (0, north):
                single("INT_CNR")
            elif c in (0, east) or r in (0, north):
                kind = "IOI"
                if name.endswith("clock 1"):
                    kind += "_CLK_N" if r else "_CLK_S"
                single("INT_" + kind)
                logic[pos] = single(kind)
            else:
                single("INT_CLB")
                single("CLB")
            cell = g.cell(c, r)
            for side, adjacent in (("W", (c - 1, r)), ("S", (c, r - 1))):
                if min(adjacent) >= 0 and adjacent not in holes:
                    g.pair(cell, g.cell(*adjacent), side, "PASS_" + side, "PASS_" + OPPOSITE[side])

    for side, fixed in (("S", 0), ("N", north), ("W", 0), ("E", east)):
        vertical = side in "WE"
        for i, name in enumerate(chip["rows"] if vertical else chip["columns"]):
            c, r = (fixed, i) if vertical else (i, fixed)
            g.join(g.cell(c, r), side, "TERM_" + side)
            g.place("TERM_" + side, c, r, [(c, r)], [term(c, r, side)])
            if "io " not in name or name.endswith(" 1"):
                continue
            group, direction, *flags = name.split("io ")[1].split()
            count = 2 if group == "double" else 1
            key = side + direction.upper() + str(count)
            suffix = "_CLK" if "clock" in flags else "_ALT" if "alt" in flags else ""
            cells = [(fixed, i + j) if vertical else (i + j, fixed) for j in range(count)]
            tile = g.place(f"IOB_{family}_{key}{suffix}", c, r, cells, [term(x, y, side) for x, y in cells])
            for k, (slot, pin) in enumerate(zip(ORDER[key][::2], ORDER[key][1::2])):
                addr = f"IOB_{side}{i + int(slot)}_{pin}"
                g.pads[addr] = tile, f"IOB[{k}]", logic[cells[int(slot)]], f"IOI[{pin}]"

    for side, row, bit in (("S", 0, 0), ("N", north, top)):
        g.place("CLK_" + side, clk, row, [(clk - 1, row), (clk, row)], [(0, 16 + 80 * row), (0, bit)])
    for i, (row, lo, hi) in enumerate(chip["hclk"]):
        kind = "HROW_S" if row == 1 else "HROW_N" if row == north else "HROW"
        g.place(kind, clk, row, [(clk - 1, row), (clk, row)],
                [(0, max(0, min(top, 16 + 80 * r))) for r in range(row - 2, row + 2)])
        bit = i if row <= g.mid else top + 12 + len(chip["hclk"]) - i - 1
        for c in range(g.columns):
            g.place("HCLK", c, row, [(c, row - 1), (c, row)], [(g.start[c], bit)])
            root = clk - int(c < clk)
            for r in range(lo, hi):
                at = g.cell(c, r)
                g.region("GLOBAL", at, g.cell(clk, g.mid))
                g.region("HCLK", at, g.cell(root, row))
                g.region("LEAF", at, g.cell(c, row - int(r < row)))
                for k in ("DCM_BUS", "DCM_CLKPAD"):
                    g.region(k, at, g.cell(root, r))
    return g
