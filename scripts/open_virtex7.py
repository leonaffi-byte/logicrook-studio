#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Small vendor-free Virtex-7 builds. See results/open-virtex7/README.md."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_virtex6
from open_virtex5_blocks import fit, place_blocks
from open_virtex6 import IO, FF, cells, ports, standard
from open_virtex7_check import readback
from open_virtex7_codec import DB, PART, decode, encode, need
from open_virtex7_route import MUX, EDGES, origin, route
from open_virtex6_route import fabric, field, trace, write


STANDARDS = set(DB["drive"]["hr"])


def pins(text, db=DB, part=PART):
    return open_virtex6.pins(text, db, part)


def synthesize(args, folder):
    # Shared front end resolves nested tristates before synth_xilinx and
    # supplies each Yosys process its own TEMP and TMP directory.
    return open_virtex6.synthesize(args, folder, "xc7")


def io_kind(chip, x, y):
    bank = chip["banks"][f"{x},{y//50}"]
    shape = {0: "s", 49: "n"}.get(y%50, "pair")
    return f"io_{bank}_{shape}"


class Clocks:
    """Fabric to BUFGCTRL I0, then GCLK, BUFHCE and a shared two-column leaf."""
    def __init__(self, design):
        self.inputs, self.outputs, self.regions, self.pins = set(), {}, set(), []
        self.chip, self.fixed = design.chip, design.fixed
        self.x = self.chip["cols"].index("clk")
        self.mid = self.chip["clk"] * 50
        pads = {p["O"]: design.pins[design.labels[p["I"]]] for k, p, _ in design.items if k == "IBUF"}
        for k, p, _ in design.items:
            if k != "BUFG":
                continue
            need(p["I"] in pads and p["I"] not in self.inputs, "BUFG needs its own input pad")
            g = len(self.pins)
            need(g < len(DB["clocks"]), "at most two global clocks")
            slot = DB["clocks"][g]
            self.enable(self.mid-4, slot["inputs"])
            design.loads[p["I"]].append((self.x, self.mid-4, slot["pin"]))
            self.inputs.add(p["I"])
            self.outputs[p["O"]] = slot, g
            self.pins.append(pads[p["I"]])

    def enable(self, base, positions):
        for offset, bit in positions:
            y = self.chip["height"] + base//50 if offset == -1 else base+offset
            self.fixed[self.x, y] = self.fixed.get((self.x, y), 0) | 1 << bit

    def register(self, xy, net):
        need(net in self.outputs, "register clock must come from a global buffer")
        slot, g = self.outputs[net]
        x, y = xy
        r = y//50
        self.regions.add(r)
        row = r*50+25
        self.enable(row-4, slot["rows"]["W" if x <= self.x else "E"])
        # Each driven trunk segment enables both adjacent repeater terminals.
        points = [50*i+j for i in range(self.chip["regs"]) for j in (13, 37)]
        lo, hi = sorted((row, self.mid))
        for j, pos in enumerate(points):
            keys = []
            if lo < pos < hi:
                keys.append("S" if row < self.mid else "N")
            if pos > lo and (not j or points[j-1] < hi):
                keys.append("enableS")
            if pos < hi and (j+1 == len(points) or points[j+1] > lo):
                keys.append("enableN")
            self.enable(pos-1, [slot["repeat"][k] for k in keys])
        for offset, bit in slot["leaves"]["S" if y%50 < 25 else "N"]:
            key = (x & ~1) + offset, self.chip["height"] + r
            self.fixed[key] = self.fixed.get(key, 0) | 1 << bit
        return f"LCLK[{g}]"


def sites(chip, bounds, count, pads):
    """Start near the median pad, keeping short chains in one region."""
    cx, cy = [sorted(p[i] for p in pads)[len(pads)//2] for i in (0, 1)]
    cols = [x for x, col in enumerate(chip["cols"]) if col.startswith("clb")]
    cols.sort(key=lambda x: abs(x-cx))
    for radius in (12, max(chip["height"], len(chip["cols"]))):
        sites = [(x, y) for x in cols if abs(x-cx) <= radius
                 for y in range(max(0, cy-radius), min(chip["height"], cy+radius+1)) if bounds(x, y)]
        if len(sites) > count:
            break
    sites.sort(key=lambda p: abs(p[0]-cx)+abs(p[1]-cy))
    return sites, cy


def place(items, chip, bounds, pads):
    available, cy = sites(chip, bounds, len(items), pads)
    free = set(available)
    positions = {}
    carry = {i: p for i, (k, p, _) in enumerate(items) if k == "CARRY4"}
    above = {p["CI"]: i for i, p in carry.items() if p["CI"] != "0"}
    for first, p in carry.items():
        if p["CI"] != "0":
            continue
        chain = [first]
        while carry[chain[-1]]["CO"][3] in above:
            nxt = above[carry[chain[-1]]["CO"][3]]
            need(nxt not in chain, "carry loop")
            chain.append(nxt)
        need(len(chain) <= 50, "carry chain exceeds 50 sites")
        # Prefer centered chains and keep each cascade within one region.
        def fits(x, y):
            return (y%50 + len(chain) <= 50 and
                    all((x, y+j) in free for j in range(len(chain))))
        base = cy-len(chain)//2
        start = next(((x, y) for x, y in available if y == base and fits(x, y)), None)
        if start is None:
            start = next(((x, y) for x, y in available if fits(x, y)), None)
        need(start, "no space for carry chain")
        for j, i in enumerate(chain):
            positions[i] = (start[0], start[1]+j)
            free.remove(positions[i])
    need(set(positions) == set(carry), "carry input must come from the preceding CARRY4")
    slots = iter(xy for xy in available if xy in free)
    for i, (k, _, _) in enumerate(items):
        if k in FF or k.startswith(("LUT", "MUXF")):
            positions[i] = next(slots, None)
            need(positions[i], "placement full")
    return positions, slots


def placement_chip(part):
    chip = DB["chips"][part.split("-")[0]]
    # Limit both capacity checks and placement to the bonded VX550T span.
    if part.startswith("XC7VX550T-"):
        bottom = min(pad[1]//50 for pad in DB["packages"][part].values()) * 50
        chip = dict(chip, holes=chip["holes"] + [[0, len(chip["cols"]), 0, bottom]])
    return chip


class Design:
    def __init__(self, module, pinmap, part=PART, standard="LVCMOS18"):
        self.chip = placement_chip(part)
        self.graph = (*fabric(self.chip, EDGES, origin)[:-1], self.chip["holes"])
        need(standard in STANDARDS, "unsupported I/O standard")
        self.standard = standard
        self.pads = DB["packages"][part]
        self.module, self.pins = module, pinmap
        self.items = cells(module)
        self.labels = ports(module)
        need(set(self.labels.values()) == set(pinmap) and pinmap, "PCF must cover every port exactly")
        need(len(set(pinmap.values())) == len(pinmap), "duplicate ball")
        pads = [self.pads[k] for k in pinmap.values()]
        self.pos, slots = place(self.items, self.chip, self.graph[4], pads)
        self.drivers, self.loads, self.settings = {}, defaultdict(list), {}
        self.fixed = {}
        self.low_banks = set()
        self.used = set()
        self.clocks = Clocks(self)
        for k, p, _ in self.items:
            if k in ("LR_VRAM", "LR_VPRODUCT"):
                for name, value in p.items():
                    if not name.startswith(("DO", "P")):
                        self.used.update(value if isinstance(value, list) else [value])
            elif k == "CARRY4":
                self.used.update(p["S"] + p["DI"] + [p["CYINIT"]])
            elif k in FF:
                self.used.update((p["D"], p["CE"], p[FF[k]]))
            elif k.startswith(("LUT", "MUXF")):
                self.used.update(v for n, v in p.items() if n != "O")
            elif k in IO and k != "IBUF":
                self.used.update((p["I"], p.get("T", "0")))
        need(not self.clocks.inputs & self.used, "BUFG input must be dedicated")
        # Keep block traffic on the same side of the configuration cutout as most pads.
        anchor = tuple(sorted(p[i] for p in pads)[len(pads)//2] for i in (0, 1))
        place_blocks(self, DB, anchor)
        seen = set()
        for i, (k, p, init) in enumerate(self.items):
            if k in IO:
                pad = p[{"IBUF": "I", "OBUF": "O", "OBUFT": "O", "IOBUF": "IO"}[k]]
                need(pad in self.labels and pad not in seen, "invalid I/O connection")
                seen.add(pad)
                self.pad(k, p, pinmap[self.labels[pad]])
            elif k not in ("BUFG", "LR_VRAM", "LR_VPRODUCT"):
                self.logic(self.pos[i], k, p, init)
        need(seen == set(self.labels), "port without a pad")
        # A constant-low data input needs a driven zero. Unused IMUXes pull high.
        if "0" in self.loads:
            xy = next(slots, None)
            need(xy, "no free constant site")
            self.drive("0", xy, self.slice(xy), "A")
            self.set(xy, self.slice(xy), "A6LUT", 0)
        need(len(self.drivers) == len(set(self.drivers.values())), "overlapping outputs")

    def slice(self, xy):
        return self.chip["cols"][xy[0]] + ".SLICE[0]"

    def set(self, xy, bel, name, value):
        bits, values = DB["bel"][bel][1][name]
        self.settings[xy, bel, name] = (bits, values[value] if values else value)

    def drive(self, net, xy, bel, pin):
        need(net not in self.drivers, f"duplicate driver for {net}")
        self.drivers[net] = (*xy, DB["bel"][bel][0][pin])

    def load(self, net, xy, bel, pin):
        node = origin(*xy, DB["bel"][bel][0][pin])
        if net == "1":
            need(MUX[node[2]][1].get("TIE_1") == 0, "no constant-high selection")
        else:
            need(net != "x", "undefined signal")
            self.loads[net].append(node)

    def pad(self, k, p, ball):
        x, y, n = self.pads[ball]
        xy = x, y
        bank = self.chip["banks"][f"{x},{y//50}"]
        need(self.standard in DB["drive"][bank], f"{ball}: HP pads require LVCMOS18")
        codes = DB["drive"][bank][self.standard]
        kind = io_kind(self.chip, x, y)
        b, o = f"{kind}.IOB[{n}]", f"{kind}.OLOGIC[{n}]"
        self.set(xy, b, "PULL", "NONE")
        output = k != "IBUF"
        if k in ("IBUF", "IOBUF"):
            need(kind.endswith("pair"), f"{ball}: single-site inputs unsupported")
            self.set(xy, b, "IBUF_MODE", "CMOS" if self.standard == "LVCMOS18" else "CMOS_HV")
            ilogic = f"{kind}.ILOGIC[{n}]"
            self.set(xy, ilogic, "ZINV_D", 1)
            self.drive(p["O"], xy, ilogic, "O")
        if bank == "hr":
            if self.standard == "LVCMOS18" and (x, y//50) not in self.low_banks:
                self.low_banks.add((x, y//50))
                # STEPDOWN is shared by all sites, even unbonded ones.
                write(self.fixed, (x, self.chip["height"]+y//50), *DB["bias"])
                for row in range(50):
                    yy = y//50*50 + row
                    bel = io_kind(self.chip, x, yy) + f".IOB[{int(row != 0 and row%2 == 0)}]"
                    self.set((x, yy), bel, "LOW_VOLTAGE", 1)
            self.set(xy, b, "HR_OUTPUT_MISC", codes["OUTPUT_MISC"] if output else 0)
        for a in ("PDRIVE", "NDRIVE"):
            self.set(xy, b, ("HR_" if bank == "hr" else "V7_") + a, codes[a] if output else 0)
        if output:
            self.set(xy, b, "OUTPUT_ENABLE", 3)
            for a in ("PSLEW", "NSLEW"):
                self.set(xy, b, ("HR_" if bank == "hr" else "V6_") + a, codes[a + "_SLOW"])
            self.set(xy, o, "V5_MUX_O", "D1")
            self.set(xy, o, "V5_MUX_T", "T1")
            self.set(xy, o, "RANK3_USED", 0)
            self.set(xy, o, "D1", 0)
            self.load(p["I"], xy, o, "D1")
            t = p.get("T", "0")
            self.set(xy, o, "T1", int(t == "0"))
            self.load("1" if t == "0" else t, xy, o, "T1")

    def logic(self, xy, k, p, init):
        b = self.slice(xy)
        if k.startswith("LUT"):
            n = int(k[-1])
            for j in range(n):
                self.load(p[f"I{j}"], xy, b, f"A{j+1}")
            self.set(xy, b, "A6LUT", sum(init << i for i in range(0, 64, 1 << n)))
            self.drive(p["O"], xy, b, "A")
        elif k in ("MUXF7", "MUXF8"):
            # UG474. Each external mux input is brought
            # into the slice on an identity LUT. F8 takes the two F7 outputs
            # with CX and AX tied high (C and A selected).
            route_luts, select = ("DC", "C") if k == "MUXF7" else ("CA", "B")
            for i, a in enumerate(route_luts):
                self.load(p[f"I{i}"], xy, b, a + "1")
                self.set(xy, b, a + "6LUT", 0xaaaaaaaaaaaaaaaa)
            self.load(p["S"], xy, b, select + "X")
            self.set(xy, b, "MUX_" + select + "OUT", k[-2:])
            self.drive(p["O"], xy, b, select + "MUX")
        elif k in FF:
            hclk = self.clocks.register(xy, p["C"])
            self.set(xy, b, "CLK", int(k.endswith("_1")))
            k = k.removesuffix("_1")
            self.drive(p["Q"], xy, b, "AQ")
            self.load(p["D"], xy, b, "AX")
            self.set(xy, b, "MUX_FFA", "AX")
            self.set(xy, b, "FFA_INIT", init)
            self.set(xy, b, "FFA_SRVAL", int(k in ("FDSE", "FDPE")))
            self.set(xy, b, "FF_SR_SYNC", int(k in ("FDRE", "FDSE")))
            for name, net, bypass in (("CE", p["CE"], "1"), ("SR", p[FF[k]], "0")):
                self.set(xy, b, "FF_" + name + "_ENABLE", int(net != bypass))
                if net != bypass:
                    self.load(net, xy, b, name)
            w = DB["bel"][b][0]["CLK"]
            bits, choices = MUX[w]
            self.settings[xy, "INT", w] = bits, choices[hclk]
        else:
            if p["CI"] != "0":
                need(p["CYINIT"] == "0", "both carry inputs driven")
                self.set(xy, b, "CYINIT", "CIN")
            elif p["CYINIT"] in ("0", "1"):
                self.set(xy, b, "PRECYINIT", "CONST_" + p["CYINIT"])
            else:
                self.set(xy, b, "PRECYINIT", "AX")
                self.load(p["CYINIT"], xy, b, "AX")
            for j, a in enumerate("ABCD"):
                # O5 = DI, O6 = S. A6 is the default pull-up.
                lut = 0
                for offset, key, pattern, pin in ((0, "DI", 0xcccccccc, "2"), (32, "S", 0xaaaaaaaa, "1")):
                    net = p[key][j]
                    if net in ("x", "0"):
                        continue
                    self.load(net, xy, b, a + pin)
                    lut |= pattern << offset
                self.set(xy, b, a + "6LUT", lut)
                self.set(xy, b, "MUX_" + a + "CY0", "O5")
                out, co = p["O"][j], p["CO"][j]
                need(out not in self.used or co not in self.used, "sum and carry share one output mux")
                if out in self.used or co in self.used:
                    self.set(xy, b, "MUX_" + a + "OUT", "XOR" if out in self.used else "CY")
                    self.drive(out if out in self.used else co, xy, b, a + "MUX")

    def configured(self):
        result = self.fixed.copy()
        for (xy, _, _), (bits, value) in self.settings.items():
            write(result, xy, bits, value)
        return result

    def build(self):
        tiles = self.configured()
        # IMUX_FAN can also be a through wire. Keep earlier nets off the
        # RAM and DSP inputs, including pins which must stay pulled high.
        reserved = set()
        if self.blocks:
            reserved.update(p for sinks in self.loads.values() for p in sinks if p[2].startswith("IMUX_FAN["))
            reserved.update((*xy, name) for xy, bel, name in self.settings
                            if bel == "INT" and name.startswith("IMUX_FAN["))
        self.switches = route(self.drivers, self.loads, tiles, MUX, self.graph, reserved)
        return tiles

    def check(self, tiles):
        for (xy, b, a), (bits, value) in self.settings.items():
            need(field(tiles.get(xy, 0), bits) == value, f"wrong {b}.{a} at {xy}")
        return trace(tiles, self.drivers, self.loads, self.configured(), MUX, self.graph[1])


def run(args):
    part = args.device.upper()
    need(part in DB["packages"], f"unsupported Virtex-7 part {part}, see open_virtex7.tsv")
    need(not args.out.exists(), "output directory already exists")
    need(args.pcf.stat().st_size <= 1024 * 1024, "PCF exceeds 1 MiB")
    text = args.pcf.read_text()
    pinmap = pins(text, DB, part)
    need(args.iostandard in STANDARDS, "expected LVCMOS18 or HR-only LVCMOS25/33")
    args.iostandard = standard(text, args.iostandard)
    need(args.iostandard in STANDARDS, "expected LVCMOS18 or HR-only LVCMOS25/33")
    chip = DB["chips"][part.split("-")[0]]
    for pin in pinmap.values():
        x, y, _ = DB["packages"][part][pin]
        bank = chip["banks"][f"{x},{y//50}"]
        need(args.iostandard in DB["drive"][bank], f"{pin}: HP pads require LVCMOS18")
    module = fit(args, "xc7", DB, part, open_virtex6.synthesize, chip=placement_chip(part))
    design = Design(module, pinmap, part, args.iostandard)
    raw = encode(design.build(), args.top, part)
    tiles = decode(raw, args.top, part=part)
    readback(Design(module, pinmap, part, args.iostandard), tiles)
    result = dict(part=part, family="Virtex-7", readback=True,
                  sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), pins=len(pinmap),
                  switches=design.switches, cells=Counter(k for k, _, _ in design.items),
                  block_rams=design.n_ram, multipliers=design.n_product,
                  clocks=len(design.clocks.pins), clock_pin=next(iter(design.clocks.pins), None),
                  clock_pins=design.clocks.pins, clock_regions=sorted(design.clocks.regions),
                  iostandard=args.iostandard, drive_ma=12, slew="SLOW")
    args.out.mkdir(parents=True)
    try:
        (args.out / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", newline="\n")
        (args.out / "design.bit").write_bytes(raw)
    except OSError:
        (args.out / "design.bit").unlink(missing_ok=True)
        raise
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", required=True)
    ap.add_argument("--widemux", action="store_true", help="infer dedicated wide muxes")
    ap.add_argument("--iostandard", default="LVCMOS18")
    ap.add_argument("--source", type=Path, action="append", required=True)
    ap.add_argument("--pcf", type=Path, required=True)
    ap.add_argument("--top", required=True)
    ap.add_argument("--yosys", required=True)
    ap.add_argument("--out", required=True, type=Path)
    try:
        print(json.dumps(run(ap.parse_args()), sort_keys=True))
    except (ValueError, OSError, KeyError, IndexError, TypeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Virtex-7: {exc}")


if __name__ == "__main__":
    main()
