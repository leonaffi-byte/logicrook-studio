# SPDX-License-Identifier: MPL-2.0
"""Tile grid of Spartan-3, 3E, 3A, 3AN and 3A DSP: which tile sits where, how the
wires of neighbouring cells join, and where a tile's bits are in the frames.

The layout rules are those that Project Combine published (0BSD), see
open_spartan3_tables.py. `Grid3` adds connectors of several kinds per side to the
generic grid of the Virtex route.
"""
from functools import lru_cache
import gzip
import json
from pathlib import Path

from open_virtex_grid import Grid, OPPOSITE

DATABASE = Path(__file__).resolve().parents[1] / "lib/open_spartan3.json.gz"
HEIGHT = 64
# Pads in the order of the IOB blocks of a pad tile: (cell of the tile, pad number in the cell).
PADS = {
    "IOB_S3_N2": [(0, 2), (0, 1), (0, 0), (1, 1), (1, 0)],
    "IOB_S3_S2": [(1, 2), (1, 1), (1, 0), (0, 1), (0, 0)],
    "IOB_S3_E1": [(0, 1), (0, 0)],
    "IOB_S3_W1": [(0, 0), (0, 1)],
    "IOB_S3E_N1": [(0, 2)],
    "IOB_S3E_N2": [(0, 1), (0, 0), (1, 2)],
    "IOB_S3E_N3": [(0, 1), (0, 0), (1, 2), (2, 1), (2, 0)],
    "IOB_S3E_N4": [(0, 1), (0, 0), (1, 2), (2, 1), (2, 0), (3, 1), (3, 0)],
    "IOB_S3E_S1": [(0, 2)],
    "IOB_S3E_S2": [(1, 1), (1, 0), (0, 2)],
    "IOB_S3E_S3": [(2, 1), (2, 0), (1, 2), (0, 1), (0, 0)],
    "IOB_S3E_S4": [(3, 1), (3, 0), (2, 2), (1, 1), (1, 0), (0, 1), (0, 0)],
    "IOB_S3E_E1": [(0, 2)],
    "IOB_S3E_E2": [(0, 1), (0, 0)],
    "IOB_S3E_E3": [(2, 2), (1, 2), (0, 1), (0, 0)],
    "IOB_S3E_E4": [(3, 2), (2, 1), (2, 0), (0, 1), (0, 0)],
    "IOB_S3E_W1": [(0, 2)],
    "IOB_S3E_W2": [(1, 1), (1, 0)],
    "IOB_S3E_W3": [(0, 2), (1, 2), (2, 1), (2, 0)],
    "IOB_S3E_W4": [(0, 2), (1, 1), (1, 0), (3, 1), (3, 0)],
    "IOB_S3A_N2": [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1)],
    "IOB_S3A_S2": [(1, 1), (1, 0), (0, 2), (0, 1), (0, 0)],
    "IOB_S3A_E4": [(3, 1), (3, 0), (2, 1), (2, 0), (1, 1), (1, 0), (0, 1), (0, 0)],
    "IOB_S3A_W4": [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0), (2, 1), (3, 0), (3, 1)],
}


@lru_cache(None)
def database(path=DATABASE):
    return json.loads(gzip.decompress(Path(path).read_bytes()))


class Grid3(Grid):
    def __init__(self, db, columns, rows):
        super().__init__({**db, "conns": {}}, columns, rows)
        self.db = db
        self.joints = {}
        for name, (passed, reflected) in db["conns"].items():
            forward = {a: (b, True) for a, b in zip(passed[::2], passed[1::2])}
            forward.update({a: (b, False) for a, b in zip(reflected[::2], reflected[1::2])})
            back = {}
            for a, b in zip(passed[::2], passed[1::2]):
                back.setdefault(b, []).append(a)
            mirror = {}
            for a, b in zip(reflected[::2], reflected[1::2]):
                mirror.setdefault(b, []).append(a)
            self.joints[name] = forward, back, mirror
        self.next = {side: {} for side in OPPOSITE}   # side: {cell: (joint, other cell)}
        self.behind = {}                              # cell: [(joint, cell that refers to it)]
        self.fans, self.tables = {}, {}

    def shared(self, kind, slot, other, place):
        return ()

    def join(self, cell, side, joint, other=None):
        self.next[side][cell] = self.joints[joint], other
        self.behind.setdefault(cell if other is None else other, []).append((self.joints[joint], cell, side))

    def pair(self, a, b, side, joint_a, joint_b):
        """Cell `b` is the next one from `a` in the direction `side`."""
        self.join(a, side, joint_a, b)
        self.join(b, OPPOSITE[side], joint_b, a)

    def resolve(self, cell, wire):
        key = cell * self.count + wire
        if key not in self.resolved:
            at, name = cell, wire
            while True:
                kind = self.kinds[name]
                if kind[0] == "regional":
                    at = self.regions[kind[1]].get(at)
                elif kind[0] in ("branch", "multi_branch"):
                    joint = self.next[kind[1]].get(at)
                    step = joint and joint[0][0].get(name)
                    if step:
                        name = step[0]
                        at = joint[1] if step[1] else at
                        continue
                break
            self.resolved[key] = None if at is None else at * self.count + name
        return self.resolved[key]

    def aliases(self, node):
        cell, wire = divmod(node, self.count)
        kind = self.kinds[wire]
        if kind[0] == "regional":
            return [(c, wire) for c in self.members.get((kind[1], cell), ())]
        result = [(cell, wire)]
        for cell, wire in result:
            table, others = self.fans.get(cell) or self.fan(cell)
            for k, name in table.get(wire, ()):
                result.append((others[k], name))
        return result

    def fan(self, cell):
        """({wire: [(k, its name in cell k of the list)]}, [cells that refer to this one]), when the grid is complete.

        Cells with the same kinds of neighbours share one table.
        """
        live = [(joint, other) for joint, other, side in self.behind.get(cell, ())
                if self.next[side].get(other, (0, -1))[1] in (cell, None)]
        key = tuple((id(joint), other == cell) for joint, other in live)
        if key not in self.tables:
            table = self.tables[key] = {}
            for k, ((_, back, mirror), other) in enumerate(live):
                for names in (back, mirror) if other == cell else (back,):
                    for wire, found in names.items():
                        table.setdefault(wire, []).extend((k, name) for name in found)
        self.fans[cell] = self.tables[key], [other for _, other in live]
        return self.fans[cell]


def pads_of(grid):
    """{pad name: (pad tile, its block, logic tile, its block)}"""
    logic = {(t.col, t.row): t for t in grid.tiles if t.kind.startswith("IOI")}
    result = {}
    for tile in grid.tiles:
        for k, (cell, n) in enumerate(PADS.get(tile.kind, ())):
            row, col = divmod(tile.cells[cell], grid.columns)
            side = tile.kind.split("_")[2][0]
            result[f"IOB_{side}{row if side in 'WE' else col}_{n}"] = tile, f"IOB[{k}]", logic[col, row], f"IOI[{n}]"
    return result


def pad_group(text):
    """'io triple 1' -> (3, 1): cells that share a pad tile, and the place of this one. (0, 0) without pads."""
    words = text.rpartition("io ")[2].split()
    size = {"single": 1, "double": 2, "triple": 3, "quad": 4}.get(words[0], 0) if words else 0
    return size, int(words[1]) if len(words) > 1 and size else 0


def columns_of(chip):
    """[(kind, pad position)] of each column, for example ('clb', 1) or ('bram 2', 0)."""
    result = []
    for text in chip["columns"]:
        kind, _, io = text.partition(" + io ")
        result.append((kind, pad_group("io " + io)[1] if io else None))
    return result


def spartan3_grid(device, db=None):
    db = db or database()
    chip = db["chips"][db["devices"][device]["chip"]]
    columns, rows = columns_of(chip), len(chip["rows"])
    cols, north, east, clk, mid = len(columns), rows - 1, len(columns) - 1, chip["clk"], rows // 2
    # `new`: file format and pads of the 3A families. `wide`: what they share with 3E, that is block RAM columns
    # four cells wide, clock managers between the logic, and clock buffers at the sides as well.
    dsp, long_lines, early = chip["kind"] == "spartan3adsp", chip["ll"], chip["kind"] == "spartan3e"
    wide = chip["kind"] != "spartan3"
    new = wide and not early
    g = Grid3(db, cols, rows)
    g.device, g.chip, g.clk, g.mid, g.new, g.wide = device, chip, clk, mid, new, wide
    kinds = [k for k, _ in columns]
    small = chip["clkv"] is None
    frames_of_column(g, kinds, small, long_lines or new)
    start, data = g.start, g.data
    top = 16 + HEIGHT * rows

    def main(col, row):
        return start[col], 16 + HEIGHT * row

    def side(col, row):
        return g.west if col == 0 else g.east, 16 + HEIGHT * row

    def edge(col, row):
        return start[col], top if row else 0 if new else 7

    has_int = set()

    def inter(kind, col, row):
        g.place(kind, col, row, [(col, row)], [main(col, row)])
        has_int.add((col, row))

    def logic(kind, col, row):
        g.place(kind, col, row, [(col, row)], [main(col, row)])

    # Clock managers. On Spartan-3A they take the place of logic cells.
    holes = set()

    def hole(col, row, width, height):
        holes.update((c, r) for c in range(col, col + width) for r in range(row, row + height))

    def manager(kind, col, row, west, up, root):
        """`west` and `up` tell on which side of its cell the block lies."""
        inter("INT_DCM", col, row)
        rects = [main(col, row)]
        first = [1, 2, 3] if up else [-3, -2, -1]
        last = [0, 1, 2, 3] if up else [-3, -2, -1, 0]
        rects += [main(col, row + d) for d in first] + [main(col + (-3 if west else 3), row + d) for d in last]
        g.place(kind, col, row, [(col, row)], rects)
        for name in ("DCM_CLKPAD", "DCM_BUS"):
            for cell in (g.cell(col, row), g.cell(*root)):
                if cell not in g.regions.get(name, ()):
                    g.region(name, cell, g.cell(*root))
    if early and chip["dcms"] == 2:
        for row, edge_row, low, name in ((1, 0, 1, "SE"), (north - 1, north, north - 4, "NE")):
            hole(clk - 1, low, 5, 4)
            inter("INT_DCM_S3E_DUMMY", clk - 1, row)
            manager("DCM_S3E_" + name, clk, row, False, name == "SE", (clk, edge_row))
    elif wide:
        if chip["dcms"] >= 4:
            hole(clk - 4, 1, 8, 4)
            manager("DCM_S3E_SW", clk - 1, 1, True, True, (clk - 1, 0))
            manager("DCM_S3E_SE", clk, 1, False, True, (clk, 0))
        hole(clk - 4, north - 4, 8, 4)
        manager("DCM_S3E_NW", clk - 1, north - 1, True, False, (clk - 1, north))
        manager("DCM_S3E_NE", clk, north - 1, False, False, (clk, north))
        if chip["dcms"] == 8 and early:
            hole(9, mid - 4, 4, 8)
            manager("DCM_S3E_WS", 9, mid - 1, False, False, (0, mid - 1))
            manager("DCM_S3E_WN", 9, mid, False, True, (0, mid))
            hole(east - 12, mid - 4, 4, 8)
            manager("DCM_S3E_ES", east - 9, mid - 1, True, False, (east, mid - 1))
            manager("DCM_S3E_EN", east - 9, mid, True, True, (east, mid))
        elif chip["dcms"] == 8:
            for col, root in ((3, 0), (east - 6, east)):
                hole(col, mid - 4, 4, 8)
                manager("DCM_S3E_WS", col, mid - 1, False, False, (root, mid - 1))
                manager("DCM_S3E_WN", col, mid, False, True, (root, mid))
    else:
        for col, kind in enumerate(kinds):
            if kind == "bram":
                real = col in (3, east - 3)
                for row in (0, north):
                    inter("INT_DCM" if real else "INT_DCM_S3_DUMMY", col, row)
                    if real:
                        logic("DCM_S3", col, row)
                        g.place("DCMCONN_N" if row else "DCMCONN_S", col, row, [(col, row)],
                                [main(col, row)] * len(db["tiles"]["DCMCONN_S"]["rects"]))

    # Block RAM and multipliers
    names = ["INT_BRAM_S3ADSP"] * 4 if dsp else \
        ["INT_BRAM_S3A_03", "INT_BRAM_S3A_12", "INT_BRAM_S3A_12", "INT_BRAM_S3A_03"] if new else \
        ["INT_BRAM_S3E" if early else "INT_BRAM_S3"] * 4
    first, last = chip["ram"] if early else (0, north)  # the rows below and above the block RAM
    for col, kind in enumerate(kinds):
        if kind != "bram":
            continue
        if early:
            hole(col, first, 4, last - first + 1)
            for c in (col + 1, col + 2, col + 3):
                g.pair(g.cell(c, first - 1), g.cell(c, last + 1), "N", "TERM_BRAM_N", "TERM_BRAM_S")
        for row in range(first + 1, last):
            if not early and (col, row) in holes:
                continue
            step = (row - first - 1) % 4
            inter(names[step], col, row)
            if dsp:
                inter("INT_BRAM_S3ADSP", col + 3, row)
            if step == 0:
                cells = [(col, row + k) for k in range(4)]
                g.place("BRAM_S3ADSP" if dsp else "BRAM_S3A" if new else "BRAM_S3E" if early else "BRAM_S3", col, row, cells,
                        [main(col, row + k) for k in range(4)] + [(data[col], 16 + HEIGHT * row)])
                if dsp:
                    g.place("DSP", col + 3, row, [(col + 3, row + k) for k in range(4)],
                            [main(col + 3, row + k) for k in range(4)])
    for col, kind in enumerate(kinds):
        if kind == "clb" or early and kind != "io":
            for row in range(1, north):
                if (col, row) not in holes:
                    inter("INT_CLB", col, row)
                    logic("CLB", col, row)

    # Corners and pads
    tail = g.tail = "S3A" if new else "S3E" if early else "S3"
    for name, col, row in (("SW", 0, 0), ("SE", east, 0), ("NW", 0, north), ("NE", east, north)):
        inter("INT_CLB", col, row)
        g.place(f"CNR_{name}_{tail}", col, row, [(col, row)], [side(col, row)])
    g.place("RANDOR_INIT", 0, north, [], [main(0, north)])
    for col, (kind, position) in enumerate(columns):
        if kind == "io" or (not wide and kind != "clb"):
            continue
        for name, row in (("S", 0), ("N", north)):
            inter("INT_IOI_S3A_SN" if new else "INT_IOI_" + tail, col, row)
            logic(f"IOI_S3A_{name}" if new else "IOI_" + tail, col, row)
            if position == 0:
                size = pad_group(chip["columns"][col])[0]
                g.place(f"IOB_{tail}_{name}{size}", col, row, [(col + k, row) for k in range(size)],
                        [edge(col + k, row) for k in range(size)])
            g.place("RANDOR", col, row, [], [main(col, row)])
    for row in range(1, north):
        for name, col in (("W", 0), ("E", east)):
            inter("INT_IOI_S3A_WE" if new else "INT_IOI_" + tail, col, row)
            logic("IOI_S3A_WE" if new else "IOI_" + tail, col, row)
            size, position = pad_group(chip["rows"][row])
            if position == 0:
                g.place(f"IOB_{tail}_{name}{size}", col, row, [(col, row + k) for k in range(size)],
                        [side(col, row + k) for k in range(size)])
    connect(g, kinds, has_int, long_lines, dsp)
    clocks(g, kinds, small, top)
    if long_lines:
        for col in range(cols):
            if not kinds[col].startswith("bram "):
                a, b = g.split_v[col]
                half = len(chip["hclk"]) // 2
                g.place("LLV_S3E" if early else "LLV_S3A", col, b, [(col, a), (col, b)],
                        [(start[col], half), (start[col], top + 11 + half)] if early else [(start[col], top + 8)])
        for row in range(rows):
            a, b = g.split_h[row]
            g.place("LLH" if early else "LLH_S_S3A" if row == 0 else "LLH_N_S3A" if row == north else "LLH", b, row, [(a, row), (b, row)],
                    [(g.spine, 16 + HEIGHT * row)])
    return g


def frames_of_column(g, kinds, small, wide):
    """Frame addresses: type 0 is the clock spine, the pad columns and the logic columns,
    type 1 the block RAM contents, type 2 the wires beside them."""
    frames, major = [(0, 0, m) for m in range(2 if small else 4 if wide else 3)], 1
    g.clkv, g.spine, g.start, g.data = 0, 0 if small else 2, {}, {}

    def add(kind, count):
        nonlocal major
        first = len(frames)
        frames.extend((kind, major, m) for m in range(count))
        major += 1
        return first
    g.west = add(0, 2)
    for col, kind in enumerate(kinds):
        if not kind.startswith("bram"):
            g.start[col] = add(0, 19)
    g.east = add(0, 2)
    ram = [col for col, kind in enumerate(kinds) if kind == "bram"]
    major = 0
    for col in ram:
        g.data[col] = add(1, 76)
    major = 0
    for col in ram:
        g.start[col] = add(2, 19)
    for col, kind in enumerate(kinds):
        if kind.startswith("bram "):
            step = int(kind[5:])
            g.start[col] = g.data[col - step] + (step - 1) * 19
    g.far = [t << 26 | a << 16 | m if g.new else t << 25 | a << 17 | m << 9 for t, a, m in frames]
    g.frames, g.frame_bits = len(frames), 32 + HEIGHT * g.rows


def connect(g, kinds, has_int, long_lines, dsp):
    """Join each cell with its neighbours, and the wires that turn round at the edges."""
    north, east, mid, clk = g.rows - 1, g.columns - 1, g.mid, g.clk
    for col in range(g.columns):
        g.join(g.cell(col, 0), "S", "TERM_S")
        g.join(g.cell(col, north), "N", "TERM_N")
    for row in range(g.rows):
        g.join(g.cell(0, row), "W", "TERM_W")
        g.join(g.cell(east, row), "E", "TERM_E")
    g.split_v, g.split_h = {}, {}
    if long_lines:
        for col in range(g.columns):
            if kinds[col].startswith("bram "):
                continue
            a, b = mid - 1, mid
            while (col, a) not in has_int:
                a -= 1
            while (col, b) not in has_int:
                b += 1
            name = "LLV_CLK_WE_S3E_" if col in (0, east) and g.chip["kind"] != "spartan3a" else "LLV_"
            g.pair(g.cell(col, a), g.cell(col, b), "N", name + "N", name + "S")
            g.split_v[col] = a, b
        for row in range(g.rows):
            a, b = clk - 1, clk
            while (a, row) not in has_int:
                a -= 1
            while (b, row) not in has_int:
                b += 1
            name = "LLH_DCM_S3ADSP_" if dsp and row in (2, 3, 4, north - 4, north - 3, north - 2) else "LLH_"
            g.pair(g.cell(a, row), g.cell(b, row), "E", name + "E", name + "W")
            g.split_h[row] = a, b
    elif g.wide and not g.new:
        for col in (0, east):
            g.pair(g.cell(col, mid - 1), g.cell(col, mid), "N", "CLK_WE_S3E_N", "CLK_WE_S3E_S")
    if not g.wide:
        for _, _, row in g.chip["hclk"]:
            if row not in (mid, g.rows):
                for col in range(g.columns):
                    g.pair(g.cell(col, row - 1), g.cell(col, row), "N", "BRKH_S3_N", "BRKH_S3_S")
    if dsp:
        for col, kind in enumerate(kinds):
            if kind == "dsp":
                for row in (0, north):
                    g.pair(g.cell(col, row), g.cell(col + 1, row), "E", "DSPHOLE_E", "DSPHOLE_W")
        for col in (3, east - 6):
            for row in (mid - 1, mid):
                g.pair(g.cell(col, row), g.cell(col + 4, row), "E", "DSPHOLE_E", "DSPHOLE_W")
            for row in (mid - 4, mid - 3, mid - 2, mid + 1, mid + 2, mid + 3):
                g.pair(g.cell(col - 1, row), g.cell(col + 4, row), "E", "HDCM_E", "HDCM_W")
    lines = [([(c, r) for c in range(g.columns)], "W", "E") for r in range(g.rows)] + \
        [([(c, r) for r in range(g.rows)], "S", "N") for c in range(g.columns)]
    for line, back, ahead in lines:
        before = None
        for place in line:
            if place not in has_int:
                continue
            cell = g.cell(*place)
            if before is not None and cell not in g.next[back]:
                g.pair(before, cell, ahead, "PASS_" + ahead, "PASS_" + back)
            before = None if cell in g.next[ahead] else cell
    if g.new:
        for col, kind in enumerate(kinds):
            if kind.startswith("bram "):
                g.next["N"].pop(g.cell(col, 0), None)
                g.next["S"].pop(g.cell(col, north), None)


def clocks(g, kinds, small, top):
    """Clock tiles and the regions in which clock wires are one piece of metal."""
    north, east, mid, clk = g.rows - 1, g.columns - 1, g.mid, g.clk
    spine = lambda row: (g.spine, 16 + HEIGHT * row)
    main = lambda col, row: (g.start[col], 16 + HEIGHT * row)
    side = lambda col, row: (g.west if col == 0 else g.east, 16 + HEIGHT * row)
    reach, tail = 4 if g.wide else 1, g.tail
    for name, row, end in (("S", 0, 0), ("N", north, top)):
        g.place(f"CLK_{name}_{tail}", clk, row, [(c, row) for c in range(clk - reach, clk + reach)],
                [spine(row), (g.spine, end)])
    if g.wide:
        for name, col in (("W", 0), ("E", east)):
            g.place(f"CLK_{name}_{tail}", col, mid, [(col, r) for r in range(mid - 4, mid + 4)],
                    [main(col, mid - 1), main(col, mid)] + [side(col, mid + d) for d in (-2, -1, 0, 1)])
    else:
        for cell in range(g.columns * g.rows):
            row, col = divmod(cell, g.columns)
            g.region("DCM_BUS", cell, g.cell(clk - 1 if col < clk else clk, row))
            g.region("DCM_CLKPAD", cell, g.cell(clk, row))
    for cell in range(g.columns * g.rows):
        g.region("GLOBAL", cell, g.cell(clk, mid))
    quarters = [clk - 1, clk] if small else g.chip["clkv"]
    for col in range(g.columns):
        quarter = quarters[col >= clk]
        single = g.new and kinds[col].startswith("bram ")
        for index, (row, low, high) in enumerate(g.chip["hclk"]):
            for r in range(low, high):
                g.region("LEAF", g.cell(col, r), g.cell(col, row if single or r >= row else row - 1))
                g.region("HCLK", g.cell(col, r), g.cell(quarter, mid - 1 if row < mid else mid))
            back = len(g.chip["hclk"]) - index - 1
            bit = (11 if g.new else 0) + index if row <= mid else top + (11 if g.new or g.chip["ll"] else 12) + back
            g.place("HCLK_UNI" if single else "HCLK", col, row, [(col, row - 1), (col, row)], [(g.start[col], bit)])
    if small:
        g.place("CLKC_50A", clk, mid, [(clk - 1, mid), (clk, mid)], [spine(mid - 1)])
    else:
        for k, col in enumerate(quarters):
            g.place("CLKQC_S3E" if g.wide else "CLKQC_S3", col, mid, [(col, mid - 1), (col, mid)],
                    [(g.clkv + k, 16 + HEIGHT * (mid - 1)), (g.clkv + k, 16 + HEIGHT * mid)])
