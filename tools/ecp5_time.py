#!/usr/bin/env python3
# ecp5_time.py [options] <design.bit>   static timer for a routed ECP5 bitstream, the counterpart of icetime on iCE40: worst
# path and fmax per clock, max delay for every other launch -> capture pair, each path split into clk-to-q, logic, carry,
# routing and setup. Reads only the bitstream (and its text .config for EBR / DSP settings), nothing from the place and route.
#
# How: Project Trellis decodes the .bit; tools/ecp_vlog.py's gen_config_graph gives the configured connections (wires and bel
# pins); this file adds the bels' timing arcs and walks the longest path from every start point, per launch clock.
# Delays: Trellis' database/ECP5/timing/speed_<n> (cells.json for bels, interconnect.json for pip classes named by
# timing/util/pip_classes.py). A pip delay is base + fanout * adder, fanout = used pips leaving its source wire.
#
# --model (the same database numbers either way):
#   nextpnr (default): the conventions nextpnr-ecp5 builds its chipdb with, so that the two can be compared number by number:
#     pip base x 1.1, base and adder truncated to integer ps, 50 ps for pips without a class, zero for "F5" / "FX" / "FCO"
#     source wires and "FXA" / "FXB" / "FCI" sink wires, carry split per half slice, no WCK -> F arc for distributed RAM.
#   db: the database as it stands: no margin, no truncation, zero only for the dedicated carry and wide-mux wires (nextpnr's
#     substring test also zeroes the plain LUT output wire F5), A0 -> F1 of a CCU2 from its own entry, Q1 / M1 / pin specific
#     entries, write clock -> read data of distributed RAM, SIGNED -> P of a multiplier.
#   Speed grades: nextpnr's importer numbers the pip classes from grade 6: at another grade a class that grade 6 lacks, or that the grade itself lacks, is a default
#     50 ps pip. The nextpnr model copies that (the db model takes the grade's own table). All dies and grades: results/ecp5-coverage.md.
#   --f5-fix: the nextpnr model with only the zero-delay F5 wire corrected, to see what that alone does.
#
# The clock network is ideal in both: clock pins have arrival 0, and everything behind a DCCA / DCS (global routing, also a
# promoted reset or enable) has zero delay, as nextpnr's is_global nets do. A clock not driven by a global buffer gets a warning;
# unlike nextpnr, its routing is not counted as skew.
# Not timed: IOLOGIC registers and DCU, DQS, DDRDLL ports (warning when configured); an ALU54 in use is an error.
# Options: --config <design.config> (settings of EBR and MULT18: Trellis cannot decode them from a .bit; required when they are
#   used; scripts/check.sh proves that ecppack(config) == bit), --speed <6, 7, 8 or 8_5G; default 6, on LFE5UM5G parts 8_5G, which is nextpnr's --speed 8 there>, -v (every pip of each path), --dump <file> (the
#   worst path to every endpoint), --json <file>, --mhz (print only the lowest fmax), --package <pkg> [--lpf <f>] (pin names), --stats.
# Env: TRELLIS (prjtrellis checkout, default /root/lattice/prjtrellis), PYTRELLIS (default /opt/lattice-oss/lib/trellis).
import argparse, json, os, re, resource, sys, time
from collections import defaultdict

T = os.environ.get("TRELLIS", "/root/lattice/prjtrellis")
for p in (os.environ.get("PYTRELLIS", "/opt/lattice-oss/lib/trellis"), T + "/util/common", T + "/timing/util", T + "/tools"):
    sys.path.insert(0, p)
import pytrellis
_grg = pytrellis.Chip.get_routing_graph
pytrellis.Chip.get_routing_graph = lambda self, lutperm=False, split=False: _grg(self, lutperm, split)	# as tools/ecp_vlog_run.py
import database
import ecp_vlog
import pip_classes

ASYNC = "<async>"
ABCD = "ABCD"
warnings = []


def warn(msg):
    if msg not in warnings:
        warnings.append(msg)
        print("warning: " + msg, file=sys.stderr)


# ---- timing database


class Db:
    """delays in ps from Trellis' timing database, by the conventions of --model"""

    def __init__(self, grade, model, f5_fix=False):
        root = os.path.join(database.get_db_root(), "ECP5", "timing", f"speed_{grade}")
        self.exact = model == "db"
        self.f5_fix = self.exact or f5_fix
        self.paths = defaultdict(dict)	# cell -> (from pin, to pin) -> ps
        self.setups = defaultdict(dict)	# cell -> pin -> ps
        for cell, entries in json.load(open(os.path.join(root, "cells.json"))).items():
            for e in entries:
                if e["type"] == "IOPath":
                    frm = e["from_pin"][1] if isinstance(e["from_pin"], list) else e["from_pin"]
                    self.paths[cell][frm, e["to_pin"]] = max(e["rising"][2], e["falling"][2])
                elif e["type"] == "SetupHold" and not isinstance(e["pin"], list):
                    self.setups[cell].setdefault(e["pin"], e["setup"][2])	# first entry for a pin, as nextpnr's lookup
        self.pips = {}	# class -> (base, adder)
        grade6 = json.load(open(os.path.join(root, "..", "speed_6", "interconnect.json")))	# nextpnr knows the classes of grade 6 only
        for cls, d in json.load(open(os.path.join(root, "interconnect.json"))).items():
            if self.exact:
                self.pips[cls] = (d["delay"][2], d["fanout"][2])
            elif cls in grade6:
                self.pips[cls] = (int(d["delay"][2] * 1.1), int(d["fanout"][2]))
        self.cls_cache = {}

    def pip_class(self, s, d):
        """class of the pip s -> d (nodes): a name in interconnect.json, "zero" or "default" """
        key = (s.name, d.name, d.x - s.x, d.y - s.y)
        c = self.cls_cache.get(key)
        if c is None:
            c = self.cls_cache[key] = self._pip_class(f"R{s.y}C{s.x}_{s.name}", f"R{d.y}C{d.x}_{d.name}", s.name)
        return c

    def _pip_class(self, frm, to, sbase):
        if "FCO" in frm or "FCI" in to or "FXA" in to or "FXB" in to:
            return "zero"
        if re.match(r"(F5[A-D]|FX)", sbase) if self.f5_fix else ("F5" in frm or "FX" in frm):
            return "zero"
        try:
            c = pip_classes.get_pip_class(frm, to)
        except (AssertionError, ValueError):	# wires outside the pip class naming (global tree, added by ecp_vlog)
            c = None
        return c if c in self.pips else "default"

    def pip(self, cls, fanout):
        if cls == "zero":
            return 0
        if cls == "default":
            return 50
        base, adder = self.pips[cls]
        return base + fanout * adder


# ---- configuration


def tile_enums(tiles_by_loc):
    """(x, y) -> {enum: value} of the logic tile there (a value equal to the enum's default is not listed)"""
    res = {}
    for loc, tl in tiles_by_loc.items():
        for td in tl:
            if td.tile.info.type.startswith("PLC2"):
                res[loc] = {e.name: e.value for e in td.cfg.cenums}
    return res


def read_config(path):
    """text configuration: (tile name -> {enum: value}, tile group name -> tiles); a group is named by its first tile"""
    tiles, groups, cur = {}, {}, None
    for line in open(path):
        line = line.strip()
        if line.startswith(".tile ") or line.startswith(".tile_group "):
            cur = tiles.setdefault(line.split()[1], {})
            if line.startswith(".tile_group "):
                groups[line.split()[1]] = line.split()[1:]
        elif line.startswith("."):
            cur = None
        elif cur is not None and line.startswith("enum: "):
            _, name, value = line.split(None, 2)
            cur[name] = value
    return tiles, groups


class HardConfig:
    """settings of the bels a .bit does not tell (EBR, MULT18), from the text configuration"""

    def __init__(self, path):
        self.tiles, self.groups = read_config(path) if path else (None, None)
        self.path = path

    def need(self, what):
        if self.tiles is None:
            sys.exit(f"ecp5_time.py: {what} in use: its settings cannot be read from a .bit, give --config <design.config>")

    def ebr(self, x, y, k):
        self.need("EBR")
        for tname, cfg in self.tiles.items():
            if tname.startswith(f"MIB_R{y}C{x}:") and f"EBR{k}.MODE" in cfg:
                return {n.split(".", 1)[1]: v for n, v in cfg.items() if n.startswith(f"EBR{k}.")}
        sys.exit(f"ecp5_time.py: no EBR{k} at R{y}C{x} in {self.path}: is this the configuration of this bitstream?")

    def dsp(self, x, y, bel):
        self.need("MULT18")
        for g, members in self.groups.items():
            if any(t.startswith(f"MIB_R{y}C{x}:") for t in members) and f"{bel}.MODE" in self.tiles[g]:
                return {n.split(".", 1)[1]: v for n, v in self.tiles[g].items() if n.startswith(bel + ".")}
        return {}

    def alu_in_use(self):
        if self.tiles:
            for g, cfg in self.tiles.items():
                for n, v in cfg.items():
                    if re.fullmatch(r"ALU54_\d\.MODE", n) and v != "NONE":
                        return g
        return None


# ---- the timing graph


class Timer:
    def __init__(self, graph, tiles_by_loc, hard, db):
        self.g, self.db, self.hard = graph, db, hard
        self.enums = tile_enums(tiles_by_loc)
        self.nodes = list(set(graph.edges_fwd) | set(graph.edges_rev))
        self.bels = defaultdict(dict)	# (x, y, bel) -> pin -> node
        for n in self.nodes:
            if n.pin is not None:
                self.bels[n.x, n.y, n.name][n.pin_name] = n
        self.cell = defaultdict(list)	# node -> [(node, ps, kind)]: bel arcs, kind logic / carry
        self.starts = []	# (node, launch domain, clk-to-q ps)
        self.ends = {}	# node -> (capture domain, setup ps)
        self.clock_names = {}
        self.ideal = set()
        self.ffs = 0
        self.fan = {}

    def fwd(self, n):
        return self.g.edges_fwd.get(n, ())

    # -- which wires carry a net: fanout counts only the pips nextpnr would have bound

    def compute_live(self):
        """nodes from which a used bel input can be reached; a fixed arc into an unused input is no fanout"""
        sinks = []
        for (x, y, bel), pins in self.bels.items():
            if re.fullmatch(r"SLICE[A-D]", bel):
                z = ABCD.index(bel[5])
                en = self.enums.get((x, y), {})
                mode = en.get(f"{bel}.MODE", "LOGIC")
                for pin, n in pins.items():
                    if pin[0] in "ABCDM" and pin[-1] in "01" and len(pin) == 2 or pin in ("CE", "LSR", "CLK"):
                        sinks.append(n)
                    elif pin == "FCI" and mode == "CCU2":
                        sinks.append(n)
                    elif pin[:2] in ("WD", "WA", "WR", "WC") and mode == "DPRAM":
                        sinks.append(n)
            elif bel.startswith(("EBR", "MULT18")):
                sinks += [n for pin, n in pins.items() if n in self.g.edges_rev and not self.g.edges_fwd.get(n)]
            elif not bel.startswith(("ALU54",)):
                sinks += [n for pin, n in pins.items() if n in self.g.edges_rev and not self.g.edges_fwd.get(n) and pin not in ("IOLDO", "IOLTO")]
        live = set()
        def spread(todo):
            while todo:
                n = todo.pop()
                if n in live:
                    continue
                live.add(n)
                todo.extend(self.g.edges_rev.get(n, ()))
        spread(sinks)
        # a flip-flop is in use when its Q drives something; its data input (DI, or M with REGn.SD = 0) then counts as a sink, and so
        # does whatever drives that; likewise FXA / FXB when the slice's wide mux output is in use: repeat until nothing is added
        while True:
            more = []
            for (x, y, bel), pins in self.bels.items():
                if not re.fullmatch(r"SLICE[A-D]", bel):
                    continue
                en = self.enums.get((x, y), {})
                for i in "01":
                    q = pins.get("Q" + i)
                    if q is not None and self.loaded(q, live) and en.get(f"{bel}.REG{i}.SD", "1") != "0" and pins.get("DI" + i) not in live:
                        if "DI" + i in pins:
                            more.append(pins["DI" + i])
                o = pins.get("OFX1")
                if o is not None and self.loaded(o, live):
                    more += [pins[p] for p in ("FXA", "FXB") if p in pins and pins[p] not in live]
            if not more:
                break
            spread(more)
        self.live = live

    def loaded(self, pin, live):
        """does this bel output drive a used input? (through its _SLICE wire, which always exists)"""
        for w in self.fwd(pin):
            for x in self.fwd(w):
                if x in live:
                    return True
        return False

    def fanout(self, n):
        f = self.fan.get(n)
        if f is None:
            f = self.fan[n] = sum(1 for d in self.fwd(n) if d in self.live and d.pin is None)
        return f

    # -- clocks

    def mark_ideal(self):
        """every wire behind a global buffer output: no delay (nextpnr: is_global nets; here: the clock network is ideal)"""
        todo = [n for (x, y, bel), pins in self.bels.items() if re.search(r"DCC|DCS", bel) for pin, n in pins.items()
                if pin in ("CLKO", "DCSOUT")]
        while todo:
            n = todo.pop()
            if n in self.ideal:
                continue
            self.ideal.add(n)
            todo.extend(d for d in self.fwd(n) if d.pin is None or d.pin_name not in ("CLKO", "DCSOUT"))

    def clock_root(self, pin):
        """the bel output driving a clock pin (or None), first found walking uphill"""
        seen, todo = set(), list(self.g.edges_rev.get(pin, ()))
        while todo:
            n = todo.pop(0)
            if n in seen:
                continue
            seen.add(n)
            if n.pin is not None:
                return n
            todo.extend(self.g.edges_rev.get(n, ()))
        return None

    def domain(self, x, y, bel, clk_pin, inverted):
        """launch / capture domain of clock pin <clk_pin> of a bel: (clock name, edge); None if no clock is connected"""
        pin = self.bels[x, y, bel].get(clk_pin)
        root = self.clock_root(pin) if pin is not None else None
        if root is None:
            return None
        name = str(root)
        if name not in self.clock_names:
            self.clock_names[name] = self.describe_clock(root)
        return (name, "negedge" if inverted else "posedge")

    def describe_clock(self, root):
        """for the report: what drives the global buffer"""
        if root.pin_name in ("CLKO", "DCSOUT"):
            src = self.bels[root.x, root.y, root.name].get("CLKI")
            up = self.clock_root(src) if src is not None else None
            return f"{root} <- {up}" if up else str(root)
        warn(f"clock {root} is not driven by a global buffer: its routing is not counted (ideal clock); nextpnr counts it as skew")
        return str(root)

    # -- bel timing arcs

    def add_slice(self, x, y, bel, pins):
        en = self.enums.get((x, y), {})
        mode = en.get(f"{bel}.MODE", "LOGIC")
        exact = self.db.exact
        add = lambda a, b, ps, kind="logic": a in pins and b in pins and self.cell[pins[a]].append((pins[b], ps, kind))
        lo, cc = self.db.paths["SLOGICB"], self.db.paths["SCCU2C"]
        if mode == "CCU2":
            f1, fco = cc["FCI", "F1"], cc["FCI", "FCO"]
            add("FCI", "F0", cc["FCI", "F0"], "carry")
            add("FCI", "F1", f1, "carry")
            add("FCI", "FCO", fco, "carry")
            for p in ABCD:
                add(p + "0", "F0", cc[p + "0", "F0"])
                add(p + "1", "F1", cc[p + "1", "F1"])
                add(p + "0", "FCO", cc[p + "0", "FCO"], "carry")
                add(p + "1", "FCO", cc[p + "1", "FCO"], "carry")
                # through the carry into the upper half: nextpnr splits a slice in two and adds A0 -> FCO + (FCI -> F1 - FCI -> FCO)
                add(p + "0", "F1", cc[p + "0", "F1"] if exact else cc[p + "0", "FCO"] + f1 - fco, "carry")
        elif mode == "RAMW":
            for a, b in (("A0", "WADO3"), ("A1", "WDO1"), ("B0", "WADO1"), ("B1", "WDO3"), ("C0", "WADO2"), ("C1", "WDO0"),
                         ("D0", "WADO0"), ("D1", "WDO2")):
                add(a, b, self.db.paths["SRAMWB"][a, b])
        else:	# LOGIC or DPRAM: LUTs, wide muxes (the read side of distributed RAM is a LUT)
            for p in ABCD:
                add(p + "0", "F0", lo[p + "0", "F0"])
                add(p + "1", "F1", lo[p + "1", "F1"])
                add(p + "0", "OFX0", lo[p + "0", "OFX0"])
                add(p + "1", "OFX0", lo[p + "1", "OFX0"])
            add("M0", "OFX0", lo["M0", "OFX0"])
            add("M1", "OFX1", lo["M1", "OFX1"] if exact else lo["M0", "OFX0"])
            add("FXA", "OFX1", lo["FXA", "OFX1"])
            add("FXB", "OFX1", lo["FXB", "OFX1"])
        clkinv = self.ff_clock_inverted(en, pins)
        used = False
        su = self.db.setups["SLOGICB"]
        for i in "01":
            q = pins.get("Q" + i)
            if q is None or not self.loaded(q, self.live):
                continue
            self.ffs += 1
            used = True
            dom = self.domain(x, y, bel, "CLK", clkinv)
            if dom is None:
                warn(f"flip-flop R{y}C{x}_{bel}.Q{i} has no clock: not timed")
                continue
            self.starts.append((q, dom, lo["CLK", "Q" + i] if exact else lo["CLK", "Q0"]))
            d = "DI" + i if en.get(f"{bel}.REG{i}.SD", "1") != "0" else "M" + i
            if d in pins:
                self.ends[pins[d]] = (dom, su[d] if exact else su[d[:-1] + "0"])
        if used:
            dom = self.domain(x, y, bel, "CLK", clkinv)
            if dom:
                for p in ("CE", "LSR"):
                    if p in pins:
                        self.ends[pins[p]] = (dom, su[p])
        if mode == "DPRAM":
            ram = self.db.setups["SDPRAME"]
            dom = self.domain(x, y, bel, "WCK", en.get("CLK1.CLKMUX", "CLK") == "INV")	# the write clock is the tile's CLK1
            if dom is None:
                warn(f"distributed RAM R{y}C{x}_{bel} has no write clock: not timed")
                return
            for p in ("WD0", "WD1", "WAD0", "WAD1", "WAD2", "WAD3", "WRE"):
                if p in pins:
                    self.ends[pins[p]] = (dom, ram[p] if exact or p != "WD1" else ram["WD0"])
            if exact:	# write clock -> read data, in the database, not in nextpnr
                for i in "01":
                    if "F" + i in pins:
                        self.starts.append((pins["F" + i], dom, self.db.paths["SDPRAME"]["WCK", "F" + i]))

    def ff_clock_inverted(self, en, pins):
        """the inversion is set per CLK0 / CLK1 of the tile; which of the two this slice takes is the arc into its MUXCLK wire"""
        for w in self.g.edges_rev.get(pins.get("CLK"), ()):	# CLK<z>_SLICE
            for mux in self.g.edges_rev.get(w, ()):	# MUXCLK<z>
                for c in self.g.edges_rev.get(mux, ()):	# CLK0 or CLK1
                    if c.name in ("CLK0", "CLK1"):
                        return en.get(c.name + ".CLKMUX", "CLK") == "INV"
        return False

    def add_ebr(self, x, y, bel, pins):
        c = self.hard.ebr(x, y, bel[-1])
        table = f"DP16KD:REGMODE_A={c.get('REGMODE_A', 'NOREG')},REGMODE_B={c.get('REGMODE_B', 'NOREG')}"
        pdp = c.get("MODE") == "PDPW16KD"
        doms = {s: self.domain(x, y, bel, "CLK" + s, c.get(f"CLK{s}MUX", "CLK" + s) == "INV") for s in "AB"}
        for pin, n in pins.items():
            if pin in ("CLKA", "CLKB"):
                continue
            half = pin.rstrip("0123456789")[-1]	# the port the database files the pin under
            output = pin.startswith("DO")
            s = half
            if pdp:	# one 36-bit port: read side on CLKB, write side on CLKA, whatever the pin's letter
                s = "B" if output or pin in ("OCEB", "CEB") or re.fullmatch(r"ADB([5-9]|1[0-3])", pin) else "A"
            dom = doms[s]
            if dom is None:
                continue
            if output:
                self.starts.append((n, dom, self.db.paths[table]["CLK" + half, pin]))
            elif pin in self.db.setups[table]:
                self.ends[n] = (dom, self.db.setups[table][pin])
            else:
                warn(f"no setup time for {pin} of {table}: not timed")

    def add_mult(self, x, y, bel, pins):
        c = self.hard.dsp(x, y, bel)
        ra, rb, ro = (c.get(n, "NONE") != "NONE" for n in ("REG_INPUTA_CLK", "REG_INPUTB_CLK", "REG_OUTPUT_CLK"))
        both = ra and rb
		# one registered input alone is treated as no input register, by nextpnr too: the database has no such mode
        if ra != rb:
            warn(f"{bel} at R{y}C{x} has one input register only: timed as if it had none")
        regs = {(0, 0): "NONE", (1, 0): "INPUT", (0, 1): "OUTPUT", (1, 1): "ALL"}[both, ro]
        table = "MULT18X18D:REGS=" + regs
        comb = regs == "NONE"
        out = [n for pin, n in pins.items() if re.fullmatch(r"P\d+", pin) and self.loaded_any(n)]
        in_ab = {pin: n for pin, n in pins.items() if re.fullmatch(r"[AB]\d+", pin)}
        if comb:
            for pin, n in in_ab.items():
                d = self.db.paths[table][pin[0], "P"]
                for o in out:
                    self.cell[n].append((o, d, "logic"))
            if self.db.exact:
                for pin in ("SIGNEDA", "SIGNEDB"):
                    if pin in pins:
                        for o in out:
                            self.cell[pins[pin]].append((o, self.db.paths[table][pin, "P"], "logic"))
            return
        clk = "CLK0"	# the clock the registers name: nextpnr renames it when two clocks share a DSP block, yet times every multiplier from CLK0
        for n in ("REG_OUTPUT_CLK", "REG_INPUTA_CLK", "REG_INPUTB_CLK"):
            if c.get(n, "NONE") != "NONE":
                clk = c[n]
                break
        dom = self.domain(x, y, bel, clk, False)
        if dom is None:
            warn(f"{bel} at R{y}C{x} has registers but no clock: not timed")
            return
        for o in out:
            self.starts.append((o, dom, self.db.paths[table]["CLK0", "P"]))
        su = self.db.setups[table]
        for pin, n in pins.items():
            if re.fullmatch(r"[AB]\d+", pin):
                self.ends[n] = (dom, su[pin[0]])
            elif re.fullmatch(r"CE\d", pin):
                self.ends[n] = (dom, su["CE0"])
            elif re.fullmatch(r"RST\d", pin):
                self.ends[n] = (dom, su["RST0"])
            elif pin in ("SIGNEDA", "SIGNEDB"):
                self.ends[n] = (dom, su[pin])

    def loaded_any(self, pin):
        return any(d in self.live for d in self.fwd(pin))

    def build(self):
        self.compute_live()
        self.mark_ideal()
        for (x, y, bel), pins in sorted(self.bels.items(), key=lambda kv: kv[0]):
            if re.fullmatch(r"SLICE[A-D]", bel):
                if any(n in self.live for n in pins.values()):
                    self.add_slice(x, y, bel, pins)
            elif re.fullmatch(r"EBR\d", bel):
                if any(self.in_use(n) for n in pins.values()):
                    self.add_ebr(x, y, bel, pins)
            elif re.fullmatch(r"MULT18_\d", bel):
                if any(self.in_use(n) for n in pins.values()):
                    self.add_mult(x, y, bel, pins)
            elif re.fullmatch(r"PIO[A-D]", bel):
                if "O" in pins and self.loaded_any(pins["O"]):
                    self.starts.append((pins["O"], (ASYNC, ""), 0))
                for p in ("I", "T"):
                    if p in pins and pins[p] in self.g.edges_rev:
                        self.ends[pins[p]] = ((ASYNC, ""), 0)
            elif re.search(r"DCC", bel):
                if "CLKI" in pins and "CLKO" in pins:
                    self.cell[pins["CLKI"]].append((pins["CLKO"], 0, "logic"))
            elif re.search(r"DCS", bel):
                for p in ("CLK0", "CLK1"):
                    if p in pins and "DCSOUT" in pins:
                        self.cell[pins[p]].append((pins["DCSOUT"], 0, "logic"))
            elif re.fullmatch(r"(DTR|USRMCLK|SEDGA|GSR|JTAGG)\d*", bel):	# nextpnr: start points and endpoints of the async domain
                for pin, n in pins.items():
                    if n in self.g.edges_rev and not self.g.edges_fwd.get(n):
                        self.ends[n] = ((ASYNC, ""), 0)
                    elif self.loaded_any(n):
                        self.starts.append((n, (ASYNC, ""), 0))

    def in_use(self, pin):
        """a bel pin connected to anything that has a driver or a load through configured routing"""
        if pin in self.live and pin in self.g.edges_rev:
            return self.has_driver(pin)
        return self.loaded_any(pin)

    def has_driver(self, pin):
        seen, todo = set(), list(self.g.edges_rev.get(pin, ()))
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            if n.pin is not None:
                return True
            todo.extend(self.g.edges_rev.get(n, ()))
        return False

    # -- the walk

    def walk(self):
        """longest path by launch domain, in topological order over everything a start point reaches"""
        adj = {}
        def succ(n):
            s = adj.get(n)
            if s is None:
                s = []
                for d in self.fwd(n):
                    if d.pin is None and n.pin is None and d not in self.live:
                        continue
                    if n.pin is None and d.pin is None:
                        cls = self.db.pip_class(n, d)
                        ps = 0 if n in self.ideal else self.db.pip(cls, self.fanout(n))
                        s.append((d, ps, "routing"))
                    else:
                        s.append((d, 0, "routing"))
                s.extend(self.cell.get(n, ()))
                adj[n] = s
            return s
        order, state, back = [], {}, 0
        for root, _, _ in self.starts:
            if root in state:
                continue
            state[root] = 1
            stack = [(root, iter(succ(root)))]
            while stack:
                n, it = stack[-1]
                for d, _, _ in it:
                    st = state.get(d)
                    if st is None:
                        state[d] = 1
                        stack.append((d, iter(succ(d))))
                        break
                    if st == 1:
                        back += 1
                else:
                    state[n] = 2
                    order.append(n)
                    stack.pop()
        if back:
            warn(f"{back} arcs close a combinational loop: ignored")
        pos = {n: i for i, n in enumerate(reversed(order))}
        arr = defaultdict(dict)	# node -> launch domain -> (arrival, previous node, ps of the arc, kind)
        for n, dom, ps in self.starts:
            cur = arr[n].get(dom)
            if cur is None or ps > cur[0]:
                arr[n][dom] = (ps, None, ps, "clk-to-q" if dom[0] != ASYNC else "source")
        for n in reversed(order):
            a = arr.get(n)
            if not a:
                continue
            for d, ps, kind in adj[n]:
                if pos[d] <= pos[n]:
                    continue
                ad = arr[d]
                for dom, (t, _, _, _) in a.items():
                    cur = ad.get(dom)
                    if cur is None or t + ps > cur[0]:
                        ad[dom] = (t + ps, n, ps, kind)
        self.arr = arr
        res = []	# (launch, capture, delay, endpoint)
        for n, (cap, su) in self.ends.items():
            for lau, (t, _, _, _) in arr.get(n, {}).items():
                res.append((lau, cap, t + su, n, su))
        self.results = res
        # what the routing delays rest on, and wires with more than one driver (the decoded graph should have none)
        drivers = defaultdict(int)
        self.pip_stats = defaultdict(int)
        for n in order:
            for d, _, _ in adj[n]:
                if n.pin is None and d.pin is None:
                    drivers[d] += 1
                    cls = self.db.pip_class(n, d)
                    self.pip_stats["ideal" if n in self.ideal else cls if cls in ("zero", "default") else
                                   "class, with fanout adder" if self.db.pips[cls][1] else "class, no adder"] += 1
        multi = [d for d, c in drivers.items() if c > 1]
        if multi:
            warn(f"{len(multi)} wires with more than one driver, the slowest counts (e.g. {multi[0]})")

    def path(self, n, launch):
        """the path to node n as a list of (from node, to node, ps, kind), start first"""
        p = []
        cur = n
        while True:
            t, prev, ps, kind = self.arr[cur][launch]
            if prev is None:
                p.append((None, cur, ps, kind))
                break
            p.append((prev, cur, ps, kind))
            cur = prev
        p.reverse()
        return p

    def pip_detail(self, a, b):
        cls = self.db.pip_class(a, b)
        return cls, self.fanout(a), a in self.ideal


# ---- report


def edge_name(dom):
    return ASYNC if dom[0] == ASYNC else f"{dom[1]} {dom[0]}"


def summarise(path, setup):
    s = {"clk-to-q": 0, "logic": 0, "carry": 0, "routing": 0, "setup": setup, "source": 0}
    for _, _, ps, kind in path:
        s[kind] += ps
    return s


def print_path(tm, path, setup, verbose, out=sys.stdout):
    """segments: bel arc, then the routing to the next bel pin"""
    w = lambda x: print(x, file=out)
    w(f"      kind      ps    total")
    t = 0
    i = 0
    while i < len(path):
        a, b, ps, kind = path[i]
        if kind != "routing":
            t += ps
            name = str(b) if a is None else f"{a} -> {b.pin_name}"
            w(f"  {kind:>8} {ps:7.0f} {t:8.0f}  {name}")
            i += 1
            continue
        j = i
        total, pips = 0, []
        while j < len(path) and path[j][3] == "routing":
            x, y, p, _ = path[j]
            total += p
            if x.pin is None and y.pin is None:
                pips.append((x, y, p))
            j += 1
        t += total
        w(f"  {'routing':>8} {total:7.0f} {t:8.0f}  {path[i][0]} -> {path[j - 1][1]} ({len(pips)} pips)")
        if verbose:
            for x, y, p in pips:
                cls, fo, ideal = tm.pip_detail(x, y)
                note = "ideal clock net" if ideal else f"fanout {fo}"
                w(f"           {p:7.1f}           {x} -> {y}  [{cls}, {note}]")
        i = j
    if setup or path:
        t += setup
        w(f"  {'setup':>8} {setup:7.0f} {t:8.0f}")


def report(tm, args, out=sys.stdout):
    pairs = {}
    for lau, cap, d, n, su in tm.results:
        cur = pairs.get((lau, cap))
        if cur is None or d > cur[0]:
            pairs[lau, cap] = (d, n, su)
    fmax = {}
    for (lau, cap), (d, n, su) in pairs.items():
        if lau[0] != ASYNC and lau[0] == cap[0] and d > 0:
            f = (1e6 if lau[1] == cap[1] else 5e5) / d
            if lau[0] not in fmax or f < fmax[lau[0]][0]:
                fmax[lau[0]] = (f, lau, cap, d, n, su)
    res = {"fmax": {}, "pairs": []}
    w = lambda x="": print(x, file=out)
    for clk, (f, lau, cap, d, n, su) in sorted(fmax.items()):
        w(f"Clock {tm.clock_names.get(clk, clk)}")
        w(f"  fmax {f:.2f} MHz: critical path {d / 1000:.3f} ns ({lau[1]} -> {cap[1]}), to {n}")
        p = tm.path(n, lau)
        print_path(tm, p, su, args.v, out)
        s = summarise(p, su)
        w(f"  {(s['clk-to-q'] + s['logic'] + s['carry'] + s['setup']) / 1000:.3f} ns logic (clk-to-q {s['clk-to-q'] / 1000:.3f}, "
          f"LUT and mux {s['logic'] / 1000:.3f}, carry {s['carry'] / 1000:.3f}, setup {s['setup'] / 1000:.3f}), "
          f"{s['routing'] / 1000:.3f} ns routing")
        w()
        res["fmax"][clk] = {"name": tm.clock_names.get(clk, clk), "mhz": round(f, 2), "ps": d, "launch": lau[1], "capture": cap[1],
                            "end": str(n), "split": s, "path": path_json(p)}
    for (lau, cap), (d, n, su) in sorted(pairs.items(), key=lambda kv: -kv[1][0]):
        if lau[0] != ASYNC and lau[0] == cap[0]:
            continue
        p = tm.path(n, lau)
        s = summarise(p, su)
        w(f"Max delay {edge_name(lau)} -> {edge_name(cap)}: {d / 1000:.3f} ns, to {n}")
        print_path(tm, p, su, args.v, out)
        w(f"  {(s['clk-to-q'] + s['logic'] + s['carry'] + s['setup']) / 1000:.3f} ns logic, {s['routing'] / 1000:.3f} ns routing")
        w()
        res["pairs"].append({"launch": edge_name(lau), "capture": edge_name(cap), "ps": d, "end": str(n), "split": s, "path": path_json(p)})
    if fmax:
        worst = min(fmax.values(), key=lambda x: x[0])[0]
        res["worst_mhz"] = round(worst, 2)
        w(f"Max frequency: {worst:.2f} MHz, model {args.model}, speed {args.speed}, ideal clock network")
    else:
        res["worst_mhz"] = None
        w("No register to register path in any clock domain")
    return res


def path_json(p):
    return [{"from": str(a) if a is not None else None, "to": str(b), "ps": ps, "kind": k} for a, b, ps, k in p]


def dump(tm, args):
    rows = sorted(tm.results, key=lambda r: -r[2])
    with open(args.dump, "w") as f:
        for lau, cap, d, n, su in rows:
            print(f"{d / 1000:.3f} ns  {edge_name(lau)} -> {edge_name(cap)}  to {n}", file=f)
            print_path(tm, tm.path(n, lau), su, args.v, f)
            print(file=f)


def main(argv):
    ap = argparse.ArgumentParser(description="static timer for a routed ECP5 bitstream")
    ap.add_argument("bit")
    ap.add_argument("--config", help="text configuration of the bitstream, for EBR and MULT18 settings")
    ap.add_argument("--speed", help="6, 7, 8 or 8_5G; default 6, on LFE5UM5G parts 8_5G (nextpnr's --speed 8 there)")
    ap.add_argument("--model", choices=("nextpnr", "db"), default="nextpnr")
    ap.add_argument("-v", action="store_true", help="every pip of each path")
    ap.add_argument("--dump", help="write the worst path to every endpoint to this file")
    ap.add_argument("--json", help="write the results to this file")
    ap.add_argument("--mhz", action="store_true", help="print only the lowest fmax")
    ap.add_argument("--package", help="for pin names")
    ap.add_argument("--lpf", help="for pin names, with --package")
    ap.add_argument("--f5-fix", action="store_true", help="nextpnr model, but the LUT output wire F5 keeps its real delay")
    ap.add_argument("--stats", action="store_true", help="time, memory and graph sizes on stderr")
    args = ap.parse_args(argv)
    t0 = time.time()
    pytrellis.load_database(database.get_db_root())
    so = os.dup(1)	# Trellis reports the bitstream's commands on stdout, and they are not results
    os.dup2(2, 1)
    chip = pytrellis.Bitstream.read_bit(args.bit).deserialise_chip()
    os.dup2(so, 1)
    os.close(so)
    is5g = chip.info.name.startswith("LFE5UM5G")
    args.speed = {"8": "8_5G"}.get(args.speed, args.speed) if is5g else args.speed
    args.speed = args.speed or ("8_5G" if is5g else "6")
    if args.speed not in ("6", "7", "8", "8_5G") or is5g != (args.speed == "8_5G"):
        sys.exit(f"ecp5_time.py: speed grade {args.speed} does not exist on {chip.info.name}")
    if args.package:
        iodb = json.load(open(os.path.join(database.get_db_subdir(chip.info.family, chip.info.name), "iodb.json")))
        lpf = ecp_vlog.parse_lpf(args.lpf) if args.lpf else {}
        for pin, d in iodb["packages"][args.package].items():
            ecp_vlog.Node.mod_name_map["R{row}C{col}_PIO{pio}".format(**d)] = lpf.get(pin, pin)
    rgraph = chip.get_routing_graph()
    t1 = time.time()
    tiles_by_loc = ecp_vlog.make_tiles_by_loc(chip)
    graph = ecp_vlog.gen_config_graph(chip, rgraph, tiles_by_loc)
    t2 = time.time()
    hard = HardConfig(args.config)
    alu = hard.alu_in_use()
    if alu:
        sys.exit(f"ecp5_time.py: ALU54 in use ({alu}), not modelled")
    db = Db(args.speed, args.model, args.f5_fix)
    for tl in tiles_by_loc.values():
        for td in tl:
            for e in td.cfg.cenums:
                if re.fullmatch(r"S?IOLOGIC[A-D]\.MODE|DCU\.\w*MODE|DQSBUF\w*\.MODE|DDRDLL\w*\.MODE", e.name):
                    warn(f"{e.name} = {e.value} in {td.tile.info.name}: not timed")
    tm = Timer(graph, tiles_by_loc, hard, db)
    tm.build()
    tm.walk()
    t3 = time.time()
    if args.mhz:
        with open(os.devnull, "w") as null:
            res = report(tm, args, null)
        print(res["worst_mhz"] if res["worst_mhz"] else "NA")
    else:
        res = report(tm, args)
    if args.dump:
        dump(tm, args)
    res.update(model=args.model, speed=args.speed, flip_flops=tm.ffs, nodes=len(tm.nodes), warnings=warnings, pips=dict(tm.pip_stats),
               endpoints={str(n): {"capture": edge_name(c), "setup": su, "arrival": {edge_name(l): a[0] for l, a in tm.arr.get(n, {}).items()}}
                          for n, (c, su) in tm.ends.items()})
    if args.json:
        with open(args.json, "w") as f:
            json.dump(res, f, indent=1)
    if args.stats:
        print(f"decode + routing graph {t1 - t0:.1f} s, connection graph {t2 - t1:.1f} s, timing {t3 - t2:.1f} s, peak "
              f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB; {len(tm.nodes)} nodes, {tm.ffs} flip-flops, "
              f"{len(tm.ends)} endpoints; pips on timed nets: {dict(tm.pip_stats)}", file=sys.stderr)


main(sys.argv[1:])
