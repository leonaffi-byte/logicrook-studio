# SPDX-License-Identifier: MPL-2.0
"""Static timing for the CPLD routes, from the delays the data sheets publish.

A CPLD path is a sum of a few fixed delays, so the worst case follows from the decoded image alone. The
drivers describe a fitted design as Cell records; analyse() reports the critical paths. All times are in ps.
"""
import csv
from functools import lru_cache
from pathlib import Path as File
import re
import sys

TABLE = File(__file__).resolve().parents[1] / "lib/open_cpld_timing.tsv"


def mhz(period):
    return 1e6 / period


def derive(family, t):
    """The external parameters a sheet's internal ones imply, by the family's published timing model."""
    if family.startswith("XC9500"):
        out = dict(PD=t["IN"] + t["LOGI"] + t["PDI"] + t["OUT"], SU=t["IN"] + t["LOGI"] + t["SUI"] - t["GCK"],
                   CO=t["GCK"] + t["COI"] + t["OUT"], SYSTEM=mhz(t["COI"] + t["F"] + t["LOGI"] + t["SUI"]),
                   PSU=t["LOGI"] + t["SUI"] - t["PTCK"], PCO=t["IN"] + t["PTCK"] + t["COI"] + t["OUT"],
                   OE=t["GTS"] + t["EN"], POE=t["IN"] + t["PTTS"] + t["EN"], AO=t["GSR"] + t["AOI"] + t["OUT"])
        if "PTSR" in t:
            out["PAO"] = t["IN"] + t["PTSR"] + t["AOI"] + t["OUT"]
        if "LF" in t:
            out["CNT"] = mhz(t["COI"] + t["LF"] + t["LOGI"] + t["SUI"])
        return out
    if family == "XPLA3":
        return dict(PD1=t["IN"] + t["LOGI1"] + t["OUT"], PD2=t["IN"] + t["LOGI2"] + t["OUT"],
                    CO=t["GCK"] + t["COI"] + t["OUT"], SUF=t["FIN"] + t["SUI"] - t["GCK"],
                    SU1=t["IN"] + t["LOGI1"] + t["SUI"] - t["GCK"], SU2=t["IN"] + t["LOGI2"] + t["SUI"] - t["GCK"],
                    SYSTEM=mhz(t["COI"] + t["F"] + t["LOGI2"] + t["SUI"]), POE=t["IN"] + t["LOGI1"] + t["EN"],
                    PCO=t["IN"] + t["PTCK"] + t["COI"] + t["OUT"], PAO=t["IN"] + t["LOGI1"] + t["AOI"] + t["OUT"])
    if family == "CoolRunner-II":
        both = t["LOGI1"] + t["LOGI2"]
        return dict(PD1=t["IN"] + t["LOGI1"] + t["PDI"] + t["OUT"], PD2=t["IN"] + both + t["PDI"] + t["OUT"],
                    SUD=t["DIN"] + t["SUI"] - t["GCK"], SU1=t["IN"] + t["LOGI1"] + t["SUI"] - t["GCK"],
                    SU2=t["IN"] + both + t["SUI"] - t["GCK"], CO=t["GCK"] + t["COI"] + t["OUT"],
                    SYSTEM1=mhz(t["COI"] + t["F"] + t["LOGI1"] + t["SUI"]),
                    SYSTEM2=mhz(t["COI"] + t["F"] + both + t["SUI"]), PSUD=t["DIN"] + t["SUI_DPT"] - t["IN"] - t["CT"],
                    PSU1=t["LOGI1"] + t["SUI_PT"] - t["CT"], PSU2=both + t["SUI_PT"] - t["CT"],
                    PCO=t["IN"] + t["CT"] + t["COI"] + t["OUT"], OE=t["GTS"] + t["EN"],
                    POE=t["IN"] + t["CT"] + t["EN"], PAO=t["IN"] + t["CT"] + t["AOI"] + t["OUT"],
                    AO=t["GSR"] + t["AOI"] + t["OUT"], SUEC=t["IN"] + t["CT"] + t["ECSU"] - t["GCK"])
    logic = t["IN"] + t["ROUTE"] + t["MCELL"]
    out = dict(PD_MC=logic + t["PDi"] + t["ORP"] + t["BUF"], S=logic + t["S"] - t["GCLK_IN"],
               CO=t["GCLK_IN"] + t["COi"] + t["ORP"] + t["BUF"], GOE=t["GOE"] + t["EN"],
               PTOE=t["IN"] + t["ROUTE"] + t["PTOE"] + t["EN"],
               MAX=mhz(t["COi"] + t["FBK"] + t["ROUTE"] + t["MCELL"] + t["S"]))
    if "PDb" in t:
        out["PD"] = t["IN"] + t["ROUTE"] + t["PDb"] + t["BUF"]
    return out


@lru_cache(maxsize=None)
def table():
    with TABLE.open(encoding="ascii") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    for row in rows:
        for key in ("internal", "external"):
            row[key] = {k: int(v) for k, v in (x.split("=") for x in row[key].split())}
    return rows


def grade(device, speed=None):
    """(delays, source record, note) of a device. Without a speed grade the slowest listed one is used."""
    names = [device]
    if device.startswith("LC4"):
        names.append("LC4000" + ("VBC" if device[6:] in ("V", "B", "C") else device[6:]))
    rows = {}
    for name in reversed(names):
        rows.update({r["speed"]: r for r in table() if r["device"] == name})
    if not rows or speed is not None and speed not in rows:
        raise ValueError(f"no sourced timing data for {device}{'-' + speed if speed else ''}")
    # Larger numbers are slower. Lattice writes 7.5 ns as 75, but always gives a grade.
    chosen = speed or max(rows, key=int)
    row = rows[chosen]
    source = {k: row[k] for k in ("document", "revision", "pages", "sha256", "url")}
    if row["notes"]:
        source["notes"] = row["notes"]
    note = "" if speed else f"no speed grade in the part code: the slowest listed grade, -{chosen}, is assumed"
    return row["internal"], dict(speed_grade="-" + chosen, assumed=not speed, source=source,
                                 widths={k: row["external"][k] for k in ("WLH", "PLH", "CW", "PCW") if k in row["external"]}), note


class Cell:
    """One macrocell. Every arc is {source: ((parameter, ps), ...)}, from a pad or from another cell's output."""
    def __init__(self, name, kind="comb"):
        self.name, self.kind = name, kind  # comb, ff or latch
        self.data = {}            # to the register input, or to the combinational output gate
        self.through = ()         # register input to output: combinational or transparent latch
        self.clock = {}           # to the clock pin
        self.function = None      # identifies the clock when several macrocells share one
        self.falling = False      # None for a register that loads on both edges
        self.launch = ()          # clock pin to output
        self.setup = 0
        self.enable, self.enable_setup = {}, 0
        self.direct, self.direct_out, self.recovery = {}, (), None  # asynchronous set and reset
        self.missing = None       # a control the source gives no delay for
        self.pad, self.out = None, ()
        self.oe, self.oe_out = {}, ()


def add(arcs, source, parts):
    """Keep the slowest way from a source."""
    if source not in arcs or total(arcs[source]) < total(parts):
        arcs[source] = tuple(parts)


def total(parts):
    return sum(v for _, v in parts)


class Path:
    __slots__ = ("ps", "before", "at", "parts")

    def __init__(self, before, at, parts):
        self.ps = (before.ps if before else 0) + total(parts)
        self.before, self.at, self.parts = before, at, parts

    def steps(self):
        out, here = [], self
        while here:
            out.append(dict(at=here.at, ns=round(here.ps / 1000, 3),
                            delays=" + ".join(f"{k} {v / 1000:g}" for k, v in here.parts)))
            here = here.before
        return out[::-1]


def names(path):
    out = []
    for step in path.steps():
        if not out or out[-1] != step["at"]:
            out.append(step["at"])
    return " -> ".join(out)


def passes(path):
    """How often a path goes through the AND array."""
    count = 0
    while path:
        count += any(k in ("IN", "F", "LF", "FBK") for k, _ in path.parts)
        path = path.before
    return count


def ns(ps):
    return round(ps / 1000, 3)


class Analysis:
    """Longest paths of a fitted design. A source is ("pad", port) or ("mc", key of `cells`)."""
    def __init__(self, cells, widths):
        self.cells, self.widths = cells, widths
        self.memo, self.active = {}, set()
        sys.setrecursionlimit(max(sys.getrecursionlimit(), 4000))  # a chain may use every macrocell
        self.loops, self.crossings, self.skipped = set(), set(), set()

    def domain(self, cell):
        """The clock of a register: its pad if it has only one source, else the function that makes it."""
        if len(cell.clock) == 1 and next(iter(cell.clock))[0] == "pad":
            return next(iter(cell.clock))
        return "function", cell.function

    def clock_name(self, domain):
        if domain[0] == "pad":
            return domain[1]
        cell = next(c for c in self.cells.values() if c.kind != "comb" and self.domain(c) == domain)
        return "clock of " + cell.name + " from " + ", ".join(sorted(self.label(s) for s in cell.clock))

    def label(self, source):
        return source[1] if source[0] == "pad" else self.cells[source[1]].name

    def arrivals(self, key, level):
        """Slowest path from each kind of start to a cell's output: {start: Path}.

        Level 0 stops at every register, level 1 also passes one open latch, and level 2 also follows an
        asynchronous set or reset. So a path never runs round a loop of registers.
        """
        if (key, level) in self.memo:
            return self.memo[key, level]
        cell, out = self.cells[key], {}
        if key in self.active:
            self.loops.add(cell.name)
            return {}
        if cell.kind != "comb":
            domain = self.domain(cell)
            start = Path(None, self.clock_name(domain), ())
            out["clock", domain, cell.falling] = Path(start, cell.name, max(cell.clock.values(), key=total, default=()) + cell.launch)
        if cell.kind == "comb":
            self.active.add(key)
            for start, path in self.reach(cell.data, level).items():
                self.keep(out, start, Path(path, cell.name, cell.through))
            self.active.discard(key)
        elif cell.kind == "latch" and level:
            for start, path in self.reach(cell.data, 0).items():
                self.keep(out, start, Path(path, cell.name, cell.through))
            if any(s[0] == "mc" and s[1] != key and self.cells[s[1]].kind == "latch" for s in cell.data):
                self.skipped.add("paths through two open latches")
        if level == 2:
            for start, path in self.reach(cell.direct, 1).items():
                # Set and reset are followed to pins only, from the pin or register that drives them.
                self.keep(out, ("direct",) + start, Path(path, cell.name, cell.direct_out))
        self.memo[key, level] = out
        return out

    @staticmethod
    def keep(out, start, path):
        if start not in out or out[start].ps < path.ps:
            out[start] = path

    def reach(self, arcs, level):
        """Slowest path from each start to the end of `arcs`."""
        out = {}
        for source, parts in arcs.items():
            if source[0] == "pad":
                self.keep(out, source, Path(Path(None, source[1], ()), source[1], parts))
            else:
                for start, path in self.arrivals(source[1], level).items():
                    self.keep(out, start, Path(path, path.at, parts))
        return out

    def captured(self):
        """Every (cell, start, path, time before the clock edge) that ends at a register."""
        for cell in self.cells.values():
            if cell.kind == "comb":
                continue
            ends = [(cell.data, "setup", cell.setup), (cell.enable, "enable setup", cell.enable_setup)]
            if cell.direct:
                if cell.recovery is None:
                    self.skipped.add("set or reset recovery")
                else:
                    ends.append((cell.direct, "recovery", cell.recovery))
            for arcs, name, need in ends:
                for start, path in self.reach(arcs, 1).items():
                    yield cell, start, Path(path, cell.name, ((name, need),))

    def report(self):
        clocks, setup, out, pins = {}, None, None, None
        for cell, start, path in self.captured():
            domain = self.domain(cell)
            capture = max(map(total, cell.clock.values()), default=0)
            if start[0] == "clock":
                if start[1] != domain:
                    self.crossings.add((self.clock_name(start[1]), self.clock_name(domain)))
                    continue
                # A latch is read when its gate closes, at the edge opposite to the one that opens it.
                half = cell.falling is None or start[2] != (cell.falling ^ (cell.kind == "latch"))
                period = (path.ps - capture) * (2 if half else 1)
                if domain not in clocks or clocks[domain][0] < period:
                    clocks[domain] = period, path, half, capture
            elif domain[0] == "pad" and (setup is None or setup[0] < path.ps - capture):
                setup = path.ps - capture, path, self.clock_name(domain)
        roots = {}
        self.skipped.update(c.missing for c in self.cells.values() if c.missing)
        for key, cell in self.cells.items():
            if cell.pad is None:
                continue
            ends = [(start, Path(path, cell.pad, cell.out)) for start, path in self.arrivals(key, 2).items()]
            ends += [(start, Path(path, cell.pad, cell.oe_out)) for start, path in self.reach(cell.oe, 2).items()]
            for start, path in ends:
                start = start[1:] if start[0] == "direct" else start
                if start[0] == "clock":
                    lead = self.lead(start[1], roots)
                    if lead is None:
                        self.skipped.add("clock-to-output of a clock with no single pin behind it")
                        continue
                    if out is None or out[0] < path.ps + lead.ps:
                        out = path.ps + lead.ps, path, lead
                elif pins is None or pins[0] < path.ps:
                    pins = path.ps, path
        return self.summary(clocks, setup, out, pins)

    def lead(self, domain, roots):
        """Delay from a clock pin to the sources of a clock made on the chip."""
        if domain in roots:
            return roots[domain]
        roots[domain] = None  # a ring of ripple clocks has no pin
        best = Path(None, domain[1], ()) if domain[0] == "pad" else None
        if domain[0] != "pad":
            cell = next(c for c in self.cells.values() if c.kind != "comb" and self.domain(c) == domain)
            for source in cell.clock:
                if source[0] == "pad":
                    found = [Path(None, source[1], ())]
                else:
                    found = []
                    for start, path in self.arrivals(source[1], 0).items():
                        if start[0] == "clock":
                            before = self.lead(start[1], roots)
                            if before is None:
                                continue
                            found.append(Path(before, path.at, (("ripple", path.ps),)))
                        elif start[0] == "pad":
                            found.append(path)
                for path in found:
                    if best is None or best.ps < path.ps:
                        best = path
        roots[domain] = best
        return best

    def summary(self, clocks, setup, out, pins):
        result, critical = {}, None
        rows = []
        for domain, (period, path, half, capture) in clocks.items():
            wide = 2 * self.widths.get(("WLH" if "WLH" in self.widths else "CW") if domain[0] == "pad" else
                                       ("PLH" if "PLH" in self.widths else "PCW"), 0)
            row = dict(clock=self.clock_name(domain), period_ns=ns(max(period, wide)),
                       mhz=int(1e8 / max(period, wide)) / 100, path=names(path))
            row["array_passes"] = passes(path)
            if wide >= period:
                row["limit"] = "minimum clock pulse width"
            if half:
                row["edges"] = "opposite: the path has half a period"
            rows.append((max(period, wide), row, path, capture))
        rows.sort(key=lambda r: (-r[0], r[1]["clock"]))
        if rows:
            result["register_to_register"] = [r[1] for r in rows]
            critical = rows[0][2]
        if setup:
            result["input_setup"] = dict(ns=ns(setup[0]), clock=setup[2], path=names(setup[1]))
        if out:
            result["clock_to_output"] = dict(ns=ns(out[0]), path=(names(out[2]) + " -> " if out[2].before else "") + names(out[1]))
        if pins:
            result["pin_to_pin"] = dict(ns=ns(pins[0]), path=names(pins[1]), array_passes=passes(pins[1]))
        critical = critical or (pins or out or setup or (0, None))[1]
        result["critical_path"] = critical.steps() if critical else []
        if self.crossings:
            result["not_analysed_clock_crossings"] = [f"{a} -> {b}" for a, b in sorted(self.crossings)]
        if self.loops:
            result["loops_cut_at"] = sorted(self.loops)
        if self.skipped:
            result["not_covered"] = sorted(self.skipped)
        return result


def net_names(module):
    """{net: the user's name for it}. Ports come first, then the shortest written name. Names that the
    synthesizer made up are left out: they are long and hold paths of the build machine."""
    out = {}
    for group in ("ports", "netnames"):
        for name, item in sorted(module[group].items(), key=lambda kv: (len(kv[0]), kv[0])):
            if item.get("hide_name") or "$" in name:
                continue
            bits = item["bits"]
            for i, bit in enumerate(bits):
                index = item.get("offset", 0) + (len(bits) - 1 - i if item.get("upto") else i)
                out.setdefault(bit, name if len(bits) == 1 and "offset" not in item else f"{name}[{index}]")
    return out


def cost(result):
    """What to compare two fits by: the slowest clock period, else the slowest way through the chip, in ns."""
    timing = result[1]
    if "register_to_register" in timing:
        return timing["register_to_register"][0]["period_ns"]
    return timing.get("pin_to_pin", {}).get("ns", 0)


def faster(result, other):
    """A gain below 1 % is not worth another image."""
    return cost(result) < 0.99 * cost(other)


def improvable(result):
    """Another choice of functions can only help when the slowest path goes through the array twice."""
    timing = result[1]
    row = timing["register_to_register"][0] if "register_to_register" in timing else timing.get("pin_to_pin", {})
    return row.get("array_passes", 0) > 1 and "limit" not in row


def target_mhz(text):
    value = float(text)
    if not 0 < value < 10000:
        raise ValueError
    return value


def analyse(cells, info, note="", assumptions=(), target=None):
    """(estimated MHz or None, the `timing` object of summary.json). Raises when a requested target is missed."""
    result = Analysis(cells, info["widths"]).report()
    speed = result["register_to_register"][0]["mhz"] if "register_to_register" in result else None
    timing = dict(speed_grade=info["speed_grade"], speed_grade_assumed=info["assumed"], **result,
                  assumptions=[*([note] if note else []), "published worst-case delays, not measured on hardware",
                               *assumptions], source=info["source"])
    if target is not None:
        require_target(target, speed, result, info)
        timing["target_mhz"] = target
    return speed, timing


def require_target(target, speed, result, info):
    if speed is None:
        raise ValueError("a frequency target needs a path between registers of one clock, and this design has none")
    if speed < target:
        row = result["register_to_register"][0]
        raise ValueError(f"timing target missed: {row['clock']} reaches {speed:.2f} MHz of {target:g} MHz "
                         f"in grade {info['speed_grade']}, limited by {row.get('limit', row['path'])}")


# Adapters: the delays of each decoded image. `names` gives the user's name of a pad or a macrocell.

def clocked(cell, t, setup="SUI"):
    cell.launch = (("COI", t["COI"]),)
    cell.setup = t[setup]


def xc9500(dev, config, products, wired, names, outputs, t):
    """XAPP071 and XAPP111. Borrowed product terms cost PTA, and PTA2 for each macrocell further away."""
    cells, mcs, pts = {}, 18, 5
    local = t.get("LF")
    pad_out = lambda fb, mc: (("OUT", t["OUT"]),) + (() if config["mc", fb, mc, "IOB_SLEW"] == "FAST" else (("SLEW", t["SLEW"]),))

    def sources(fb, im):
        name = config["im", fb, im]
        if name.startswith("FBK_MC"):
            return [(("mc", (fb, int(name[6:]))), (("LF", local),))]
        if name == "UIM":
            return [(("mc", at), (("F", t["F"]),)) for at in wired[fb, im]]
        kind, a, b = name.split("_")
        at = int(a), int(b)
        return [(("mc", at), (("F", t["F"]),)) if kind == "MC" else (("pad", names["pad", at]), (("IN", t["IN"]),))]

    def row(arcs, fb, mc, pt, parts):
        for im, _ in products[fb, mc, pt]:
            for source, first in sources(fb, im):
                add(arcs, source, first + parts)

    def network(name):
        net = name.rstrip("0123")
        get = lambda key: config["global", key]
        index = int(name[-1]) if net != "FSR" else 0
        if net != "FSR" and dev.old:
            index = int(get(f"{name}_MUX")[-1])
        at = {"FCLK": dev.gclk, "FOE": dev.goe, "FSR": [dev.gsr]}[net][index]
        key = {"FCLK": "GCK", "FOE": "GTS", "FSR": "GSR"}[net]
        return ("pad", names["pad", tuple(at)]), ((key, t[key]),)

    def own(fb, mc, kind):
        return [pt for pt in range(pts) if config["mc", fb, mc, f"PT[{pt}].ALLOC"] == kind and products[fb, mc, pt]]

    def logic(pt_hp):
        return (("LOGI", t["LOGI"]),) if pt_hp else (("LOGILP", t["LOGILP"]),)

    for (fb, mc) in sorted(names["cells"]):
        get = lambda name: config["mc", fb, mc, name]
        cell = cells[fb, mc] = Cell(names["mc", (fb, mc)], "ff" if get("OUT_MUX") == "FF" else "comb")
        for pt in own(fb, mc, "SUM") + ([4] if get("PT[4].ALLOC") == "SPECIAL" else []):
            row(cell.data, fb, mc, pt, logic(get(f"PT[{pt}].HP")))
        for step, way in ((-1, "UP"), (1, "DOWN")):
            if get(f"IMPORT_{way}_ALLOC") != "SUM":
                continue
            peer, span = (mc + step) % mcs, 1
            while span < mcs and config["mc", fb, peer, "EXPORT_CHAIN_DIR"] == way:
                cost = (("PTA", t["PTA"]),) + ((("PTA2", (span - 1) * t["PTA2"]),) if span > 1 else ())
                for pt in own(fb, peer, "EXPORT"):
                    row(cell.data, fb, peer, pt, logic(config["mc", fb, peer, f"PT[{pt}].HP"]) + cost)
                if config["mc", fb, peer, f"IMPORT_{way}_ALLOC"] != "EXPORT":
                    break
                peer, span = (peer + step) % mcs, span + 1

        def control(arcs, choice, pt, key):
            if choice == "PT":
                if get(f"PT[{pt}].ALLOC") == "SPECIAL":
                    if key in t:
                        row(arcs, fb, mc, pt, ((key, t[key]),))
                    else:
                        cell.missing = "product-term set or reset: the source gives no delay"
            elif choice not in ("NONE", "OE_MUX"):
                source, parts = network(choice)
                add(arcs, source, parts)

        if cell.kind == "ff":
            clocked(cell, t)
            control(cell.clock, get("CLK_MUX"), 0, "PTCK")
            cell.falling = bool(not dev.old and get("CLK_INV") or dev.old and get("CLK_MUX") != "PT"
                                and config["global", get("CLK_MUX") + "_INV"])
            literals = products[fb, mc, 0] if get("CLK_MUX") == "PT" else ()
            if len(literals) == 1:
                cell.falling ^= not next(iter(literals))[1]
            cell.function = frozenset((s, p) for im, p in literals for s, _ in sources(fb, im)), cell.falling
            ce = "NONE" if dev.old else get("CE_MUX")
            if ce != "NONE":
                row(cell.enable, fb, mc, int(ce[2]), (("PTCE", t["PTSR"]),))
                cell.enable_setup = t["ECSU"]
            for which, pt in (("RST_MUX", 2), ("SET_MUX", 3)):
                if ce != f"PT{pt}":
                    control(cell.direct, get(which), pt, "PTSR")
            cell.direct_out, cell.recovery = (("AOI", t["AOI"]),), t["RAI"]
        else:
            cell.through = (("PDI", t["PDI"]),)
        if (fb, mc) in outputs:
            cell.pad, cell.out = outputs[fb, mc], pad_out(fb, mc)
            cell.oe_out = (("EN", t["EN"]),)
            way = get("IOB_OE_MUX") if dev.old else "OE_MUX"
            if way == "OE_MUX":
                control(cell.oe, get("OE_MUX"), 1, "PTTS")
    return cells


def xpla3(dev, config, products, sums, names, outputs, t):
    """DS012. A single product term has a direct way to the macrocell; the OR array and foldback cost more."""
    cells, ims = {}, 40

    def literals(fb, pt, parts=()):
        for im, positive in products[fb, pt]:
            if im >= ims:
                yield from ((s, p, None) for s, p, _ in literals(fb, im, (("LOGI3", t["LOGI3"]),) + parts))
                continue
            name = config["im", fb, im]
            if name in ("VCC", "GND"):
                continue
            if name.startswith("GCLK"):
                yield ("pad", names["pad", ("GCLK", int(name[4:]))]), (("IN", t["IN"]),) + parts, positive
                continue
            kind, a, b = name.split("_")
            at = int(a), int(b)
            if kind == "IOB" and config["mc", int(a), int(b), "IOB_ZIA_MUX"] == "IBUF":
                yield ("pad", names["pad", at]), (("IN", t["IN"]),) + parts, positive
            else:
                yield ("mc", at), (("F", t["F"]),) + parts, positive

    def row(arcs, fb, pt, parts):
        found = list(literals(fb, pt, parts))
        for source, way, _ in found:
            add(arcs, source, way)
        return found

    for (fb, mc) in sorted(names["cells"]):
        get = lambda name: config["mc", fb, mc, name]
        cell = cells[fb, mc] = Cell(names["mc", (fb, mc)], "comb")
        lut = get("LUT")
        if any(lut[i] != lut[i ^ 1] for i in range(4)):
            for pt in sums[fb, mc]:
                row(cell.data, fb, pt, (("LOGI2", t["LOGI2"]),))
        if any(lut[i] != lut[i ^ 2] for i in range(4)):
            row(cell.data, fb, 8 + 2 * mc, (("LOGI1", t["LOGI1"]),))

        def control(arcs, kind, key):
            """The product term behind a control input, with its delay; [] for a constant."""
            name = get(f"{kind}_MUX")
            if name in ("GND", "VCC", "PULLUP"):
                return []
            if name == "PT":
                return row(arcs, fb, 9 + 2 * mc, ((key, t[key]),))
            if name.startswith("LCT"):
                return row(arcs, fb, int(name[3]), ((key, t[key]),))
            if name.startswith("UCT"):
                found = {v for k, v in config.items() if k[0] == "global" and k[1].endswith(f".{name}")}
                m = re.fullmatch(r"FB(\d+)_LCT(\d)", *found)
                return row(arcs, int(m[1]), int(m[2]), ((key, t[key]), ("UDA", t["UDA"])))
            net = config["fb", fb, "FCLK_MUX"].split("_")[int(name[4])]
            add(arcs, ("pad", names["pad", ("GCLK", int(net[4:]))]), (("GCK", t["GCK"]),))
            return []

        if get("MC_ZIA_MUX") == "REG" or get("MC_IOB_MUX") == "REG" if mc in dev.io_mcs else get("MC_ZIA_MUX") == "REG":
            mode = get("REG_MODE")
            cell.kind = "latch" if mode == "LATCH" else "ff"
            clocked(cell, t)
            cell.falling = bool(get("CLK_INV"))
            found = control(cell.clock, "CLK", "PTCK")
            if get("CLK_MUX").startswith("LCT") and config["fb", fb, f"LCT{get('CLK_MUX')[3]}_INV"]:
                cell.falling ^= True
            if len(found) == 1 and found[0][2] is not None:
                cell.falling ^= not found[0][2]
            cell.function = frozenset((s, p) for s, _, p in found), cell.falling
            cell.through = (("LDI", t["LDI"]),)
            if mode == "DFFCE":
                control(cell.enable, "CE", "LOGI1")
                cell.enable_setup = t["ECSU"]
            for kind in ("RST", "SET"):
                control(cell.direct, kind, "LOGI1")
            cell.direct_out, cell.recovery = (("AOI", t["AOI"]),), t["RAI"]
            if get("REG_D_IREG"):
                cell.data = {("pad", names["pad", (fb, mc)]): (("FIN", t["FIN"]),)}
        if (fb, mc) in outputs:
            cell.pad = outputs[fb, mc]
            cell.out = (("OUT", t["OUT"]),) + (() if get("IOB_SLEW") == "FAST" else (("SLEW", t["SLEW"]),))
            cell.oe_out = (("EN", t["EN"]),)
            control(cell.oe, "OE", "LOGI1")
    return cells


def lc4k(readback, names, outputs, t, blocks):
    """TN1004. The images use the macrocell path, 3.3 V LVCMOS pads and the library's slow slew rate.

    A signal is slower for each further logic block that it feeds (BLA). The readback names pads, not
    blocks, so the count is the worst case: every macrocell in a block of its own, up to all of them.
    """
    pin = ("LVCMOS33_in", t["LVCMOS33_in"])
    drive = (("LVCMOS33_out", t["LVCMOS33_out"]), ("SLEW", t["SLEW"]))
    rows, reach = [], {}
    for line in readback.splitlines():
        _, label, clock, mode, rest = line.split(" ", 4)
        rows.append((label, clock, mode, rest))
        for word in re.findall(r"[+-]([pq]\w+)", rest):
            reach.setdefault(word, set()).add(label)
    cells = {}

    def product(arcs, text, parts):
        for word in re.findall(r"[+-]([pq]\w+)", text):
            extra = min(len(reach[word]), blocks) - 1
            way = (("ROUTE", t["ROUTE"]),) + ((("BLA", extra * t["BLA"]),) if extra else ())
            if word[0] == "q":
                add(arcs, ("mc", word[1:]), (("FBK", t["FBK"]),) + way + parts)
            else:
                add(arcs, ("pad", names[word[1:]]), (("IN", t["IN"]), pin) + way + parts)

    for label, clock, mode, rest in rows:
        cell = cells[label] = Cell(names[label], "comb" if clock == "-" else "ff")
        enable, _, terms = rest.partition("positive") if "positive" in rest else rest.partition("negative")
        chain = (terms.count("[") - 1) // 20
        product(cell.data, terms, (("MCELL", t["MCELL"]),) + ((("EXP", chain * t["EXP"]),) if chain > 0 else ()))
        if cell.kind == "ff":
            cell.clock[("pad", names[clock])] = (("GCLK_IN", t["GCLK_IN"]), pin)
            cell.launch, cell.setup = (("COi", t["COi"]),), t["S"]
        else:
            cell.through = (("PDi", t["PDi"]),)
        if label in outputs:
            cell.pad = outputs[label]
            cell.out = (("ORP", t["ORP"]), ("BUF", t["BUF"])) + drive
            cell.oe_out = (("EN", t["EN"]),) + drive
            product(cell.oe, enable, (("PTOE", t["PTOE"]),))
    return cells


def coolrunner2(chip, ports, outputs, t, labels=None):
    """XAPP375, from the decoder of openfpga_verify.py. The adders are the worst of the voltages a bank allows.

    `labels` may name the macrocells: {(block, macrocell): text}.
    """
    cells, todo = {}, []
    pin = ("IN25/IN33", max(t["IN25"], t["IN33"]))
    drive = ("OUT25/OUT33", max(t["OUT25"], t["OUT33"]))
    slow = max(t["SLEW"], t.get("SLEW25", 0), t.get("SLEW33", 0))
    hysteresis = max(t["HYS33"], t.get("HYS25", 0))

    def schmitt(site):
        mode = chip.config.get("IPAD0_IBUF_MODE") if site == "IPAD0" else chip.fbs[site[0]][3][site[1]].get("IBUF_MODE")
        return (("HYS25/HYS33", hysteresis),) if mode != "PLAIN" else ()

    def literals(b, i):
        imux, ands, _, _ = chip.fbs[b]
        for j in range(40):
            for k, positive in ((0, True), (1, False)):
                if ands[i][2 * j + k] != "0" or imux[j] == "VCC":
                    continue
                if imux[j] == "IPAD0":
                    yield ("pad", ports["IPAD0"]), (("IN", t["IN"]), pin) + schmitt("IPAD0"), positive
                    continue
                kind, a, m = re.fullmatch(r"(IOB|MC)_C0B(\d+)MC(\d+)", imux[j]).groups()
                at = int(a), int(m)
                mode = chip.fbs[at[0]][3][at[1]][kind + "_ZIA_MUX"]
                if mode == "IBUF":
                    yield ("pad", ports[at]), (("IN", t["IN"]), pin) + schmitt(at), positive
                else:
                    # A macrocell may give its register to the pin and its logic to the array.
                    todo.append((*at, mode == "REG"))
                    yield ("mc", todo[-1]), (("F", t["F"]),), positive

    def row(arcs, b, i, parts):
        found = list(literals(b, i))
        for source, way, _ in found:
            add(arcs, source, way + parts)
        return found

    todo += [(b, m, chip.fbs[b][3][m]["MC_IOB_MUX"] == "REG") for b, m in sorted(outputs)]
    pins = set(todo)
    while todo:
        b, m, registered = key = todo.pop()
        if key in cells:
            continue
        c, ors = chip.fbs[b][3][m], chip.fbs[b][2]
        name = ports[b, m] if key in pins else (labels or {}).get((b, m)) or f"FB{b + 1}_{m + 1}"
        cell = cells[key] = Cell(name, "comb" if not registered else "latch" if c["REG_MODE"] == "LATCH" else "ff")
        for i in range(56):
            if ors[i][m] == "0":
                row(cell.data, b, i, (("LOGI1", t["LOGI1"]), ("LOGI2", t["LOGI2"])))
        if c["XOR_MUX"] in ("PT", "PT_INV"):
            row(cell.data, b, 10 + 3 * m, (("LOGI1", t["LOGI1"]),))
        control = (("CT", t["CT"]),)
        if cell.kind != "comb":
            mode = c["CLK_MUX"]
            cell.falling, found = c["CLK_INV"] == "1", []
            if mode.startswith("FCLK"):
                site, divided = chip.special["GCLK" + mode[-1]], ""
                if mode == "FCLK2" and chip.config.get("CLKDIV_ENABLE") == "1":
                    # Pads and divided clocks are different clocks. The sheets give no delay for the divider.
                    divided = f" / {chip.config['CLKDIV_DIV']}"
                    cell.missing = "delay of the clock divider"
                cell.clock["pad", ports[site] + divided] = (("GCK", t["GCK"]), pin) + schmitt(site)
            else:
                found = row(cell.clock, b, 4 if mode == "CT4" else 10 + 3 * m, control)
            if len(found) == 1:
                cell.falling ^= not found[0][2]
            if c["CLK_DDR"] == "1":
                cell.falling = None
            cell.function = frozenset((s, p) for s, _, p in found), cell.falling
            direct = c.get("REG_D_MUX", "XOR") != "XOR"
            clocked(cell, t, "SUI" if mode.startswith("FCLK") else ("SUI_DPT" if direct else "SUI_PT"))
            cell.through = (("LDI", t["LDI"]),)
            if direct:
                cell.data = {("pad", ports[b, m]): (("DIN", t["DIN"]), pin) + schmitt((b, m))}
            if c["REG_MODE"] == "DFFCE":
                row(cell.enable, b, 10 + 3 * m, control)
                cell.enable_setup = t["ECSU"]
            for which, shared in (("RST_MUX", 5), ("SET_MUX", 6)):
                if c[which] == "FSR":
                    site = chip.special["GSR"]
                    add(cell.direct, ("pad", ports[site]), (("GSR", t["GSR"]), pin) + schmitt(site))
                elif c[which] != "GND":
                    row(cell.direct, b, shared if c[which].startswith("CT") else 8 + 3 * m, control)
            cell.direct_out = (("AOI", t["AOI"]),)
        else:
            cell.through = (("PDI", t["PDI"]),)
        if key in pins:
            cell.pad = ports[b, m]
            extra = (drive,) + ((("SLEW", slow),) if c.get("IOB_SLEW") != "FAST" else ())
            cell.out, cell.oe_out = (("OUT", t["OUT"]),) + extra, (("EN", t["EN"]),) + extra
            if c["OE_MUX"] in ("PT", "CT7"):
                row(cell.oe, b, 9 + 3 * m if c["OE_MUX"] == "PT" else 7, control)
            elif c["OE_MUX"].startswith("FOE"):
                site = chip.special["GOE" + c["OE_MUX"][3]]
                add(cell.oe, ("pad", ports[site]), (("GTS", t["GTS"]), pin) + schmitt(site))
    return cells
