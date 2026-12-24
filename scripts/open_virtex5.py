#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Small vendor-free Virtex-5 builds. See results/open-virtex5/README.md."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate
from open_virtex5_check import readback
from open_virtex5_codec import DB, PART, blank, decode, encode, need
from open_virtex5_route import MUX, EDGES, fabric, field, origin, route, trace, write

ID = r"[A-Za-z_][A-Za-z_0-9$]*"
IO = ("IBUF", "OBUF", "OBUFT", "IOBUF")
FF = {"FDRE": "R", "FDSE": "S", "FDCE": "CLR", "FDPE": "PRE"}
FF.update({k + "_1": v for k, v in FF.items()})
# One measured AH15 -> CLK_IOB_S -> BUFGCTRL0 -> east HCLK_ROW0 path.
# Spine coordinates from the published counter, with the row at Y110.
SPINE = {(64, 55): 0x104 << 128, (64, 71): 0x2000, (64, 76): 4 | (0xb0 << 64),
         (64, 110): 0x2240 << 128}


STANDARD = re.compile(r"(?<=set_io)\s+-io_std\s+(\w+)")


def standard(text, default):
    """The I/O standard of the image. All pads share it, because the banks of a board are not known here."""
    lines = [line for line in (line.partition("#")[0].strip() for line in text.splitlines()) if line]
    found = {m[1].upper() if (m := STANDARD.search(line)) else default for line in lines}
    need(len(found) <= 1, "give every pad the same -io_std")
    return found.pop() if found else default


def pins(text, db=DB, part=PART):
    result = {}
    for i, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(rf"set_io\s+({ID}(?:\[\d+\])?)\s+([a-zA-Z]+\d+)", STANDARD.sub("", line))
        need(m, f"PCF line {i}: expected set_io [-io_std STANDARD] PORT BALL")
        pin = m[2].upper()
        need(pin in db["packages"][part], f"{pin} is not a bonded user pad on {part}")
        need(pin not in result.values() and m[1] not in result, f"PCF line {i}: duplicate pin or port")
        result[m[1]] = pin
    return result


def synthesize(args, folder, family="xc5v"):
    need(len(args.top) <= 255 and re.fullmatch(ID, args.top), "invalid top")
    need(sum(path.stat().st_size for path in args.source) <= 4 * 1024 * 1024, "sources exceed 4 MiB")
    commands = []
    for i, path in enumerate(args.source):
        need(path.suffix.lower() in (".v", ".sv"), "expected .v or .sv")
        need(path.stat().st_size <= 1024 * 1024, "source exceeds 1 MiB")
        (folder / f"s{i}.sv").write_bytes(path.read_bytes())
        commands.append(f"read_verilog -sv s{i}.sv")
    yosys = str(Path(args.yosys).resolve()) if Path(args.yosys).is_file() else args.yosys
    commands = open_tristate.resolve(yosys, folder, commands, args.top)
    commands += [f"hierarchy -check -top {args.top}", "proc", "flatten", "tribuf -logic", "opt_clean",
                 "check -assert"]
    command = (f"synth_xilinx -family {family} -top {args.top} -flatten -nowidelut "
               "-nosrl -nolutram -nobram -nodsp")
    if family == "xc4v":
        command += " -nocarry"
    if family in ("xc4v", "xc5v", "xc6v"):
        from open_virtex5_blocks import synthesis
        commands += synthesis(folder, command, family, getattr(args, "ram_cost", 1),
                              getattr(args, "min_product", 4))
    else:
        commands.append(command)
    # Drop library definitions before export, including on Yosys without write_json -selected.
    commands += ["check -assert", f"delete =* {args.top} %d", "write_json net.json"]
    (folder / "run.ys").write_text("\n".join(commands) + "\n")
    # Yosys on Windows picks predictable temporary names.
    # Builds that share TEMP can mix their logic.
    done = subprocess.run([yosys, "-Q", "-T", "-q", "run.ys"], cwd=folder, capture_output=True,
                          text=True, errors="replace", timeout=120, stdin=subprocess.DEVNULL,
                          env=dict(os.environ, TEMP=str(folder), TMP=str(folder)))
    if done.returncode:
        raise ValueError("Yosys failed: " + (done.stdout + done.stderr)[-500:])
    path = folder / "net.json"
    need(path.stat().st_size < 32 * 1024 * 1024, "netlist exceeds 32 MiB")
    module = json.loads(path.read_bytes())["modules"][args.top]
    # Newer Yosys keeps source locations for flattened instances as $scopeinfo.
    # They have no electrical pins and are absent from earlier Yosys releases.
    module["cells"] = {name: cell for name, cell in module["cells"].items()
                       if cell["type"] != "$scopeinfo" or cell["connections"]}
    return module


def cells(module):
    # Do not silently discard physical constraints carried through synthesis.
    forbidden = {"IOSTANDARD", "DRIVE", "SLEW", "LOC", "PACKAGE_PIN", "PULLUP", "PULLDOWN", "DIFF_TERM"}
    for group in ("netnames", "cells"):
        for obj in module.get(group, {}).values():
            attrs = {k.upper() for k in obj.get("attributes", {})}
            need(not attrs & forbidden, f"unsupported physical attributes: {sorted(attrs & forbidden)}")
    result = []
    for c in module["cells"].values():
        k = c["type"]
        p = {n: v[0] if len(v) == 1 else v for n, v in c["connections"].items()}
        params = c.get("parameters", {})
        need(not any(n.startswith("IS_") and int(v, 2) for n, v in params.items()), "inverted primitive pin")
        if k in ("LR_VRAM", "LR_VPRODUCT"):
            result.append((k, p, params))
            continue
        if k == "INV":
            k, p, params = "LUT1", {"I0": p["I"], "O": p["O"]}, {"INIT": "01"}
        need(k in IO or k in FF or k in ("CARRY4", "BUFG") or re.fullmatch("LUT[1-6]", k),
             f"unsupported Yosys primitive {k}")
        need(not set(params) - {"INIT"}, f"unsupported {k} parameters")
        init = params.get("INIT", "0").replace("x", "0")
        result.append((k, p, int(init, 2)))
    need(len(result) <= 6000, "design exceeds 6000 cells")
    return result


def ports(module):
    labels = {}
    for name, port in module["ports"].items():
        need(re.fullmatch(ID, name), "escaped port names are unsupported")
        count = len(port["bits"])
        for i, bit in enumerate(port["bits"]):
            index = port.get("offset", 0) + (count - 1 - i if port.get("upto") else i)
            labels[bit] = name if count == 1 else f"{name}[{index}]"
    return labels


def clock_site(chip, pad):
    x, y, i = pad
    if i != 1 or x != chip["cols"].index("cfg"):
        return None
    lo, hi = chip["iob"]
    size = 16 if chip["height"] == chip["regs"]*16 else 10
    if lo <= y < lo+size and y < chip["mid"]-size:
        return "S", lo, y-lo
    if hi-size <= y < hi and y >= chip["mid"]+size:
        return "N", hi-size, y-hi+size
    return None


def enable(fixed, spine, base, fields, hclk=None):
    for row, bit in fields:
        key = spine, hclk if row == -1 else base+row
        fixed[key] = fixed.get(key, 0) | (1 << bit)


class Clocks:
    """Two independent dedicated inputs. Assign a distinct HCLK to each BUFG."""
    def __init__(self, design, db, n):
        self.chip, self.table = design.chip, db["clocks"]
        self.fixed, self.size = design.fixed, 4*n
        self.spine = len(self.chip["cols"])
        self.inputs, self.outputs, self.pins, self.regions = set(), {}, [], set()
        pads = {p["O"]: design.pins[design.labels[p["I"]]] for k, p, _ in design.items if k == "IBUF"}
        bufgs = [p for k, p, _ in design.items if k == "BUFG"]
        need(len(bufgs) <= 2, "at most two BUFG clocks supported")
        for slot, p in enumerate(bufgs):
            ball = pads.get(p["I"])
            site = clock_site(self.chip, design.pads[ball]) if ball else None
            need(site and p["I"] not in self.inputs, "BUFG requires a distinct dedicated CLKPAD input")
            side, base, index = site
            path = self.table[side+str(slot)]
            enable(self.fixed, self.spine, base, path["pads"][index])
            enable(self.fixed, self.spine, self.chip["mid"]-2*n, path["ctrl"])
            if n == 4:
                for end in (0, self.chip["height"]-1):
                    enable(self.fixed, self.spine, end, [(0, b) for b in self.table["global_term"]])
            self.inputs.add(p["I"])
            self.pins.append(ball)
            self.outputs[p["O"]] = (path, 3-slot if n == 4 else slot)

    def register(self, xy, net):
        need(net in self.outputs, "register clock must be driven by BUFG")
        path, h = self.outputs[net]
        x, y = xy
        region = y//self.size
        direction = "W" if x < self.chip["cols"].index("cfg") else "E"
        hclk = self.chip["height"]+region
        enable(self.fixed, self.spine, region*self.size+self.size//2-1, path["rows"][direction+str(h)], hclk)
        enable(self.fixed, x, hclk, [(0, self.table["horizontal"][str(h)])])
        if "row_term" in self.table:
            end = 0 if direction == "W" else self.spine-1
            enable(self.fixed, end, hclk, [(0, b) for b in self.table["row_term"]])
        self.regions.add(region)
        return f"HCLK[{h}]"


def sites(chip, bounds, n, large):
    """Keep the original small-design order. Then walk adjacent sites in alternating directions."""
    mid, cols = chip["mid"], chip["cols"]
    cfg = cols.index("cfg")
    cx = min(cfg+12, len(cols)-2) if n == 5 else max(1, cfg-8)
    cy = min(mid+30, chip["height"]-10) if n == 5 else mid+7
    columns = [x for x, col in enumerate(cols) if col.startswith("clb")]
    if n == 5:
        columns.sort(key=lambda x: abs(x-cx))
    first = [(x, y) for x in columns if (cfg < x <= cfg+23 if n == 5 else x < cfg)
             for y in range(cy//(4*n)*4*n, cy//(4*n)*4*n+4*n) if bounds(x, y)]
    first.sort(key=lambda p: abs(p[0]-cx)+abs(p[1]-cy))
    if large:
        first = []
    used = set(first)
    rest = [(x, y) for j, x in enumerate(sorted(columns))
            for y in (range(chip["height"]) if j%2 == 0 else reversed(range(chip["height"])))
            if (x, y) not in used and bounds(x, y)]
    return first+rest, cy


def place(items, chip, bounds):
    available, cy = sites(chip, bounds, 5, len(items) > 400)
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
        need(len(chain) <= 20, "carry chain exceeds 20 sites")
        # Prefer centered chains and keep each cascade within one region.
        def fits(x, y):
            return (y%20 + len(chain) <= 20 and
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
        if k in FF or k.startswith("LUT"):
            positions[i] = next(slots, None)
            need(positions[i], "placement full")
    return positions, slots


class Design:
    def __init__(self, module, pinmap, part=PART, standard="LVCMOS25"):
        self.chip = DB["chips"][part.split("-")[0]]
        self.graph = fabric(self.chip, EDGES, origin)
        self.drive_codes = DB["drive"][standard]
        self.pads = DB["packages"][part]
        self.module, self.pins = module, pinmap
        self.items = cells(module)
        self.labels = ports(module)
        need(set(self.labels.values()) == set(pinmap) and pinmap, "PCF must cover every port exactly")
        self.pos, slots = place(self.items, self.chip, self.graph[4])
        self.drivers, self.loads, self.settings = {}, defaultdict(list), {}
        self.fixed = {}
        self.used = set()
        self.clocks = Clocks(self, DB, 5)
        for k, p, _ in self.items:
            if k in ("LR_VRAM", "LR_VPRODUCT"):
                for name, value in p.items():
                    if not name.startswith(("DO", "P")):
                        self.used.update(value if isinstance(value, list) else [value])
            elif k == "CARRY4":
                self.used.update(p["S"] + p["DI"] + [p["CYINIT"]])
            elif k in FF:
                self.used.update((p["D"], p["CE"], p[FF[k]]))
            elif k.startswith("LUT"):
                self.used.update(v for n, v in p.items() if n != "O")
            elif k in IO and k != "IBUF":
                self.used.update((p["I"], p.get("T", "0")))
        need(not self.clocks.inputs & self.used, "BUFG input must be dedicated")
        from open_virtex5_blocks import place_blocks
        place_blocks(self, DB)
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
            need(MUX[node[2]][1].get("PULLUP") == 0, "no constant-high selection")
        else:
            need(net != "x", "undefined signal")
            self.loads[net].append(node)

    def pad(self, k, p, ball):
        x, y, n = self.pads[ball]
        xy = x, y
        b, o = f"io.IOB[{n}]", f"io.OLOGIC[{n}]"
        self.set(xy, b, "PULL", "NONE")
        output = k != "IBUF"
        if k in ("IBUF", "IOBUF"):
            self.set(xy, b, "IBUF_MODE", "CMOS")
            self.set(xy, b, "I_INV", 0)
            if p["O"] in self.clocks.inputs:
                need(k == "IBUF", "clock pad must be input only")
            else:
                self.drive(p["O"], xy, f"io.ILOGIC[{n}]", "O")
        for a in ("PDRIVE", "NDRIVE"):
            self.set(xy, b, "V4_" + a, self.drive_codes[a] if output else 0)
        if output:
            self.set(xy, b, "OUTPUT_ENABLE", 3)
            for a in ("PSLEW", "NSLEW", "OUTPUT_MISC"):
                self.set(xy, b, "V5_" + a, self.drive_codes[a + ("_SLOW" if a != "OUTPUT_MISC" else "")])
            self.set(xy, o, "V5_MUX_O", "D1")
            self.set(xy, o, "V5_MUX_T", "T1")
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
        result = blank(self.chip)
        result.update(self.fixed)
        for (xy, _, _), (bits, value) in self.settings.items():
            write(result, xy, bits, value)
        return result

    def build(self):
        tiles = self.configured()
        self.switches = route(self.drivers, self.loads, tiles, MUX, self.graph)
        return tiles

    def check(self, tiles):
        for (xy, b, a), (bits, value) in self.settings.items():
            need(field(tiles.get(xy, 0), bits) == value, f"wrong {b}.{a} at {xy}")
        return trace(tiles, self.drivers, self.loads, self.configured(), MUX, self.graph[1])


def run(args, family="xc5v", db=DB, design_class=Design, writer=encode, reader=decode, check=readback):
    part = args.device.upper()
    need(part in db["packages"], "only these parts are supported: " + ", ".join(db["packages"]))
    need(not args.out.exists(), "output directory already exists")
    need(args.pcf.stat().st_size <= 1024 * 1024, "PCF exceeds 1 MiB")
    text = args.pcf.read_text()
    pinmap = pins(text, db, part)
    args.iostandard = standard(text, args.iostandard)
    need(args.iostandard in db["drive"], "expected LVCMOS25 or LVCMOS33")
    from open_virtex5_blocks import fit
    module = fit(args, family, db, part, synthesize)
    design = design_class(module, pinmap, part, args.iostandard)
    raw = writer(design.build(), args.top, part)
    tiles = reader(raw, args.top, part=part)
    check(design_class(module, pinmap, part, args.iostandard), tiles)
    result = dict(part=part, family="Virtex-4" if family == "xc4v" else "Virtex-5",
                  sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), pins=len(pinmap),
                  block_rams=design.n_ram, multipliers=design.n_product,
                  switches=design.switches, cells=Counter(k for k, _, _ in design.items),
                  clocks=len(design.clocks.pins), clock_pin=next(iter(design.clocks.pins), None),
                  clock_pins=design.clocks.pins, clock_regions=sorted(design.clocks.regions),
                  iostandard=args.iostandard, drive_ma=12, slew="SLOW")
    args.out.mkdir(parents=True)
    try:
        (args.out / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        (args.out / "design.bit").write_bytes(raw)
    except OSError:
        (args.out / "design.bit").unlink(missing_ok=True)
        raise
    return result


def main(label="Virtex-5", **profile):
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", required=True)
    ap.add_argument("--iostandard", default="LVCMOS25")
    ap.add_argument("--source", type=Path, action="append", required=True)
    ap.add_argument("--pcf", type=Path, required=True)
    ap.add_argument("--top", required=True)
    ap.add_argument("--yosys", required=True)
    ap.add_argument("--out", required=True, type=Path)
    try:
        print(json.dumps(run(ap.parse_args(), **profile), sort_keys=True))
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"{label}: {exc}")


if __name__ == "__main__":
    main()
