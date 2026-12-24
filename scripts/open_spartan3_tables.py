#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Import the Spartan-3, 3E, 3A, 3AN and 3A DSP tile, routing and package database
from Project Combine (0BSD).

  python open_spartan3_tables.py [--database spartan3.txt] [--references FOLDER] [--out lib]

Without --database the pinned revision is downloaded. The result is
lib/open_spartan3.json.gz (everything the driver and the decoder need) and
lib/open_spartan3.tsv (the parts we list). --references takes a folder of published
.bit and .bin files and rewrites lib/open_spartan3_blank.tsv, the state of unused tiles.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_virtex_tables as base
from open_virtex_tables import need, parse

REVISION = base.REVISION
URL = f"https://raw.githubusercontent.com/prjunnamed/prjcombine/{REVISION}/databases/spartan3.txt"
SHA256 = "40802d9fa2c64a7b30911fe4a8246aaf443c43d5e383cba16dc788ad05983131"
FAMILIES = {"spartan3": "Spartan-3", "spartan3e": "Spartan-3E", "spartan3a": "Spartan-3A", "spartan3adsp": "Spartan-3A DSP"}
# These go through Silinx (lib/open_spartan.tsv). The decoder reads them, the part list leaves them out.
ELSEWHERE = re.compile(r"x[ca]3s(100|250|500|1200)e")
SKIP = re.compile(r"_FC(_|$)")


def joined(text):
    """The database text with every bit list on one line."""
    held, depth = [], 0
    for line in text.splitlines():
        line = line.partition("//")[0].rstrip()
        depth += line.count("[") - line.count("]")
        held.append(line.strip() if held else line)
        if depth <= 0:
            yield " ".join(held)
            held, depth = [], 0


class Tile(base.Tile):
    """Adds what Virtex does not have: programmable inverters between two wires,
    inputs with a fixed inverter, two-dimensional settings and the DSP test multiplexer."""
    def __init__(self, name, slot, items, wires):
        self.inverters, plain, follow = [], [], False
        for words, body in items:
            if words.startswith("bitrect "):
                words = words.replace("(rev ", "(")
            if words.startswith("test_mux "):
                head, _, bits = words[9:].partition(" @")
                plain.append(("bel " + head, [("attribute MODE @" + bits,
                                               [(re.sub(r"^test_group ", "test_group_", w), None) for w, _ in body])]))
                follow = True
            elif follow and not words:
                plain.append(("switchbox TEST", [("permabuf " + w.partition(" || ")[0], None) for w, _ in body]))
                follow = False
            else:
                plain.append((words, body))
        super().__init__(name, slot, plain, wires)
        self.out["inv"] = self.inverters

    def switch(self, words, body):
        if words.startswith("proginv "):
            wires, _, bit = words[8:].partition(" @")
            target, _, source = wires.partition(" = ")
            self.inverters.append([self.wire(target), self.wire(source), self.bit(bit)])
        elif words.startswith("mux ") and body:  # an inverted source is left out: selecting it is refused
            super().switch(words, [item for item in body if "~" not in item[0]])
        else:
            super().switch(words, body)

    def bel(self, body):
        fixed, plain = [], []
        for words, values in body:
            if words.startswith("input ") and " = ~" in words:
                fixed.append(words[6:].partition(" = ")[0])
                words = words.replace(" = ~", " = ")
            head, _, bits = words.partition(" @")
            if words.startswith("attribute ") and re.match(r"\[\s*\[", bits):
                rows = re.findall(r"\[((?:\w+(?:\[\d+\])+(?:, )?|!)+)\]", bits[1:-1])
                need(rows and values is None, f"{self.name}: {head}")
                plain += [(f"{head}[{i}] @[{row}]", None) for i, row in enumerate(rows)]
            else:
                plain.append((re.sub(r"\[\s+|,?\s+\]", lambda m: m[0].strip(" ,"), words), values))
        result = super().bel(plain)
        if fixed:
            result["fixed"] = fixed
        return result


def known_bits(info):
    mask = base.known_bits(info)
    for _, _, bit in info["inv"]:
        mask |= 1 << max(bit, ~bit)
    return mask


def compact(root, fields=("S3_", "S3A_")):
    """The whole database with numbered wires and bits. `fields`: names of the pad settings to keep."""
    db = {"wires": [], "tiles": {}, "conns": {}, "chips": {}, "bonds": {}, "devices": {}, "tables": {}}
    top = defaultdict(list)
    for words, body in root:
        kind, _, name = words.partition(" ")
        top[kind].append((name, body))
    need(set(top) == {"chip", "bond", "device", "intdb"}, f"unknown sections {set(top)}")
    body, kinds = top["intdb"][0][1], []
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
                if words.startswith("tile_class ") and not SKIP.search(words):
                    db["tiles"][words[11:]] = Tile(words[11:], name, tile, index).out
        elif kind == "connector_slot":
            for words, wires in items:
                if words.startswith("connector_class "):
                    pairs = {"pass": [], "reflect": []}
                    for text, _ in wires:
                        how, a, b = re.fullmatch(r"(pass|reflect) (\S+) = (\S+)", text).groups()
                        pairs[how] += [index[a], index[b]]
                    db["conns"][words[16:]] = [pairs["pass"], pairs["reflect"]]
        elif kind == "table" and name.startswith("IOB_"):
            rows = {}
            for words, row in items:
                if words.startswith("row "):
                    values = (t.partition(" = ") for t, _ in row or ())
                    rows[words[4:]] = {k: v[2:] for k, _, v in values if k.startswith(fields)}
            db["tables"][name] = {k: v for k, v in rows.items() if v}
        else:
            need(kind in ("table", "enum", "bel_class", "region_slot", "wire", "device_data"), f"unknown section {words}")
    for name, items in top["chip"]:
        chip = db["chips"][name] = {"cfg": {}, "hclk": [], "clkv": None, "ll": False, "dcms": 0}
        for words, some in items:
            kind, _, rest = words.partition(" ")
            if some is not None:
                chip[kind] = [w for w, _ in some]
            elif kind == "kind":
                chip["kind"] = rest
            elif kind == "col_clk":
                chip["clk"] = int(rest[1:])
            elif kind == "cols_clkv":
                chip["clkv"] = [int(x[1:]) for x in rest.split(", ")]
            elif kind == "row_hclk":
                chip["hclk"].append([int(x) for x in re.fullmatch(r"Y(\d+) = Y(\d+)\.\.Y(\d+)", rest).groups()])
            elif kind == "rows_ram":
                chip["ram"] = [int(x[1:]) for x in rest.split(", ")]
            elif kind == "dcms":
                chip["dcms"] = int(rest)
            elif kind == "has_ll":
                chip["ll"] = True
            elif kind == "cfg_io":
                key, _, pad = rest.partition(" = ")
                chip["cfg"][pad] = key
            else:
                need(kind in ("has_small_int", "dci"), f"{name}: {words}")
    for name, items in top["bond"]:
        bond = db["bonds"][name] = {"pins": {}}
        for words, _ in items:
            kind, _, rest = words.partition(" ")
            if kind == "pin":
                pin, _, pad = rest.partition(" = ")
                bond["pins"][pin] = pad
            else:
                need(kind in ("bank", "diffp", "diffn", "vref", "pad", "vr", "dci"), f"{name}: {words}")
    for name, items in top["device"]:
        device = db["devices"][name] = {"bonds": {}, "speeds": {}, "data": {}}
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
            elif kind == "device_data":
                key, _, value = rest.partition(" = ")
                device["data"][key] = value
            else:
                need(kind == "speed", f"{name}: {words}")
        need(set(device["speeds"]) == set(device["bonds"]), f"{name}: speed grades")
    return db


def keep(db):
    """Leave out what no device of these families needs."""
    db["devices"] = {n: d for n, d in db["devices"].items() if db["chips"][d["chip"]]["kind"] in FAMILIES}
    bonds = {b for device in db["devices"].values() for b in device["bonds"].values()}
    chips = {device["chip"] for device in db["devices"].values()}
    db["bonds"] = {name: bond for name, bond in db["bonds"].items() if name in bonds}
    db["chips"] = {name: chip for name, chip in db["chips"].items() if name in chips}


def start_worker(db):
    survey.db = db


def idle(info, value, pullup, count):
    """Every input multiplexer of a wiring tile is off or at its pull-up."""
    for target, bits, sources, off in info["mux"]:
        chosen = 0
        for b in bits:
            chosen = chosen << 1 | (value >> max(b, ~b) & 1 ^ (b < 0))
        if chosen != off and chosen not in [v for w, v in zip(sources[::2], sources[1::2]) if w % count == pullup]:
            return False
    return True


def survey(file):
    """(device, {class: {named bits: count}}, {class: [nameless bits]}) of one published image."""
    from open_spartan3_decode import load
    db = survey.db
    grid, frames = load(file.read_bytes(), db)[:2]
    masks = {kind: known_bits(db["tiles"][kind]) for kind in {t.kind for t in grid.tiles if t.rects}}
    rest, named, other = list(frames), defaultdict(Counter), defaultdict(set)
    for tile in grid.tiles:
        if tile.rects:
            mask = masks[tile.kind]
            named[tile.kind][grid.read(tile, frames) & mask] += 1
            grid.write(tile, grid.read(tile, rest) & ~mask, rest)
    for tile in grid.tiles:
        if tile.rects:
            other[tile.kind].add(grid.read(tile, rest))
    for tile in grid.tiles:
        if tile.rects:
            grid.write(tile, 0, rest)
    left = [f"frame {i} bits {v:x}" for i, v in enumerate(rest) if v]
    need(not left, f"{file.name}: bits outside every tile: {left[:4]}")
    # A clock manager in use changes settings in the unused ones too.
    info, pullup = db["tiles"]["INT_DCM"], db["wires"].index("PULLUP")
    inputs = {**info, "mux": [m for m in info["mux"] if db["wires"][m[0] % grid.count].startswith("IMUX")]}
    if not all(idle(inputs, value, pullup, grid.count) for value in named["INT_DCM"]):
        named = {kind: values for kind, values in named.items() if not kind.startswith("DCM_")}
    return grid.device, dict(named), dict(other)


def learn_blank(folder, db):
    """What the vendor's tools write in an unused tile, from published images.

    Every named setting takes its most common value, except that an input multiplexer
    with an off or pull-up position is off and that unused pads have their pull-down. Bits that the database does not name take the value
    that most images have; the others are printed.
    """
    count, nameless, dies = defaultdict(Counter), defaultdict(lambda: defaultdict(list)), defaultdict(set)
    files, fixed = sorted(folder.glob("*.bi[tn]")), {}
    with ProcessPoolExecutor(4, initializer=start_worker, initargs=(db,)) as pool:
        for file, (device, named, other) in zip(files, pool.map(survey, files)):
            for kind, values in named.items():
                count[kind] += values
                dies[kind].add(device)
            for kind, values in other.items():
                for value in values:
                    nameless[kind][value].append(file.name)
    for kind, values in nameless.items():
        fixed[kind] = max(values, key=lambda v: (len(values[v]), -v))
        for value, names in values.items():
            if value != fixed[kind]:
                bits = [i for i in range(value.bit_length() + 1) if (value ^ fixed[kind]) >> i & 1]
                print(f"{kind}: nameless bits {bits} differ in {', '.join(names)}")
    lines, pullup, wires = [], db["wires"].index("PULLUP"), db["wires"]
    for kind, info in sorted(db["tiles"].items()):
        if not count[kind]:
            continue
        blank, total = 0, sum(count[kind].values())

        def common(bits):
            votes = Counter()
            for value, n in count[kind].items():
                votes[tuple(value >> max(b, ~b) & 1 for b in bits)] += n
            return votes.most_common(1)[0][0]

        def put(bits, values):
            nonlocal blank
            for b, v in zip(bits, values):
                blank = blank & ~(1 << max(b, ~b)) | v << max(b, ~b)
        for target, bits, sources, off in info["mux"]:
            if wires[target % len(wires)].startswith("IMUX"):
                for wire, value in zip(sources[::2], sources[1::2]):
                    if off is None and wire % len(wires) == pullup:
                        off = value
            put(bits, common(bits) if off is None else
                [off >> k & 1 ^ (b < 0) for k, b in zip(reversed(range(len(bits))), bits)])
        for switch in info["switch"]:
            put(switch[3:], common(switch[3:]))
        for item in info["inv"]:
            put(item[2:], common(item[2:]))
        for bel in info["bels"].values():
            for pin in bel["in"].values():
                put(pin[1:], common(pin[1:]))
            for some in list(bel["bits"].values()) + [some for some, _ in bel["enum"].values()]:
                put(some, common(some))
            if "PULL" in bel["enum"]:  # the default of the maker's tools; some projects switch it off
                bits, names = bel["enum"]["PULL"]
                put(bits, [names["PULLDOWN"] >> k & 1 ^ (b < 0) for k, b in zip(reversed(range(len(bits))), bits)])
        lines.append(f"{kind}\t{blank:x}\t{fixed.get(kind, 0):x}\t{count[kind][blank]}\t{total}\t{','.join(sorted(dies[kind]))}")
    return "\n".join(["tile\tblank\tnameless\tunused\tseen\tdevices"] + lines) + "\n", len(files)


def family(name, chip):
    return "Spartan-3AN" if name.endswith("an") else FAMILIES[chip["kind"]]


def catalog(db, names=()):
    """Tab separated part list, of all listed devices or of `names`."""
    rows = ["family\tdevice\tpart\tpackage\tluts\tios\tclocks\tblock_rams\tspeeds"]
    for name in names or [n for n in db["listed"] if not ELSEWHERE.fullmatch(n)]:
        device = db["devices"][name]
        chip = db["chips"][device["chip"]]
        for package, bond in sorted(device["bonds"].items()):
            pads = list(db["bonds"][bond]["pins"].values())
            rows.append("\t".join(map(str, (
                family(name, chip), name.upper(), f"{name}-{package}".upper(), package.upper(),
                8 * chip["count"]["clb"], sum(p.startswith("IOB_") for p in pads), chip["count"]["clocks"],
                chip["count"]["bram"], ",".join(device["speeds"][package])))))
    return "\n".join(rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--references", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "lib")
    args = parser.parse_args()
    if args.database:
        raw = args.database.read_bytes()
    else:
        request = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(request, timeout=60).read()
    need(hashlib.sha256(raw).hexdigest() == SHA256, "the database is not the pinned revision")
    db = compact(parse("\n".join(joined(raw.decode()))), ("S3_", "S3E_", "S3A_"))
    db["source"] = {"url": URL, "revision": REVISION, "sha256": SHA256, "license": "0BSD"}
    keep(db)
    blank = args.out / "open_spartan3_blank.tsv"
    if args.references:
        text, count = learn_blank(args.references, db)
        blank.write_text(text, encoding="utf-8", newline="\n")
        print(f"unused tiles from {count} images")
    db["blank"] = {}
    if blank.exists():
        for line in blank.read_text(encoding="utf-8").splitlines()[1:]:
            kind, a, b, *_ = line.split("\t")
            db["blank"][kind] = f"{int(a, 16) | int(b, 16):x}"
    from open_spartan3_grid import spartan3_grid
    used, listed = set(), []
    for name, device in db["devices"].items():
        grid = spartan3_grid(name, db)
        kinds = {t.kind for t in grid.tiles}
        used |= kinds
        if not {t.kind for t in grid.tiles if t.rects} - set(db["blank"]):
            listed.append(name)
        else:
            print(f"{name}: no unused state of", *sorted({t.kind for t in grid.tiles if t.rects} - set(db["blank"])))
        db["chips"][device["chip"]]["count"] = {
            "clb": sum(t.kind == "CLB" for t in grid.tiles), "bram": sum(t.kind.startswith("BRAM_S3") for t in grid.tiles),
            # Only the buffers at the bottom and top reach the whole device; those at the sides serve one half.
            "clocks": sum(k.startswith("BUFGMUX") for t in grid.tiles if t.kind.startswith(("CLK_S", "CLK_N"))
                          for k in db["tiles"][t.kind]["bels"])}
    db["listed"] = listed
    db["tiles"] = {k: v for k, v in db["tiles"].items() if k in used or k.startswith("GLOBAL")}
    data = json.dumps(db, separators=(",", ":"), sort_keys=True).encode()
    (args.out / "open_spartan3.json.gz").write_bytes(gzip.compress(data, 9, mtime=0))
    (args.out / "open_spartan3.tsv").write_text(catalog(db), encoding="utf-8", newline="\n")
    print(len(data), (args.out / "open_spartan3.json.gz").stat().st_size, "devices:", " ".join(listed))


if __name__ == "__main__":
    main()
