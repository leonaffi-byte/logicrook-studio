#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Import the Virtex tile, routing and package database from Project Combine (0BSD).

  python open_virtex_tables.py [--database virtex.txt] [--out lib]

Without --database the pinned revision is downloaded. The result is
lib/open_virtex.json.gz (everything the driver and the decoder need) and
lib/open_virtex.tsv (the parts we list).

`parse` reads the text form that Project Combine uses for all its tile based
families; `compact` renumbers wires and configuration bits.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import urllib.request

REVISION = "234343d23e737e57f2727630e19008b509d7d522"
URL = f"https://raw.githubusercontent.com/prjunnamed/prjcombine/{REVISION}/databases/virtex.txt"
SHA256 = "387f599c1b3bcf4f8e18010594caa983392bd313d9531ac667f27c9afb81ad27"
FAMILIES = {"xc2s": "Spartan-II", "xcv": "Virtex", "xc2se": "Spartan-IIE", "xcve": "Virtex-E"}
# Dies with every package swept, see results/open-virtex/sweep.csv. The others in the
# database use clock tiles whose unused state is in no published image we found.
LISTED = """xc2s15 xc2s30 xc2s50 xc2s100 xc2s150 xc2s200 xcv50 xcv100 xcv150 xcv200 xcv300
            xc2s50e xc2s100e xc2s150e xc2s200e xc2s300e""".split()


def need(ok, message):
    if not ok:
        raise ValueError(message)


def parse(text):
    """Nested lists: a block is (words, children), a statement is (words, None)."""
    root = []
    stack = [root]
    for number, line in enumerate(text.splitlines(), 1):
        line = line.partition("//")[0].strip()
        if not line:
            continue
        if line in ("}", "} {"):  # the second form starts another block of the same item
            need(len(stack) > 1, f"line {number}: unexpected }}")
            stack.pop()
            if line == "} {":
                children = []
                stack[-1].append(("", children))
                stack.append(children)
        elif line.endswith("{"):
            children = []
            stack[-1].append((line[:-1].strip(), children))
            stack.append(children)
        else:
            # `bank` lines and `pad` lines have no semicolon upstream.
            stack[-1].append((line.rstrip(";,").strip(), None))
    need(len(stack) == 1, "unexpected end of the database")
    return root


class Tile:
    """Renumbers one tile class. A wire is cell * wires + wire, a bit counts through
    the bit rectangles by frame and then by row; ~bit means the stored bit is inverted."""
    def __init__(self, name, slot, items, wires):
        self.name, self.wires, self.cells, self.rects, self.base = name, wires, {}, {}, 0
        self.out = {"slot": slot, "cells": [], "rects": [], "mux": [], "switch": [], "wire": [], "bels": {}}
        for words, body in items:
            head, _, rest = words.partition(" ")
            if head == "cell":
                self.cells[rest] = len(self.cells)
                self.out["cells"].append(rest)
            elif head == "bitrect":
                m = re.fullmatch(r"([\w\[\]]+): (Vertical|Horizontal) \((\d+), rev (\d+)\)", rest)
                need(m, f"{name}: bit rectangle {rest}")
                self.rects[m[1]] = self.base, int(m[4])
                self.out["rects"].append([m[1], int(m[3]), int(m[4])])
                self.base += int(m[3]) * int(m[4])
            elif head == "switchbox":
                for item in body:
                    self.switch(*item)
            elif head == "bel":
                self.out["bels"][rest] = self.bel(body)
            else:
                raise ValueError(f"{name}: unknown item {words}")

    def wire(self, text):
        cell, dot, wire = text.rpartition(".")
        need(wire in self.wires and (cell in self.cells if dot else len(self.cells) == 1),
             f"{self.name}: unknown wire {text}")
        return (self.cells[cell] if dot else 0) * len(self.wires) + self.wires[wire]

    def bit(self, text):
        m = re.fullmatch(r"(!?)(\w+(?:\[\d+\])??)\[(\d+)\]\[(\d+)\]", text)
        need(m and m[2] in self.rects, f"{self.name}: unknown bit {text}")
        base, height = self.rects[m[2]]
        need(int(m[4]) < height, f"{self.name}: bit {text} is outside")
        at = base + int(m[3]) * height + int(m[4])
        return ~at if m[1] else at

    def switch(self, words, body):
        kind, _, rest = words.partition(" ")
        if kind == "permabuf" or kind == "mux" and body is None:  # a mux with one source is a wire
            target, _, source = rest.partition(" = ")
            self.out["wire"].append([self.wire(target), self.wire(source)])
        elif kind == "mux":
            target, _, bits = rest.partition(" @")
            sources, off = [], None
            for text, _ in body:
                source, _, value = text.partition(" = 0b")
                if source == "off":
                    off = int(value, 2)
                else:
                    sources += [self.wire(source), int(value, 2)]
            self.out["mux"].append([self.wire(target), split_bits(self, bits), sources, off])
        elif kind in ("progbuf", "pass", "bipass"):
            wires, _, bit = rest.partition(" @")
            target, _, source = wires.partition(" = ")
            self.out["switch"].append([int(kind == "bipass"), self.wire(target), self.wire(source), self.bit(bit)])
        else:
            raise ValueError(f"{self.name}: switch {kind} is not supported")

    def bel(self, body):
        bel = {"in": {}, "out": {}, "bits": {}, "enum": {}}
        for words, values in body:
            kind, _, rest = words.partition(" ")
            if kind == "input":
                pin, _, wire = rest.partition(" = ")
                wire, _, bit = wire.partition(" @")
                need(bool(bit) == wire.startswith("^"), f"{self.name}: input {rest}")
                bel["in"][pin] = [self.wire(wire.lstrip("^"))] + ([self.bit(bit)] if bit else [])
            elif kind == "output":
                pin, _, wires = rest.partition(" = ")
                bel["out"][pin] = [self.wire(w) for w in wires.split(", ")]
            elif kind == "attribute":
                name, _, bits = rest.partition(" @")
                if values is not None:
                    bel["enum"][name] = [split_bits(self, bits), {k: int(v, 2) for k, _, v in
                                                                 (t.partition(" = 0b") for t, _ in values)}]
                elif bits.startswith("["):
                    bel["bits"][name] = split_bits(self, bits)
                else:
                    bel["bits"][name] = [self.bit(bits)]
            else:
                raise ValueError(f"{self.name}: bel item {words}")
        return bel


def split_bits(tile, text):
    need(text[0] == "[" and text[-1] == "]", f"{tile.name}: bits {text}")
    return [tile.bit(x) for x in text[1:-1].split(", ")]


def compact(root):
    """The whole database with numbered wires and bits."""
    db = {"wires": [], "tiles": {}, "conns": {}, "chips": {}, "bonds": {}, "devices": {}, "tables": {}}
    top = {}
    for words, body in root:
        kind, _, name = words.partition(" ")
        top.setdefault(kind, []).append((name, body))
    need(set(top) == {"chip", "bond", "device", "intdb"}, f"unknown sections {set(top)}")
    body = top["intdb"][0][1]
    kinds = []
    for words, _ in body:
        if words.startswith("wire "):
            name, _, kind = words[5:].partition(": ")
            db["wires"].append(name)
            kinds.append(kind)
    db["kinds"] = sorted(set(kinds))
    db["kind"] = [db["kinds"].index(k) for k in kinds]
    index = {w: i for i, w in enumerate(db["wires"])}
    for words, items in body:
        kind, _, name = words.partition(" ")
        if kind == "tile_slot":
            for words, tile in items:
                if words.startswith("tile_class "):
                    db["tiles"][words[11:]] = Tile(words[11:], name, tile, index).out
        elif kind == "connector_slot":
            for words, passes in items:
                if words.startswith("connector_class "):
                    pairs = [re.fullmatch(r"pass (\S+) = (\S+)", p).groups() for p, _ in passes]
                    db["conns"][name] = [x for a, b in pairs for x in (index[a], index[b])]
        elif kind == "table":
            db["tables"][name] = {w[4:]: {k: v[2:] for k, _, v in (t.partition(" = ") for t, _ in row)}
                                  for w, row in items if w.startswith("row ")}
        else:
            need(kind in ("enum", "bel_class", "region_slot", "wire"), f"unknown section {words}")
    for name, items in top["chip"]:
        chip = db["chips"][name] = {"clkv": [], "cfg": {}}
        for words, _ in items:
            kind, _, rest = words.partition(" ")
            if kind in ("kind", "columns", "rows"):
                chip[kind] = rest if kind == "kind" else int(rest)
            elif kind == "cols_bram":
                chip["bram"] = [int(x[1:]) for x in rest.split(", ")]
            elif kind == "col_clkv":
                chip["clkv"].append([int(x) for x in re.fullmatch(r"X(\d+) = X(\d+)\.\.X(\d+)", rest).groups()])
            elif kind == "cfg_io":
                key, _, pad = rest.partition(" = ")
                chip["cfg"][pad] = key
            else:
                raise ValueError(f"{name}: {words}")
    for name, items in top["bond"]:
        bond = db["bonds"][name] = {"pins": {}, "vref": []}
        for words, _ in items:
            kind, _, rest = words.partition(" ")
            if kind == "pin":
                pin, _, pad = rest.partition(" = ")
                bond["pins"][pin] = pad
            elif kind == "vref":
                bond["vref"].append(rest)
            else:
                need(kind in ("bank", "diffp", "diffn"), f"{name}: {words}")
    for name, items in top["device"]:
        device = db["devices"][name] = {"bonds": {}, "speeds": {}, "disabled": []}
        for words, _ in items:
            kind, _, rest = words.partition(" ")
            if kind == "chip":
                device["chip"] = rest
            elif kind == "bond":
                package, _, bond = rest.partition(" = ")
                device["bonds"][package] = bond
            elif kind == "combo":
                package, _, speed = rest.partition(" ")
                device["speeds"].setdefault(package, []).append(speed.lstrip("-"))
            elif kind == "disabled":
                device["disabled"].append(rest)
            else:
                need(kind == "speed", f"{name}: {words}")
        need(set(device["speeds"]) == set(device["bonds"]), f"{name}: speed grades")
    return db


def known_bits(info):
    """Mask of the bits that the database gives a meaning to."""
    bits = [b for _, some, _, _ in info["mux"] for b in some] + [s[3] for s in info["switch"]]
    for bel in info["bels"].values():
        bits += [b for pin in bel["in"].values() for b in pin[1:]]
        bits += [b for some in bel["bits"].values() for b in some] + [b for some, _ in bel["enum"].values() for b in some]
    mask = 0
    for b in bits:
        mask |= 1 << max(b, ~b)
    return mask


def learn_blank(folder):
    """What the vendor's tools write in an unused tile, from published images.

    Every named setting takes its most common value, except that an input multiplexer
    with an off or pull-up position is off. Bits without a name must be the same in all images.
    """
    from collections import Counter, defaultdict
    from open_virtex_decode import part_of, read_frames, read_header, read_packets
    from open_virtex_grid import database, virtex_grid
    db = database()
    count, seen, fixed, exact = defaultdict(Counter), Counter(), {}, defaultdict(Counter)
    files = sorted(folder.glob("*.bit"))
    for file in files:
        fields, body = read_header(file.read_bytes())
        grid = virtex_grid(part_of(fields["b"])[0])
        frames, _ = read_frames(grid, read_packets(body))
        rest = list(frames)
        tiles = grid.tiles + grid.parked
        for tile in tiles:
            if not tile.rects:
                continue
            value, mask = grid.read(tile, frames), known_bits(db["tiles"][tile.kind])
            exact[tile.kind][value & mask] += 1
            grid.write(tile, grid.read(tile, rest) & ~mask, rest)
        # The IOB tile names the die generation, so it takes the nameless bits of the column.
        for tile in sorted(tiles, key=lambda t: not t.kind.startswith("IOB")):
            if tile.rects:
                value = grid.read(tile, rest)
                need(fixed.setdefault(tile.kind, value) == value, f"{file.name}: {tile} has changing nameless bits")
                grid.write(tile, 0, rest)
        need(not any(rest), f"{file.name}: bits outside every tile")
    lines = []
    for kind, info in db["tiles"].items():
        if kind == "GLOBAL" or not info["rects"] or not exact[kind]:
            continue
        blank, total = 0, sum(exact[kind].values())

        def common(bits):
            votes = Counter()
            for value, n in exact[kind].items():
                votes[tuple(value >> max(b, ~b) & 1 for b in bits)] += n
            return votes.most_common(1)[0][0]

        def put(bits, values):
            nonlocal blank
            for b, v in zip(bits, values):
                blank |= v << max(b, ~b)
        pullup = db["wires"].index("PULLUP")
        for target, bits, sources, off in info["mux"]:
            if not db["wires"][target % len(db["wires"])].startswith("IMUX"):
                put(bits, common(bits))
                continue
            for wire, value in zip(sources[::2], sources[1::2]):
                if off is None and wire % len(db["wires"]) == pullup:
                    off = value
            put(bits, common(bits) if off is None else
                [off >> k & 1 ^ (b < 0) for k, b in zip(reversed(range(len(bits))), bits)])
        for switch in info["switch"]:
            put(switch[3:], common(switch[3:]))
        for bel in info["bels"].values():
            for pin in bel["in"].values():
                put(pin[1:], common(pin[1:]))
            for some in list(bel["bits"].values()) + [some for some, _ in bel["enum"].values()]:
                put(some, common(some))
        lines.append(f"{kind}\t{blank:x}\t{fixed.get(kind, 0):x}\t{exact[kind][blank]}\t{total}")
    return "\n".join(["tile\tblank\tnameless\tunused\tseen"] + lines) + "\n", len(files)


def family(device):
    return FAMILIES[re.match(r"[a-z]+2?[a-z]+", device)[0] + ("e" if device.endswith("e") else "")]


def keep(db):
    """Leave out what no listed device needs."""
    db["devices"] = {name: db["devices"][name] for name in LISTED}
    bonds = {b for device in db["devices"].values() for b in device["bonds"].values()}
    chips = {device["chip"] for device in db["devices"].values()}
    db["bonds"] = {name: bond for name, bond in db["bonds"].items() if name in bonds}
    db["chips"] = {name: chip for name, chip in db["chips"].items() if name in chips}


def catalog(db):
    """Tab separated part list."""
    rows = ["family\tdevice\tpart\tpackage\tluts\tios\tclocks\tblock_rams\tspeeds"]
    for name in LISTED:
        device = db["devices"][name]
        chip = db["chips"][device["chip"]]
        brams = len(chip["bram"]) - sum(d.startswith("bram") for d in device["disabled"])
        for package, bond in sorted(device["bonds"].items()):
            pads = list(db["bonds"][bond]["pins"].values())
            code = f"{name}-{package}".upper()
            rows.append("\t".join(map(str, (
                family(name), name.upper(), code, package.upper(),
                4 * (chip["rows"] - 2) * (chip["columns"] - 2 - len(chip["bram"])),
                sum(p.startswith("IOB_") for p in pads), sum(p.startswith("CLK") for p in pads),
                brams * ((chip["rows"] - 2) // 4), ",".join(device["speeds"][package])))))
    return "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--references", type=Path,
                        help="folder of published .bit files; rewrites lib/open_virtex_blank.tsv")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "lib")
    args = parser.parse_args()
    if args.database:
        raw = args.database.read_bytes()
    else:
        request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(request, timeout=60).read()
    if args.references:
        text, count = learn_blank(args.references)
        (args.out / "open_virtex_blank.tsv").write_text(text, encoding="utf-8", newline="\n")
        print(f"unused tiles from {count} images")
    need(hashlib.sha256(raw).hexdigest() == SHA256, "the database is not the pinned revision")
    db = compact(parse(raw.decode()))
    db["source"] = {"url": URL, "revision": REVISION, "sha256": SHA256, "license": "0BSD"}
    blank = args.out / "open_virtex_blank.tsv"
    if blank.exists():
        rows = [line.split("\t") for line in blank.read_text().splitlines()[1:]]
        db["blank"] = {kind: f"{int(a, 16) | int(b, 16):x}" for kind, a, b, *_ in rows}
    keep(db)
    data = json.dumps(db, separators=(",", ":"), sort_keys=True).encode()
    (args.out / "open_virtex.json.gz").write_bytes(gzip.compress(data, 9, mtime=0))
    (args.out / "open_virtex.tsv").write_text(catalog(db), encoding="utf-8", newline="\n")
    print(len(data), (args.out / "open_virtex.json.gz").stat().st_size)


if __name__ == "__main__":
    main()
