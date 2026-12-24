# SPDX-License-Identifier: MPL-2.0
"""Tile grid of the Virtex generation: which tile sits where, which wires of
neighbouring cells are the same metal, and where a tile's bits are in the frames.

`Grid` is generic. It works from a list of placed tiles, cell connections and
clock regions. `virtex_grid` fills it in for Spartan-II, Spartan-IIE, Virtex and
Virtex-E with the layout rules that Project Combine published (0BSD).
"""
from functools import lru_cache
import gzip
import json
from pathlib import Path

DATABASE = Path(__file__).resolve().parents[1] / "lib/open_virtex.json.gz"
SIDES = "WESN"
OPPOSITE = {"W": "E", "E": "W", "S": "N", "N": "S"}


@lru_cache(None)
def database(path=DATABASE):
    return json.loads(gzip.decompress(Path(path).read_bytes()))


class Tile:
    """One placed tile. `rects` holds (first frame, first bit) for each bit rectangle.
    `own` maps wire numbers to nodes for multiplexers that share a name with another tile's."""
    __slots__ = ("kind", "col", "row", "cells", "rects", "own")

    def __init__(self, kind, col, row, cells, rects):
        self.kind, self.col, self.row, self.cells, self.rects = kind, col, row, cells, rects
        self.own = {}

    def __repr__(self):
        return f"{self.kind} X{self.col}Y{self.row}"


class Grid:
    def __init__(self, db, columns, rows):
        self.db, self.columns, self.rows = db, columns, rows
        self.count = len(db["wires"])
        self.index = {w: i for i, w in enumerate(db["wires"])}
        self.kinds = [db["kinds"][k].split() for k in db["kind"]]
        self.tiles, self.at, self.parked = [], {}, []
        self.links = {side: {} for side in SIDES}
        self.passes, self.taps = {}, {}
        for side, flat in db["conns"].items():
            self.passes[side] = dict(zip(flat[::2], flat[1::2]))
            back = self.taps[side] = {}
            for a, b in zip(flat[::2], flat[1::2]):
                back.setdefault(b, []).append(a)
        self.regions, self.members = {}, {}
        self.holes, self.resolved = set(), {}
        self.private, self.same = {}, {}
        self.frame_bits, self.frames, self.far = 0, 0, []

    def cell(self, col, row):
        return row * self.columns + col

    def place(self, kind, col, row, cells, rects=(), parked=False):
        """A parked tile exists on the die but the maker's tools never use it."""
        tile = Tile(kind, col, row, [self.cell(*c) for c in cells], list(rects))
        info = self.db["tiles"][kind]
        if len(info["cells"]) != len(cells) or len(info["rects"]) != len(tile.rects):
            raise ValueError(f"wrong shape for {tile}")
        if parked:
            self.parked.append(tile)
            return tile
        self.tiles.append(tile)
        for slot, cell in enumerate(tile.cells):
            here = self.at.setdefault(cell, [])
            for other, place in here:
                for number in self.shared(kind, slot, other.kind, place):
                    node = self.columns * self.rows * self.count + len(self.private)
                    tile.own[number], self.private[node] = node, (tile, number)
            here.append((tile, slot))
        return tile

    def shared(self, kind, slot, other, place):
        """Wires with a multiplexer in both tiles. They are two pieces of metal."""
        key = kind, slot, other, place
        if key not in self.same:
            a, b = ({m[0] - at * self.count for name in ("mux", "wire") for m in self.db["tiles"][k][name]
                     if m[0] // self.count == at and self.kinds[m[0] % self.count] == ["mux"]}
                    for k, at in ((kind, slot), (other, place)))
            self.same[key] = [slot * self.count + w for w in sorted(a & b)]
        return self.same[key]

    def connect(self, a, b, side):
        """Cell `b` is the next one from `a` in the direction `side`."""
        self.links[side][a], self.links[OPPOSITE[side]][b] = b, a

    def region(self, kind, cell, root):
        self.regions.setdefault(kind, {})[cell] = root
        self.members.setdefault((kind, root), []).append(cell)

    def resolve(self, cell, wire):
        """The number of the metal that this name stands for, or None if there is none."""
        key = cell * self.count + wire
        if key not in self.resolved:
            at, name = cell, wire
            while True:
                kind = self.kinds[name]
                if kind[0] == "regional":
                    at = self.regions[kind[1]].get(at)
                elif kind[0] in ("branch", "multi_branch"):
                    after, target = self.links[kind[1]].get(at), self.passes[kind[1]].get(name)
                    if after is not None and target is not None:
                        at, name = after, target
                        continue
                break
            root = None if at is None else at * self.count + name
            self.resolved[key] = None if root in self.holes else root
        return self.resolved[key]

    def aliases(self, node):
        """Every (cell, wire) name of a node that is not private to a tile."""
        cell, wire = divmod(node, self.count)
        kind = self.kinds[wire]
        if kind[0] == "regional":
            return [(c, wire) for c in self.members.get((kind[1], cell), ())]
        result = [(cell, wire)]
        for cell, wire in result:
            for side in SIDES:  # a neighbour whose link in direction `side` leads here
                other = self.links[OPPOSITE[side]].get(cell)
                if other is not None:
                    result += [(other, w) for w in self.taps[side].get(wire, ())
                               if self.kinds[w][-1] == side]
        return result

    def uses(self, node):
        """(tile, wire number in its class) wherever a tile can touch this node."""
        if node in self.private:
            return [self.private[node]]
        return [(tile, slot * self.count + wire) for cell, wire in self.aliases(node)
                for tile, slot in self.at.get(cell, ()) if slot * self.count + wire not in tile.own]

    def name(self, node):
        if node in self.private:
            tile, number = self.private[node]
            return f"{tile}.{self.db['wires'][number % self.count]}"
        cell, wire = divmod(node, self.count)
        return f"X{cell % self.columns}Y{cell // self.columns}.{self.db['wires'][wire]}"

    def wire_node(self, tile, number):
        """Node of a wire number used in the tile's class description."""
        if number in tile.own:
            return tile.own[number]
        slot, wire = divmod(number, self.count)
        return self.resolve(tile.cells[slot], wire)

    def read(self, tile, frames):
        """The tile's bits as one integer, in the numbering of the class description."""
        value = shift = 0
        for (frame, bit), (_, width, height) in zip(tile.rects, self.db["tiles"][tile.kind]["rects"]):
            mask = (1 << height) - 1
            for k in range(width):
                value |= (frames[frame + k] >> bit & mask) << shift
                shift += height
        return value

    def write(self, tile, value, frames):
        for (frame, bit), (_, width, height) in zip(tile.rects, self.db["tiles"][tile.kind]["rects"]):
            mask = (1 << height) - 1
            for k in range(width):
                frames[frame + k] = frames[frame + k] & ~(mask << bit) | (value & mask) << bit
                value >>= height


HEIGHT = 18


def virtex_grid(device):
    """Grid of a device such as xc2s50, with the parts that the maker disabled left out."""
    db = database()
    entry = db["devices"][device]
    chip = db["chips"][entry["chip"]]
    cols, rows, bram = chip["columns"], chip["rows"], chip["bram"]
    g = Grid(db, cols, rows)
    g.device, g.chip = device, chip
    extended, small = chip["kind"].startswith("virtexe"), chip["kind"] == "spartan2"
    north, east = rows - 1, cols - 1
    mid = cols // 2
    clock_row = rows // 2 if rows % 8 == 2 else rows // 2 - 2
    g.mid, g.clock_row = mid, clock_row
    off = {int(d.split("X")[1]) for d in entry["disabled"] if d.startswith("bram")}
    no_primary = "primary_dlls" in entry["disabled"]

    # Frames: the clock spine, then columns from the middle outwards, right before left.
    order = [c for d in range(mid) for c in (mid + d, mid - 1 - d)]
    start, minors, major = {}, [], 1
    minors += [(0, 0, m) for m in range(8)]
    spine, clkv = 0, {mid: 7}
    if chip["kind"] == "virtexe":
        first, last = order, []
    else:
        first, last = [c for c in order if c not in bram], [c for c in order if c in bram]
    stripe = 0
    for c in first + last:
        if c != mid and c not in bram and any(c == m for m, _, _ in chip["clkv"]):
            clkv[c] = stripe
            stripe += 1
        start[c] = len(minors)
        minors += [(0, major, m) for m in range(54 if c in (0, east) else 27 if c in bram else 48)]
        major += 1
    data, major = {}, int(extended)
    for d in range(mid):
        for c in (mid + d, mid - 1 - d) if extended else (mid - 1 - d, mid + d):
            if c in bram:
                data[c] = len(minors)
                minors += [(1, major, m) for m in range(64)]
                major += 1
    g.far = [t << 25 | a << 17 | m << 9 for t, a, m in minors]
    g.frames, g.frame_bits = len(minors), rows * HEIGHT

    def main(col, row):
        return start[col], row * HEIGHT

    def single(kind, col, row):
        g.place(kind, col, row, [(col, row)], [main(col, row)])

    tail = "VE" if extended else "V"
    for row in range(rows):
        for col in range(cols):
            if col in bram:
                continue
            ns = "S" if row == 0 else "N" if row == north else ""
            we = "W" if col == 0 else "E" if col == east else ""
            if ns and we:
                single(f"CNR_{ns}{we}" + ("_S2" if small and we == "W" else ""), col, row)
            elif ns or we:
                single(f"IO_{ns or we}", col, row)
                g.place(f"IOB_{ns or we}_{tail}", col, row, [], [main(col, row)])
            else:
                single("CLB", col, row)
    plain = [c for c in range(cols) if c not in bram]
    for row in range(rows):
        for a, b in zip(plain, plain[1:]):
            g.connect(g.cell(a, row), g.cell(b, row), "E")
    for col in plain:
        for row in range(north):
            g.connect(g.cell(col, row), g.cell(col, row + 1), "N")
    quad = [i for w, i in g.index.items() if w.startswith("BRAM_QUAD")]
    for col in bram:
        unused = col in off
        g.place("BRAM_S", col, 0, [(col, 0), (col - 1, 0)], [main(col, 0)], unused)
        where = "W" if col == 1 else "E" if col == east - 1 else "M"
        steps = list(range(1, north, 4))
        for row in steps:
            g.place("BRAM_" + where + ("_S2" if small and where != "M" else ""), col, row,
                    [(col + d, row + k) for d in (0, -1, 1) for k in range(4)],
                    [main(col, row + k) for k in range(4)] + [(data[col], row * HEIGHT)], unused)
        g.place("BRAM_N", col, north, [(col, north), (col - 1, north)], [main(col, north)], unused)
        if unused:
            continue
        chain = [0] + steps + [north]
        for a, b in zip(chain, chain[1:]):
            g.connect(g.cell(col, a), g.cell(col, b), "N")
        g.holes |= {g.cell(col, north) * g.count + w for w in quad}

    for ns, row, inner in (("S", 0, 1), ("N", north, north - 1)):
        rects = [(spine, row * HEIGHT), (spine, inner * HEIGHT)]
        if not extended:
            g.place(f"CLK_{ns}_V", mid, row, [(mid - 1, row), (mid, row), (1, row), (east - 1, row)], rects)
            for col in (1, east - 1):
                g.place(f"DLL_{ns}", col, row, [(col, row), (col - 1, row), (mid, row)], [main(col, row)])
            continue
        half = len(bram) // 2
        pw, pe, sw, se = bram[half - 1], bram[half], bram[half - 2], bram[half + 1]
        g.place(f"CLK_{ns}_VE_{2 if no_primary else 4}DLL", mid, row,
                [(mid - 1, row)] + [(c, row) for c in (mid, pw, pe, sw, se)], rects)
        for col in (sw, se):
            g.place(f"DLLS_{ns}", col, row, [(col, row), (col - 1, row), (mid, row)], [main(col, row)])
        for col, partner in ((pw, sw), (pe, se)):
            g.place(f"DLLP_{ns}", col, row, [(col, row), (col - 1, row), (mid, row), (partner, row)],
                    [main(col, row)], no_primary)
    for side, col in (("W", 0), ("E", east)):
        g.place(f"PCI_{side}_{tail}", col, clock_row, [(col, clock_row)], [main(col, clock_row)])
        for row in range(rows):
            g.region("PCI_CE", g.cell(col, row), g.cell(col, clock_row))

    root = g.cell(mid, clock_row)
    for cell in range(cols * rows):
        g.region("GLOBAL", cell, root)
    for m, low, high in chip["clkv"]:
        block = m in (1, east - 1)
        for col in range(low, high):
            for row in range(rows):
                at = (m - 1 if col < m else m if not block or row in (0, north) else m + 1 if col > m else m)
                g.region("LEAF", g.cell(col, row), g.cell(at, clock_row if block and col == m and
                                                          row not in (0, north) else row))
        if block:
            for ns, row in (("S", 0), ("N", north)):
                kind = f"CLKV_BRAM_{ns}" + ("_S2" if small else "")
                rects = [main(m, row)] if db["tiles"][kind]["rects"] else []
                g.place(kind, m, row, [(m - 1, row), (m, row)], rects)
            continue
        for row in range(rows):
            if row in (0, north):
                if m != mid:
                    g.place("CLKV_IO", m, row, [(m - 1, row), (m, row)])
            else:
                g.place("CLKV_CLKV" if m == mid else "CLKV_GCLKV", m, row, [(m - 1, row), (m, row)],
                        [(clkv[m], row * HEIGHT)])
    return g
