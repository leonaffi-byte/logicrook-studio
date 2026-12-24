#!/usr/bin/env python3
"""Vendor-free ATF1502AS and ATF1504AS JEDEC fitter using Project Bureau data."""
import argparse
import csv
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import random
import re
import subprocess
import sys

import open_gal as gal
from open_gal import require

LIB = Path(__file__).resolve().parents[1] / "lib"


@lru_cache(None)
def _parts_cached():
    with (LIB / "open_atf15.tsv").open() as stream:
        return tuple((r["part"], (r["device"], r["package"])) for r in csv.DictReader(stream, delimiter="\t"))


def parts():
    return dict(_parts_cached())


@lru_cache(None)
def _load_db():
    with gzip.open(LIB / "open_atf15.json.gz", "rt") as f:
        return json.load(f)


@lru_cache(None)
def _block_tables(die_key):
    """Precompute switch adjacency and pterm column lookup tables per block."""
    d = _load_db()[die_key]
    sw_by_src = {}
    pt_cols = {}
    for bname, binfo in d["blocks"].items():
        adj = {}
        for sw in binfo["switches"]:
            for src in d["switches"][sw]["mux"]["values"]:
                adj.setdefault(src, []).append(sw)
        sw_by_src[bname] = {src: tuple(sws) for src, sws in adj.items()}
        cols = []
        for point, idx in binfo["pterm_points"].items():
            if point.endswith("_FLB"):
                cols.append((idx, point[:-4], "FLB"))
            else:
                line, pol = point.rsplit("_", 1)
                cols.append((idx, line, pol))
        pt_cols[bname] = tuple(cols)
    return sw_by_src, pt_cols


class Layout:
    ra = v8 = False
    pad_feedback = True

    def __init__(self, part):
        entry = parts().get(part)
        require(entry, "choose an exact ATF15xx order code")
        self.name, self.package = entry
        self.die_key = self.name[:9]
        self.db = d = _load_db()[self.die_key]
        self.count = d["ranges"]["reserved"][1]
        pinout = d["pins"][self.package]
        reserved = {d["specials"][s] for s in ("TDI", "TMS", "TCK", "TDO")}
        # Some 1504 macrocell fields are unknown. Retain the upstream
        # unused-cell template verbatim there and forbid pad assignment.
        reserved.update(m["pad"] for m in d["macrocells"].values() if "oe_mux" not in m)
        self.pads = {int(p): pad for pad, p in pinout.items() if pad not in reserved}
        self.inputs = set(self.pads)
        self.outputs = {int(pinout[m["pad"]]): mc for mc, m in d["macrocells"].items()
                        if m["pad"] in pinout and m["pad"] not in reserved}
        self.clocks = {p for p, pad in self.pads.items()
                       if pad + "_PAD" in d["globals"]["GCLK1"]["mux"]["values"]}
        self.clr_pin = next((p for p, pad in self.pads.items() if pad == d["specials"]["CLR"]), None)
        self.clock = None
        self.hidden = set()
        self.helper_order = []
        self.clock_routes = {}
        self.clock_select = {}
        self.gclr_invert = None
        self.gclr_pins = set()
        self.goe_routes = {}
        self.goe_select = {}
        self.reg_init = {}
        self.cascade_donors = {}  # donor_mc -> list of literal tuples
        self.cascade_targets = {}  # target_pin -> list of donor_mcs (in chain order)
        self.foldbacks = {}       # flb_mc -> literals tuple (programmed into PT1 with pt1_mux="flb")

    def assign_clocks(self, clocking):
        routes = sorted(set(clocking.values()))
        require(len(routes) <= 3, "at most three distinct global clock and edge combinations")
        self.clock_routes = {f"GCLK{i+1}": pair for i, pair in enumerate(routes)}
        select = {pair: name for name, pair in self.clock_routes.items()}
        self.clock_select = {pin: select[pair] for pin, pair in clocking.items()}

    def reserve_register(self, used):
        free = set(self.outputs) - used - self.hidden
        require(free, "no spare macrocell for internal logic")
        pin = min(free)
        self.hidden.add(pin)
        return pin

    def block_of(self, pin):
        return self.db["macrocells"][self.outputs[pin]]["block"]

    def source(self, pin, regs):
        return self.outputs[pin] + "_FB" if pin in regs or pin in self.hidden else self.pads[pin] + "_PAD"


def route(d, block, sources, sw_adj=None):
    """Match each required source to a unique block input via augmenting paths."""
    if sw_adj is not None:
        edges = {src: sw_adj.get(src, ()) for src in sources}
    else:
        edges = {src: [s for s in d["blocks"][block]["switches"]
                       if src in d["switches"][s]["mux"]["values"]] for src in sources}
    owner = {}

    def augment(src, seen):
        for switch in edges[src]:
            if switch in seen:
                continue
            seen.add(switch)
            if switch not in owner or augment(owner[switch], seen):
                owner[switch] = src
                return True
        return False

    for src in sorted(sources, key=lambda s: (len(edges[s]), s)):
        require(augment(src, set()), f"no legal input route for {src} in block {block}")
    return owner


def put(bits, field, choice):
    value = field["values"][choice]
    for i, index in enumerate(field["fuses"]):
        bits[index] = (value >> i) & 1


def get(bits, field):
    word = sum(bits[k] << i for i, k in enumerate(field["fuses"]))
    return next((k for k, v in field["values"].items() if v == word), None)


def _parse_atf_netlist(module, pins, layout):
    buffers = {}
    inputs, outputs, drivers, regs = {}, {}, {}, {}
    count = 0
    bidirectional = set()
    for name, port in module["ports"].items():
        inout = port["direction"] == "inout"
        require(port["direction"] in ("input", "output") or inout, "inout port")
        for j, bit in enumerate(port["bits"]):
            index = port.get("offset", 0) + (len(port["bits"]) - 1 - j if port.get("upto") else j)
            key = name if len(port["bits"]) == 1 and "offset" not in port else f"{name}[{index}]"
            require(key in pins, f"missing pin for {key}")
            count += 1
            pin = pins[key]
            if port["direction"] == "output" or inout:
                require(pin in layout.outputs, f"pin {pin} has no output macrocell")
                outputs[pin] = bit
            if inout:
                bidirectional.add(pin)
            if port["direction"] == "input" or inout:
                require(isinstance(bit, int) and bit not in inputs, "aliased input")
                inputs[bit] = pin
    require(count == len(pins) and outputs, "extra assignment or no outputs")
    init_bits = {}
    for net in module.get("netnames", {}).values():
        init = net.get("attributes", {}).get("init", "")
        if set(init) & set("01"):
            for bit, ch in zip(net.get("bits", []), reversed(init)):
                if ch in "01":
                    val = int(ch)
                    require(isinstance(bit, int), "explicit register startup state is unsupported")
                    if bit in init_bits:
                        require(init_bits[bit] == val, "conflicting register startup state")
                    init_bits[bit] = val
    for c in module["cells"].values():
        kind, wires = c["type"], c["connections"]
        require(all(len(w) == 1 for w in wires.values()), f"unmapped cell {kind}")
        w = {k: v[0] for k, v in wires.items()}
        if kind == "$_TBUF_":
            buffers[w["Y"]] = w
        elif m := re.fullmatch(r"\$_DFF_([PN])(?:([PN])([01]))?_", kind):
            edge, rpol, rval = m.groups()
            info = dict(D=w["D"], C=w["C"], falling=(edge == "N"),
                        ar=None, ar_inv=False, as_=None, as_inv=False)
            if rpol is not None:
                if rval == "0":
                    info["ar"], info["ar_inv"] = w["R"], (rpol == "N")
                else:
                    info["as_"], info["as_inv"] = w["R"], (rpol == "N")
            regs[w["Q"]] = info
        elif m := re.fullmatch(r"\$_DFFSR_([PN])([PN])([PN])_", kind):
            edge, spol, rpol = m.groups()
            regs[w["Q"]] = dict(D=w["D"], C=w["C"], falling=(edge == "N"),
                                ar=w["R"], ar_inv=(rpol == "N"),
                                as_=w["S"], as_inv=(spol == "N"))
        else:
            require(kind in ("$_NOT_", "$_AND_", "$_OR_", "$_XOR_", "$_MUX_", "$_XNOR_"),
                    f"unsupported gate or storage type {kind}")
            drivers[w["Y"]] = (kind, w)
    oe_bits = {}
    for pin, bit in outputs.items():
        if bit in buffers:
            oe_bits[pin] = buffers[bit]["E"]
            outputs[pin] = buffers[bit]["A"]
    require(bidirectional <= oe_bits.keys(), "inout must have a terminal tri-state buffer")
    require(len(oe_bits) == len(buffers), "internal or shared tri-state buffer")
    require(set(inputs.values()) <= layout.inputs, "reserved input, power, clock, OE or macrocell pin")
    regpins = {}
    used = set(inputs.values()) | set(outputs)
    for bit in regs:
        matches = [p for p, b in outputs.items() if b == bit and p not in bidirectional]
        if not matches:
            pin = layout.reserve_register(used)
            used.add(pin)
            outputs[pin] = bit
            matches.append(pin)
        require(len(matches) == 1, "each register must drive exactly one top-level pin directly")
        regpins[bit] = matches[0]
    layout.reg_init = {}
    for bit, val in init_bits.items():
        require(bit in regpins, "explicit register startup state is unsupported")
        pin = regpins[bit]
        require(val == 0, f"ATF15xx registers power up LOW (0); pin {pin} cannot initialize to 1")
        layout.reg_init[pin] = 0
    sources = {**inputs, **regpins}
    return inputs, outputs, drivers, regs, oe_bits, regpins, sources


def _resolve_pin_polarity(bit, inputs, drivers, inv=False):
    seen = set()
    while bit in drivers and drivers[bit][0] == "$_NOT_" and bit not in seen:
        seen.add(bit)
        bit = drivers[bit][1]["A"]
        inv = not inv
    if bit in inputs:
        return inputs[bit], inv
    return None, inv


def mapped(module, pins, layout):
    """Extract truth tables, registers, enables, clocks, async resets and presets."""
    inputs, outputs, drivers, regs, oe_bits, regpins, sources = _parse_atf_netlist(module, pins, layout)
    evaluate, signals, full = gal.gate_evaluator(sources, drivers)

    # Assign clocks: prefer up to three global (pin, falling) routes on dedicated
    # GCLK pins; any non-global or overflow clock uses the macrocell's PT4 clock.
    gclk_candidates = {}
    pt4_clock_masks = {}
    all_clk_pins = set()
    for bit, info in regs.items():
        pin = regpins[bit]
        cpin, falling = _resolve_pin_polarity(info["C"], inputs, drivers, info["falling"])
        if cpin is not None and cpin in layout.clocks:
            gclk_candidates[pin] = (cpin, falling)
            all_clk_pins.add(cpin)
        else:
            mask = evaluate(info["C"]) ^ (full if info["falling"] else 0)
            require(mask not in (0, full), "register clock is constant")
            pt4_clock_masks[pin] = mask
            if cpin is not None:
                all_clk_pins.add(cpin)
    # Pick the three most common dedicated global clock/edge pairs.
    counts = {}
    for pair in gclk_candidates.values():
        counts[pair] = counts.get(pair, 0) + 1
    chosen_global = sorted(sorted(counts, key=lambda p: (-counts[p], p))[:3])
    gclk_assign = {}
    for pin, pair in gclk_candidates.items():
        if pair in chosen_global:
            gclk_assign[pin] = pair
        else:
            cpin, falling = pair
            pt4_clock_masks[pin] = signals[cpin] ^ (full if falling else 0)
    if gclk_assign:
        layout.assign_clocks(gclk_assign)
    layout.clock = next(iter(all_clk_pins)) if len(all_clk_pins) == 1 and not pt4_clock_masks else None

    enables = {pin: evaluate(bit) for pin, bit in oe_bits.items()}
    resets = {}
    presets = {}
    for bit, info in regs.items():
        pin = regpins[bit]
        if info["ar"] is not None:
            mask = evaluate(info["ar"]) ^ (full if info["ar_inv"] else 0)
            require(mask != full, "register is held in asynchronous reset")
            if mask:
                resets[pin] = mask
        if info["as_"] is not None:
            mask = evaluate(info["as_"]) ^ (full if info["as_inv"] else 0)
            require(mask != full, "register is held in asynchronous preset")
            if mask:
                presets[pin] = mask
    truth = {pin: evaluate(regs[bit]["D"] if regpins.get(bit) == pin else bit)
             for pin, bit in outputs.items()}
    evaluate.cache_clear()
    return truth, set(regpins.values()), signals, full, enables, resets, presets, pt4_clock_masks


def single_or_helper(mask, layout, truth, signals, full, fits, used):
    """Fit a control signal as one product term, or synthesize a buried helper."""
    try:
        return gal.enable_term(mask, signals, full)
    except ValueError:
        helper = layout.reserve_register(used)
        fits[helper] = gal.cover(mask, list(signals), full)
        truth[helper] = mask
        return (helper,)


def assign_goe(layout, pin, mask, signals, full):
    """Route a single-pad output enable through an unused GOE1..GOE6 network."""
    d = layout.db
    for src_pin, sig in signals.items():
        if src_pin in layout.hidden or src_pin not in layout.pads:
            continue
        if mask == sig:
            inv = False
        elif mask == (sig ^ full):
            inv = True
        else:
            continue
        pad_src = layout.pads[src_pin] + "_PAD"
        # Reuse an already configured GOE if it matches exactly.
        for gname, (gsrc, ginv) in layout.goe_routes.items():
            if (gsrc, ginv) == (pad_src, inv):
                layout.goe_select[pin] = gname
                return True
        for i in range(1, 7):
            gname = f"GOE{i}"
            if gname in layout.goe_routes:
                continue
            if pad_src in d["globals"][gname]["mux"]["values"]:
                layout.goe_routes[gname] = (pad_src, inv)
                layout.goe_select[pin] = gname
                return True
    return False


def _mc_budget(layout, pin, enables, pt3_resets, pt4_clocks, pt5_presets):
    pt5_used = (pin in enables and pin not in layout.goe_select) or (pin in pt5_presets)
    mc_name = layout.outputs[pin]
    flb_used = mc_name in layout.foldbacks
    return 5 - flb_used - (pin in pt3_resets) - (pin in pt4_clocks) - pt5_used


def pack_local(layout, fits, enables, regs, pt3_resets=None, pt4_clocks=None, pt5_presets=None):
    """Pack wide macrocells via same-block parallel cascade (cas_mux) and foldback (pt1_mux=flb).

    Cascade borrows up to 5 PTs per adjacent unused predecessor MC in the same block at zero UIM cost.
    Foldback packs extra SOP terms via De Morgan ~(AND_i ~T_i) using spare PT1s in the same block
    (even from active macrocells with <=4 PTs!), deduplicating shared product terms within a block.
    """
    pt3_resets = pt3_resets or {}
    pt4_clocks = pt4_clocks or {}
    pt5_presets = pt5_presets or {}
    d = layout.db
    active_mcs = {layout.outputs[p]: p for p in fits}
    # Map block -> ordered list of macrocell names (MC1..MC16, etc.)
    block_mcs = {}
    for bname, binfo in d["blocks"].items():
        block_mcs[bname] = sorted(binfo["macrocells"], key=lambda m: int(m[2:]))
    # Track shared foldbacks already allocated per block: (block, term_tuple) -> mc_name
    flb_cache = {}
    for mc_name, term in layout.foldbacks.items():
        flb_cache[(d["macrocells"][mc_name]["block"], term)] = mc_name

    # Pass 1: Parallel Expander Cascade from unused predecessor macrocells in the same block.
    for pin in sorted(fits):
        inv, terms = fits[pin]
        budget = _mc_budget(layout, pin, enables, pt3_resets, pt4_clocks, pt5_presets)
        if len(terms) <= budget:
            continue
        mc_name = layout.outputs[pin]
        block = d["macrocells"][mc_name]["block"]
        order = block_mcs[block]
        idx = order.index(mc_name)
        donors = []
        j = idx - 1
        while j >= 0:
            cand = order[j]
            if (cand in active_mcs or cand in layout.cascade_donors or cand in layout.foldbacks
                    or "oe_mux" not in d["macrocells"][cand]):
                break
            donors.append(cand)
            if budget + 5 * len(donors) >= len(terms):
                break
            j -= 1
        if donors and budget + 5 * len(donors) >= len(terms):
            # Keep `budget` terms on target MC, push overflow in chunks of 5 to donor chain.
            rem = list(terms)
            local_terms = tuple(rem[:budget])
            rem = rem[budget:]
            used_donors = []
            for donor in donors:
                if not rem:
                    break
                chunk = tuple(rem[:5])
                rem = rem[5:]
                layout.cascade_donors[donor] = chunk
                used_donors.append(donor)
            layout.cascade_targets[pin] = list(reversed(used_donors))
            fits[pin] = (inv, local_terms)

    # Pass 2: Foldback De Morgan packing (and shared foldback terms) within the same block.
    # For a pin needing > budget terms, if all its terms can be placed into block-local
    # foldback PT1s (reusing shared terms and spare PT1s of active/unused MCs in the same block),
    # then a single product term AND(flb_i) computes ~(OR_i T_i), flipping xor_invert!
    def spare_flb_mcs(block, exclude_mc):
        # Prefer unused macrocells first, then active macrocells with a free PT1 slot.
        unused = []
        active_spare = []
        for cand in block_mcs[block]:
            if cand == exclude_mc or cand in layout.foldbacks or cand in layout.cascade_donors:
                continue
            if "oe_mux" not in d["macrocells"][cand]:
                continue
            if cand not in active_mcs:
                unused.append(cand)
            else:
                cpin = active_mcs[cand]
                # Active MC can donate PT1 if its current terms strictly fit in (budget - 1).
                cbud = _mc_budget(layout, cpin, enables, pt3_resets, pt4_clocks, pt5_presets)
                if len(fits[cpin][1]) <= cbud - 1:
                    active_spare.append(cand)
        return unused + active_spare

    for pin in sorted(fits):
        inv, terms = fits[pin]
        budget = _mc_budget(layout, pin, enables, pt3_resets, pt4_clocks, pt5_presets)
        if len(terms) <= budget or not terms:
            continue
        # Cannot foldback empty term () since ~1 = 0 would kill the product.
        if any(len(t) == 0 for t in terms):
            continue
        # Only plain UIM literals in foldback terms (no nested foldbacks).
        if any(isinstance(lit, str) for t in terms for lit in t):
            continue
        mc_name = layout.outputs[pin]
        block = d["macrocells"][mc_name]["block"]
        need_new = [t for t in terms if (block, t) not in flb_cache]
        # Deduplicate need_new preserving order.
        uniq_new = list(dict.fromkeys(need_new))
        avail = spare_flb_mcs(block, mc_name)
        if len(uniq_new) <= len(avail):
            for t, fmc in zip(uniq_new, avail):
                layout.foldbacks[fmc] = t
                flb_cache[(block, t)] = fmc
            flb_lits = tuple(f"FLB:{flb_cache[(block, t)]}" for t in dict.fromkeys(terms))
            fits[pin] = (not inv, (flb_lits,))


def expand(layout, truth, signals, full, fits, enables, used, regs,
           pt3_resets=None, pt4_clocks=None, pt5_presets=None):
    """Build a tree of sum-of-products cells. Only the root applies inversion or controls."""
    pt3_resets = pt3_resets or {}
    pt4_clocks = pt4_clocks or {}
    pt5_presets = pt5_presets or {}
    for pin, (invert, terms) in list(fits.items()):
        budget = _mc_budget(layout, pin, enables, pt3_resets, pt4_clocks, pt5_presets)
        require(budget >= 1, f"pin {pin} has no product terms left for data")
        pending = list(terms)
        while len(pending) > budget:
            helper = layout.reserve_register(used)
            # Avoid colliding with cascade donors or foldback-only macrocells.
            while layout.outputs[helper] in layout.cascade_donors or layout.outputs[helper] in layout.foldbacks:
                used.add(helper)
                layout.hidden.discard(helper)
                helper = layout.reserve_register(used)
            group = pending[:5]
            fits[helper] = False, tuple(group)
            value = 0
            for literals in group:
                product = full
                for lit in literals:
                    product &= signals[abs(lit)] ^ (full if lit < 0 else 0)
                value |= product
            signals[helper] = truth[helper] = value
            layout.helper_order.append(helper)
            # Append at the tail to balance the levels for long expressions.
            pending = pending[5:] + [(helper,)]
        fits[pin] = invert, tuple(pending)
        if pin in layout.hidden and pin not in regs:
            layout.helper_order.append(pin)


def _block_sources(layout, fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets):
    rows = {b: set() for b in layout.db["blocks"]}
    for pin, (_, terms) in fits.items():
        b = layout.block_of(pin)
        for term in terms:
            for lit in term:
                if isinstance(lit, int):
                    rows[b].add(layout.source(abs(lit), regs))
        for ctrl in (enables, pt3_resets, pt4_clocks, pt5_presets):
            term = ctrl.get(pin)
            if term:
                for lit in term:
                    if isinstance(lit, int):
                        rows[b].add(layout.source(abs(lit), regs))
    d = layout.db
    for donor_mc, terms in layout.cascade_donors.items():
        b = d["macrocells"][donor_mc]["block"]
        for term in terms:
            for lit in term:
                if isinstance(lit, int):
                    rows[b].add(layout.source(abs(lit), regs))
    for flb_mc, term in layout.foldbacks.items():
        b = d["macrocells"][flb_mc]["block"]
        for lit in term:
            if isinstance(lit, int):
                rows[b].add(layout.source(abs(lit), regs))
    return rows


def _can_route_all(layout, fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets):
    d = layout.db
    sw_by_src, _ = _block_tables(layout.die_key)
    for b, srcs in _block_sources(layout, fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets).items():
        if len(srcs) > len(d["blocks"][b]["switches"]):
            return False
        try:
            route(d, b, srcs, sw_adj=sw_by_src[b])
        except ValueError:
            return False
    return True


def _remap_lit(lit, mapping):
    if isinstance(lit, str):
        return lit
    return -mapping.get(-lit, -lit) if lit < 0 else mapping.get(lit, lit)


def _remap_terms(terms, mapping):
    return tuple(tuple(_remap_lit(lit, mapping) for lit in t) for t in terms)


def _remap_term(term, mapping):
    if term is None:
        return None
    return tuple(_remap_lit(lit, mapping) for lit in term)


def rebalance_hidden(layout, fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets,
                     truth, signals, used, resets, presets, pt4_clock_masks):
    """Relocate buried registers and helpers across blocks when UIM routing is congested."""
    if not layout.hidden:
        return fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets, truth, signals, resets, presets, pt4_clock_masks
    if _can_route_all(layout, fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets):
        return fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets, truth, signals, resets, presets, pt4_clock_masks
    d = layout.db
    fixed_pins = set(used) | {
        p for p, mc in layout.outputs.items()
        if mc in layout.cascade_donors or mc in layout.foldbacks
    }
    free_by_block = {b: [] for b in d["blocks"]}
    for p in sorted(set(layout.outputs) - fixed_pins):
        free_by_block[layout.block_of(p)].append(p)
    hidden_list = sorted(layout.hidden)
    # Compute fanin of each fixed pin and each hidden pin (in terms of pin IDs).
    def pin_fanin(p):
        s = {abs(lit) for t in fits[p][1] for lit in t if isinstance(lit, int)}
        for ctrl in (enables, pt3_resets, pt4_clocks, pt5_presets):
            if ctrl.get(p):
                s.update(abs(lit) for lit in ctrl[p] if isinstance(lit, int))
        return s
    fixed_block_fanin = {b: set() for b in d["blocks"]}
    for p in fits:
        if p not in layout.hidden:
            fixed_block_fanin[layout.block_of(p)] |= pin_fanin(p)
    hidden_fanin = {h: pin_fanin(h) for h in hidden_list}
    dice = random.Random(1)
    saved_hidden = set(layout.hidden)
    saved_order = list(layout.helper_order)
    saved_clk = dict(layout.clock_select)
    saved_gclr = set(layout.gclr_pins)
    saved_goe = dict(layout.goe_select)
    saved_cas = dict(layout.cascade_donors)
    saved_flb = dict(layout.foldbacks)
    for attempt in range(60):
        avail = {b: list(ps) for b, ps in free_by_block.items()}
        blk_in = {b: set(s) for b, s in fixed_block_fanin.items()}
        order = sorted(hidden_list, key=lambda h: (-len(hidden_fanin[h]), dice.random()))
        if attempt % 2:
            dice.shuffle(order)
        mapping = {}
        ok = True
        for h in order:
            choices = [b for b, ps in avail.items() if ps]
            if not choices:
                ok = False
                break
            b = min(choices, key=lambda blk: (
                len(hidden_fanin[h] - blk_in[blk]),
                len(blk_in[blk]),
                dice.random(),
            ))
            new_p = avail[b].pop(0 if attempt == 0 else dice.randrange(len(avail[b])))
            mapping[h] = new_p
            blk_in[b] |= hidden_fanin[h]
        if not ok:
            continue
        # Test this candidate mapping.
        layout.hidden = {mapping[h] for h in saved_hidden}
        layout.cascade_donors = {mc: _remap_terms(ts, mapping) for mc, ts in saved_cas.items()}
        layout.foldbacks = {mc: _remap_term(t, mapping) for mc, t in saved_flb.items()}
        cand_fits = {mapping.get(p, p): (inv, _remap_terms(ts, mapping)) for p, (inv, ts) in fits.items()}
        cand_regs = {mapping.get(p, p) for p in regs}
        cand_oe = {mapping.get(p, p): _remap_term(t, mapping) for p, t in enables.items()}
        cand_ar = {mapping.get(p, p): _remap_term(t, mapping) for p, t in pt3_resets.items()}
        cand_ck = {mapping.get(p, p): _remap_term(t, mapping) for p, t in pt4_clocks.items()}
        cand_as = {mapping.get(p, p): _remap_term(t, mapping) for p, t in pt5_presets.items()}
        if _can_route_all(layout, cand_fits, cand_regs, cand_oe, cand_ar, cand_ck, cand_as):
            layout.helper_order = [mapping.get(p, p) for p in saved_order]
            layout.clock_select = {mapping.get(p, p): g for p, g in saved_clk.items()}
            layout.gclr_pins = {mapping.get(p, p) for p in saved_gclr}
            layout.goe_select = {mapping.get(p, p): g for p, g in saved_goe.items()}
            cand_truth = {mapping.get(p, p): v for p, v in truth.items()}
            cand_signals = {mapping.get(p, p): v for p, v in signals.items()}
            cand_resets = {mapping.get(p, p): v for p, v in resets.items()}
            cand_presets = {mapping.get(p, p): v for p, v in presets.items()}
            cand_pt4_masks = {mapping.get(p, p): v for p, v in pt4_clock_masks.items()}
            return (cand_fits, cand_regs, cand_oe, cand_ar, cand_ck, cand_as,
                    cand_truth, cand_signals, cand_resets, cand_presets, cand_pt4_masks)
    # Restore original state so encode() raises the concrete routing error.
    layout.hidden = saved_hidden
    layout.helper_order = saved_order
    layout.clock_select = saved_clk
    layout.gclr_pins = saved_gclr
    layout.goe_select = saved_goe
    layout.cascade_donors = saved_cas
    layout.foldbacks = saved_flb
    return fits, regs, enables, pt3_resets, pt4_clocks, pt5_presets, truth, signals, resets, presets, pt4_clock_masks


def encode(layout, fits, regs, enables, pt3_resets=None, pt4_clocks=None, pt5_presets=None):
    pt3_resets = pt3_resets or {}
    pt4_clocks = pt4_clocks or {}
    pt5_presets = pt5_presets or {}
    d = layout.db
    sw_by_src, _ = _block_tables(layout.die_key)
    bits = [1 if c == "1" else 0 for c in d["blank"]]
    put(bits, d["config"]["termination"], "high_z")
    put(bits, d["config"]["arming_switch"], "armed")
    require(set(layout.clock_select) | set(pt4_clocks) == regs, "missing register clock")
    require(not (set(layout.clock_select) & set(pt4_clocks)), "conflicting register clock")
    for name, (clock, falling) in layout.clock_routes.items():
        gclk = d["globals"][name]
        put(bits, gclk["mux"], layout.source(clock, regs))
        put(bits, gclk["invert"], "on" if falling else "off")
    if layout.gclr_pins:
        put(bits, d["globals"]["GCLR"]["invert"], "on" if layout.gclr_invert else "off")
    for gname, (pad_src, inv) in layout.goe_routes.items():
        goe = d["globals"][gname]
        put(bits, goe["mux"], pad_src)
        put(bits, goe["invert"], "on" if inv else "off")
    rows = {b: [] for b in d["blocks"]}
    active_mcs = set()
    for pin, (inv, terms) in fits.items():
        mc_name = layout.outputs[pin]
        active_mcs.add(mc_name)
        mc = d["macrocells"][mc_name]
        mode = "sync" if pin in regs else "comb"
        use_pt1_flb = mc_name in layout.foldbacks
        use_pt3 = pin in pt3_resets
        use_pt4 = pin in pt4_clocks
        use_pt5_as = pin in pt5_presets
        use_pt5_oe = pin in enables and pin not in layout.goe_select
        require(not (use_pt5_as and use_pt5_oe), f"pin {pin} cannot use PT5 for both preset and OE")
        slots = [i for i in (1, 2, 3, 4, 5)
                 if not ((i == 1 and use_pt1_flb) or (i == 3 and use_pt3)
                         or (i == 4 and use_pt4) or (i == 5 and (use_pt5_as or use_pt5_oe)))]
        require(len(terms) <= len(slots), f"pin {pin} needs too many product terms")
        oe_choice = "GND" if pin in layout.hidden else layout.goe_select.get(pin, "VCC_pt5")
        options = dict(
            pt_power="on", storage="dff",
            pt1_mux="flb" if use_pt1_flb else "sum",
            pt3_mux="ar" if use_pt3 else "sum",
            gclr_mux="GCLR" if pin in layout.gclr_pins else "GND",
            pt4_mux="clk_ce" if use_pt4 else "sum",
            pt4_func="clk" if use_pt4 else "ce",
            gclk_mux=layout.clock_select.get(pin, "GCLK1"),
            xor_invert="off" if inv else "on", o_mux=mode, fb_mux=mode,
            oe_mux=oe_choice,
            pt5_func="oe" if use_pt5_oe else "as",
            pt5_mux="as_oe" if (use_pt5_oe or use_pt5_as) else "sum",
        )
        for key, value in options.items():
            put(bits, mc[key], value)
        used_pts = dict(zip(slots, terms))
        if use_pt1_flb:
            used_pts[1] = layout.foldbacks[mc_name]
        if use_pt3 and pt3_resets[pin] is not None:
            used_pts[3] = pt3_resets[pin]
        if use_pt4 and pt4_clocks[pin] is not None:
            used_pts[4] = pt4_clocks[pin]
        if use_pt5_oe and enables[pin] is not None:
            used_pts[5] = enables[pin]
        if use_pt5_as and pt5_presets[pin] is not None:
            used_pts[5] = pt5_presets[pin]
        for i, literals in used_pts.items():
            rows[mc["block"]].append((mc["pterm_ranges"][f"PT{i}"], literals))
    # Program pure cascade donor macrocells (cas_mux="sum", oe_mux="GND").
    for donor_mc, terms in layout.cascade_donors.items():
        require(donor_mc not in active_mcs, f"cascade donor {donor_mc} is already active")
        mc = d["macrocells"][donor_mc]
        options = dict(
            pt_power="on", storage="dff", cas_mux="sum",
            pt1_mux="sum", pt2_mux="sum", pt3_mux="sum", pt4_mux="sum", pt4_func="ce",
            pt5_mux="sum", pt5_func="as", gclr_mux="GND", gclk_mux="GCLK1",
            xor_a_mux="VCC_pt2", xor_b_mux="VCC_pt12", xor_invert="on",
            o_mux="comb", fb_mux="comb", oe_mux="GND", d_mux="comb",
        )
        for key, value in options.items():
            put(bits, mc[key], value)
        for i, literals in enumerate(terms, 1):
            rows[mc["block"]].append((mc["pterm_ranges"][f"PT{i}"], literals))
    # Program foldback-only macrocells (pt1_mux="flb", oe_mux="GND", not in fits).
    for flb_mc, literals in layout.foldbacks.items():
        if flb_mc in active_mcs:
            continue
        mc = d["macrocells"][flb_mc]
        options = dict(
            pt_power="on", storage="dff", cas_mux="GND",
            pt1_mux="flb", pt2_mux="sum", pt3_mux="sum", pt4_mux="sum", pt4_func="ce",
            pt5_mux="sum", pt5_func="as", gclr_mux="GND", gclk_mux="GCLK1",
            xor_a_mux="sum", xor_b_mux="VCC_pt12", xor_invert="on",
            o_mux="comb", fb_mux="comb", oe_mux="GND", d_mux="comb",
        )
        for key, value in options.items():
            put(bits, mc[key], value)
        rows[mc["block"]].append((mc["pterm_ranges"]["PT1"], literals))

    usage = {}
    for block, products in rows.items():
        sources = {layout.source(abs(n), regs) for _, term in products for n in term if isinstance(n, int)}
        switches = route(d, block, sources, sw_adj=sw_by_src[block])
        usage[block] = len(switches)
        lines = {src: s for s, src in switches.items()}
        for s, src in switches.items():
            put(bits, d["switches"][s]["mux"], src)
        pts_map = d["blocks"][block]["pterm_points"]
        for (start, end), literals in products:
            bits[start:end] = [1] * (end - start)
            for lit in literals:
                if isinstance(lit, str):
                    require(lit.startswith("FLB:"), f"invalid foldback literal {lit}")
                    bits[start + pts_map[lit[4:] + "_FLB"]] = 0
                else:
                    net = lines[layout.source(abs(lit), regs)] + ("_P" if lit > 0 else "_N")
                    bits[start + pts_map[net]] = 0
    return bits, usage


def _eval_atf_row(row, cols, wires, nets, flb_vals, full, name):
    if not any(row):
        return 0
    value = full
    for idx, line, pol in cols:
        if not row[idx]:
            if pol == "FLB":
                require(line in flb_vals, f"{name}: disconnected foldback {line}")
                value &= flb_vals[line]
            else:
                src = wires.get(line)
                require(src in nets and pol in ("P", "N"), f"{name}: disconnected literal")
                value &= nets[src] ^ (full if pol == "N" else 0)
    return value


def verify(layout, bits, truth, regs, signals, full, enables,
           resets=None, presets=None, pt4_clock_masks=None):
    """Decode muxes, physical rows, controls, cascades, foldbacks and pad drivers."""
    resets = resets or {}
    presets = presets or {}
    pt4_clock_masks = pt4_clock_masks or {}
    d = layout.db
    _, pt_cols = _block_tables(layout.die_key)
    for key, value in dict(arming_switch="armed", read_protection="off", termination="high_z",
                           jtag_pin_func="jtag", pd1_pin_func="user", pd2_pin_func="user").items():
        require(get(bits, d["config"][key]) == value, f"wrong device option {key}")
    nets = {layout.source(p, regs): value for p, value in signals.items()}
    for name, (clock, falling) in layout.clock_routes.items():
        gclk = d["globals"][name]
        require(get(bits, gclk["invert"]) == ("on" if falling else "off") and
                get(bits, gclk["mux"]) == layout.pads[clock] + "_PAD", "wrong clock")
    gclr_val = None
    if layout.clr_pin is not None and layout.pads[layout.clr_pin] + "_PAD" in nets:
        gclr_inv = get(bits, d["globals"]["GCLR"]["invert"])
        require(gclr_inv in ("on", "off"), "invalid GCLR invert")
        gclr_val = nets[layout.pads[layout.clr_pin] + "_PAD"] ^ (full if gclr_inv == "on" else 0)
    goe_vals = {}
    for gname in layout.goe_routes:
        goe = d["globals"][gname]
        gsrc = get(bits, goe["mux"])
        ginv = get(bits, goe["invert"])
        require(gsrc in nets and ginv in ("on", "off"), f"wrong {gname}")
        goe_vals[gname] = nets[gsrc] ^ (full if ginv == "on" else 0)
    wires = {k: get(bits, v["mux"]) for k, v in d["switches"].items()}
    require(None not in wires.values(), "illegal interconnect mux selection")
    assigned = {layout.outputs[p]: p for p in truth}
    helpers = layout.hidden - regs
    require(set(layout.helper_order) == helpers, "incomplete intermediate logic")
    for pin in helpers:
        nets.pop(layout.source(pin, regs))

    # Evaluate foldbacks (pt1_mux == "flb") and cascade chains (cas_mux == "sum") per block.
    # Evaluate helpers first so their FB nets are populated before dependent macrocells.
    flb_vals = {}
    cas_vals = {}

    def eval_block_flbs_and_cascades():
        for bname, binfo in d["blocks"].items():
            cols = pt_cols[bname]
            ordered = sorted(binfo["macrocells"], key=lambda m: int(m[2:]))
            for name in ordered:
                mc = d["macrocells"][name]
                if get(bits, mc["pt_power"]) == "on" and get(bits, mc["pt1_mux"]) == "flb":
                    if name not in flb_vals:
                        start, end = mc["pterm_ranges"]["PT1"]
                        try:
                            pt1_v = _eval_atf_row(bits[start:end], cols, wires, nets, {}, full, name)
                            flb_vals[name] = full ^ pt1_v
                        except ValueError:
                            pass
            prev_cas = 0
            for name in ordered:
                mc = d["macrocells"][name]
                if get(bits, mc["pt_power"]) == "on" and get(bits, mc["cas_mux"]) == "sum":
                    require(name in layout.cascade_donors, f"unexpected cascade at {name}")
                    require(get(bits, mc["oe_mux"]) == "GND", f"cascade donor {name} drives pad")
                    val = prev_cas
                    for pt, (start, end) in mc["pterm_ranges"].items():
                        val |= _eval_atf_row(bits[start:end], cols, wires, nets, flb_vals, full, name)
                    cas_vals[name] = val
                    prev_cas = val
                else:
                    if prev_cas:
                        cas_vals[name] = prev_cas
                    prev_cas = 0

    eval_block_flbs_and_cascades()
    order = [layout.outputs[p] for p in layout.helper_order]
    for name in order + [n for n in d["macrocells"] if n not in order]:
        mc = d["macrocells"][name]

        def read(key):
            return get(bits, mc[key])

        if name not in assigned:
            if name in layout.cascade_donors or name in layout.foldbacks:
                require(read("pt_power") == "on" and read("oe_mux") == "GND",
                        f"unexpected driver on donor {name}")
                continue
            require(read("pt_power") == "off" and ("oe_mux" not in mc or read("oe_mux") == "GND"),
                    f"unexpected driver at {name}")
            continue
        pin = assigned[name]
        mode = "sync" if pin in regs else "comb"
        expected_oe_mux = "GND" if pin in layout.hidden else layout.goe_select.get(pin, "VCC_pt5")
        expected_pt1_mux = "flb" if name in layout.foldbacks else "sum"
        for k, v in dict(pt1_mux=expected_pt1_mux, pt2_mux="sum", cas_mux="GND",
                         xor_a_mux="sum", xor_b_mux="VCC_pt12", pt_power="on",
                         o_mux=mode, fb_mux=mode, output_driver="push_pull",
                         oe_mux=expected_oe_mux, storage="dff", d_mux="comb").items():
            require(read(k) == v, f"{name}: unexpected {k}")
        cols = pt_cols[mc["block"]]
        products = {}
        for pt, (start, end) in mc["pterm_ranges"].items():
            if pt == "PT1" and expected_pt1_mux == "flb":
                continue
            products[pt] = _eval_atf_row(bits[start:end], cols, wires, nets, flb_vals, full, name)
        # Async reset: PT3 and/or GCLR.
        ar_val = 0
        if read("pt3_mux") == "ar":
            ar_val |= products.pop("PT3")
        else:
            require(read("pt3_mux") == "sum", f"{name}: unexpected pt3_mux")
        if read("gclr_mux") == "GCLR":
            require(gclr_val is not None, f"{name}: GCLR without CLR pad")
            ar_val |= gclr_val
        else:
            require(read("gclr_mux") == "GND", f"{name}: unexpected gclr_mux")
        require(ar_val == resets.get(pin, 0), f"pin {pin} reset mismatch")
        # Clock: PT4 clk or global GCLK.
        if read("pt4_mux") == "clk_ce":
            require(read("pt4_func") == "clk" and pin in pt4_clock_masks, f"{name}: unexpected pt4 clock")
            require(products.pop("PT4") == pt4_clock_masks[pin], f"pin {pin} PT4 clock mismatch")
        else:
            require(read("pt4_mux") == "sum" and read("pt4_func") == "ce" and pin not in pt4_clock_masks,
                    f"{name}: unexpected pt4_mux/pt4_func")
            require(read("gclk_mux") == layout.clock_select.get(pin, "GCLK1"), f"{name}: unexpected gclk_mux")
        # PT5: OE, async preset, or sum.
        as_val = 0
        if read("pt5_mux") == "as_oe":
            if read("pt5_func") == "oe":
                require(expected_oe_mux == "VCC_pt5", f"{name}: unexpected oe_mux for PT5 OE")
                enable = products.pop("PT5")
            else:
                require(read("pt5_func") == "as", f"{name}: unexpected pt5_func")
                as_val = products.pop("PT5")
                enable = 0 if expected_oe_mux == "GND" else (full if expected_oe_mux == "VCC_pt5" else goe_vals[expected_oe_mux])
        else:
            require(read("pt5_func") == "as", "unexpected enable mux")
            enable = 0 if expected_oe_mux == "GND" else (full if expected_oe_mux == "VCC_pt5" else goe_vals[expected_oe_mux])
        require(as_val == presets.get(pin, 0), f"pin {pin} preset mismatch")
        if pin not in layout.hidden:
            require(enable == enables.get(pin, full), f"pin {pin} enable mismatch")
        value = cas_vals.get(name, 0)
        for v in products.values():
            value |= v
        # The second XOR input is tied high in five-term sum mode.
        if read("xor_invert") == "off":
            value ^= full
        require(value == truth[pin], f"pin {pin} data mismatch")
        if pin in helpers:
            nets[layout.source(pin, regs)] = value
            eval_block_flbs_and_cascades()


def _verify_per_output(layout, bits, per_out, regs):
    """Verify every active macrocell against its own local truth table (>22 total variables)."""
    d = layout.db
    _, pt_cols = _block_tables(layout.die_key)
    for key, value in dict(arming_switch="armed", read_protection="off", termination="high_z",
                           jtag_pin_func="jtag", pd1_pin_func="user", pd2_pin_func="user").items():
        require(get(bits, d["config"][key]) == value, f"wrong device option {key}")
    wires = {k: get(bits, v["mux"]) for k, v in d["switches"].items()}
    require(None not in wires.values(), "illegal interconnect mux selection")
    for name, (clock, falling) in layout.clock_routes.items():
        gclk = d["globals"][name]
        require(get(bits, gclk["invert"]) == ("on" if falling else "off") and
                get(bits, gclk["mux"]) == layout.pads[clock] + "_PAD", "wrong clock")
    assigned = {layout.outputs[p]: p for p in per_out}
    for name, mc in d["macrocells"].items():
        def read(key):
            return get(bits, mc[key])
        if name not in assigned:
            if name in layout.cascade_donors or name in layout.foldbacks:
                require(read("pt_power") == "on" and read("oe_mux") == "GND",
                        f"unexpected driver on donor {name}")
                continue
            require(read("pt_power") == "off" and ("oe_mux" not in mc or read("oe_mux") == "GND"),
                    f"unexpected driver at {name}")
            continue
        pin = assigned[name]
        t_val, loc_sigs, loc_full, loc_oe, loc_ar, loc_as, loc_ck, loc_helpers = per_out[pin]
        nets = {layout.source(p, regs): v for p, v in loc_sigs.items()}
        cols = pt_cols[mc["block"]]
        # Evaluate any helper macrocells belonging to this output cone first.
        for hpin in loc_helpers:
            hname = layout.outputs[hpin]
            hmc = d["macrocells"][hname]
            hcols = pt_cols[hmc["block"]]
            hval = 0
            for pt, (start, end) in hmc["pterm_ranges"].items():
                if pt == "PT1" and get(bits, hmc["pt1_mux"]) == "flb":
                    continue
                hval |= _eval_atf_row(bits[start:end], hcols, wires, nets, {}, loc_full, hname)
            if get(bits, hmc["xor_invert"]) == "off":
                hval ^= loc_full
            nets[layout.source(hpin, regs)] = hval
        # Evaluate block-local foldbacks and cascades needed by this macrocell.
        flb_vals = {}
        for fmc_name in d["blocks"][mc["block"]]["macrocells"]:
            fmc = d["macrocells"][fmc_name]
            if get(bits, fmc["pt_power"]) == "on" and get(bits, fmc["pt1_mux"]) == "flb":
                start, end = fmc["pterm_ranges"]["PT1"]
                try:
                    flb_vals[fmc_name] = loc_full ^ _eval_atf_row(bits[start:end], cols, wires, nets, {}, loc_full, fmc_name)
                except ValueError:
                    pass
        cas_in = 0
        for dmc_name in layout.cascade_targets.get(pin, ()):
            dmc = d["macrocells"][dmc_name]
            require(get(bits, dmc["cas_mux"]) == "sum" and get(bits, dmc["oe_mux"]) == "GND",
                    f"cascade donor {dmc_name} mismatch")
            for pt, (start, end) in dmc["pterm_ranges"].items():
                cas_in |= _eval_atf_row(bits[start:end], cols, wires, nets, flb_vals, loc_full, dmc_name)
        mode = "sync" if pin in regs else "comb"
        expected_oe_mux = "GND" if pin in layout.hidden else layout.goe_select.get(pin, "VCC_pt5")
        expected_pt1_mux = "flb" if name in layout.foldbacks else "sum"
        for k, v in dict(pt1_mux=expected_pt1_mux, pt2_mux="sum", cas_mux="GND",
                         xor_a_mux="sum", xor_b_mux="VCC_pt12", pt_power="on",
                         o_mux=mode, fb_mux=mode, output_driver="push_pull",
                         oe_mux=expected_oe_mux, storage="dff", d_mux="comb").items():
            require(read(k) == v, f"{name}: unexpected {k}")
        products = {}
        for pt, (start, end) in mc["pterm_ranges"].items():
            if pt == "PT1" and expected_pt1_mux == "flb":
                continue
            products[pt] = _eval_atf_row(bits[start:end], cols, wires, nets, flb_vals, loc_full, name)
        ar_val = 0
        if read("pt3_mux") == "ar":
            ar_val |= products.pop("PT3")
        if read("gclr_mux") == "GCLR":
            gclr_inv = get(bits, d["globals"]["GCLR"]["invert"])
            ar_val |= nets[layout.pads[layout.clr_pin] + "_PAD"] ^ (loc_full if gclr_inv == "on" else 0)
        require(ar_val == loc_ar, f"pin {pin} reset mismatch")
        if read("pt4_mux") == "clk_ce":
            require(products.pop("PT4") == loc_ck, f"pin {pin} PT4 clock mismatch")
        else:
            require(read("gclk_mux") == layout.clock_select.get(pin, "GCLK1"), f"{name}: unexpected gclk_mux")
        as_val = 0
        if read("pt5_mux") == "as_oe":
            if read("pt5_func") == "oe":
                enable = products.pop("PT5")
            else:
                as_val = products.pop("PT5")
                if expected_oe_mux in layout.goe_routes:
                    goe = d["globals"][expected_oe_mux]
                    gsrc, ginv = get(bits, goe["mux"]), get(bits, goe["invert"])
                    enable = nets[gsrc] ^ (loc_full if ginv == "on" else 0)
                else:
                    enable = 0 if expected_oe_mux == "GND" else loc_full
        else:
            if expected_oe_mux in layout.goe_routes:
                goe = d["globals"][expected_oe_mux]
                gsrc, ginv = get(bits, goe["mux"]), get(bits, goe["invert"])
                enable = nets[gsrc] ^ (loc_full if ginv == "on" else 0)
            else:
                enable = 0 if expected_oe_mux == "GND" else loc_full
        require(as_val == loc_as, f"pin {pin} preset mismatch")
        if pin not in layout.hidden:
            require(enable == (loc_oe if loc_oe is not None else loc_full), f"pin {pin} enable mismatch")
        value = cas_in
        for v in products.values():
            value |= v
        if read("xor_invert") == "off":
            value ^= loc_full
        require(value == t_val, f"pin {pin} data mismatch")


def _atf_timing(layout, part, fits, regs, oe, bits, pt3_resets, pt4_clocks, pt5_presets):
    import open_spld_timing
    _, spec = open_spld_timing.lookup_part(part)
    tsexp = spec["tsexp_ns"] if spec else 0.0
    tpexp = spec["tpexp_ns"] if spec else 0.0

    def pins(*terms):
        """Source pins of product terms, looking through the foldback of a neighbour cell."""
        found, folded = set(), False
        for lit in (lit for t in terms for lit in t or ()):
            if isinstance(lit, int):
                found.add(abs(lit))
            elif lit.startswith("FLB:"):
                folded = True
                found |= pins(layout.foldbacks.get(lit[4:], ()))[0]
        return found, folded

    fanin, extra = {}, {}
    for pin, (_, terms) in fits.items():
        donors = layout.cascade_targets.get(pin, ())
        fanin[pin], folded = pins(*terms, *(t for d in donors for t in layout.cascade_donors.get(d, ())))
        extra[pin] = len(donors) * tpexp + (tsexp if folded else 0.0)
    enables = {pin: pins(term)[0] for pin, term in oe.items()}
    # Global enable and clear pads. The product-term route of the timing model is slower, so it bounds them.
    enables |= {pin: {"GOE"} for pin in layout.goe_select if pin not in enables}
    resets = {pin: {"GCLR"} for pin in layout.gclr_pins}
    for terms in (pt3_resets, pt5_presets):
        for pin, term in terms.items():
            resets[pin] = resets.get(pin, set()) | pins(term)[0]
    outputs = set(fits) - layout.hidden
    slew = [layout.db["macrocells"][layout.outputs[pin]]["slew_rate"] for pin in outputs]
    return open_spld_timing.estimate_timing(
        part, fanin, regs, outputs, extra_delay_by_node=extra, enable_fanin=enables, reset_fanin=resets,
        clock_fanin={pin: pins(term)[0] for pin, term in pt4_clocks.items()},
        pad_feedback=outputs - set(regs),
        slow_slew=any([bits[f] for f in opt["fuses"]] != [opt["values"]["fast"]] for opt in slew))


def _build_per_output(layout, part, pins, inputs, outputs, drivers, regs, oe_bits, regpins, sources):
    """Per-output cone evaluation for designs with >22 total variables."""
    reg_pins = set(regpins.values())
    used = set(pins.values()) | (layout.hidden & reg_pins)
    # Assign global clocks first (same priority as single-table path).
    gclk_candidates = {}
    pt4_clock_roots = {}
    all_clk_pins = set()
    for bit, info in regs.items():
        pin = regpins[bit]
        cpin, falling = _resolve_pin_polarity(info["C"], inputs, drivers, info["falling"])
        if cpin is not None and cpin in layout.clocks:
            gclk_candidates[pin] = (cpin, falling)
            all_clk_pins.add(cpin)
        else:
            pt4_clock_roots[pin] = (info["C"], info["falling"])
            if cpin is not None:
                all_clk_pins.add(cpin)
    counts = {}
    for pair in gclk_candidates.values():
        counts[pair] = counts.get(pair, 0) + 1
    chosen_global = sorted(sorted(counts, key=lambda p: (-counts[p], p))[:3])
    gclk_assign = {}
    for pin, pair in gclk_candidates.items():
        if pair in chosen_global:
            gclk_assign[pin] = pair
        else:
            cpin, falling = pair
            src_bit = next(b for b, p in inputs.items() if p == cpin)
            pt4_clock_roots[pin] = (src_bit, falling)
    if gclk_assign:
        layout.assign_clocks(gclk_assign)
    layout.clock = next(iter(all_clk_pins)) if len(all_clk_pins) == 1 and not pt4_clock_roots else None

    # Check GCLR eligibility across registers.
    if layout.clr_pin is not None:
        clr_pos, clr_neg = [], []
        for bit, info in regs.items():
            if info["ar"] is not None:
                apin, ainv = _resolve_pin_polarity(info["ar"], inputs, drivers, info["ar_inv"])
                if apin == layout.clr_pin:
                    (clr_neg if ainv else clr_pos).append(regpins[bit])
        if clr_pos or clr_neg:
            if len(clr_neg) > len(clr_pos):
                layout.gclr_invert = True
                layout.gclr_pins = set(clr_neg)
            else:
                layout.gclr_invert = False
                layout.gclr_pins = set(clr_pos)

    fits = {}
    pt3_resets, pt4_clocks, pt5_presets, oe = {}, {}, {}, {}
    per_out = {}
    bit_by_pin = {p: b for p, b in outputs.items()}
    for pin in sorted(outputs):
        bit = bit_by_pin[pin]
        is_reg = regpins.get(bit) == pin
        d_root = regs[bit]["D"] if is_reg else bit
        roots = [d_root]
        if pin in oe_bits:
            roots.append(oe_bits[pin])
        if is_reg:
            info = regs[bit]
            if info["ar"] is not None:
                roots.append(info["ar"])
            if info["as_"] is not None:
                roots.append(info["as_"])
            if pin in pt4_clock_roots:
                roots.append(pt4_clock_roots[pin][0])
        leaves = gal._collect_cone_leaves(roots, sources, drivers, pin)
        local_sources = {b: sources[b] for b in leaves}
        ev, loc_sigs, loc_full = gal.gate_evaluator(local_sources, drivers)
        t_val = ev(d_root)
        loc_oe = ev(oe_bits[pin]) if pin in oe_bits else None
        loc_ar = 0
        loc_as = 0
        loc_ck = 0
        loc_helpers = []
        if is_reg:
            info = regs[bit]
            if info["ar"] is not None:
                loc_ar = ev(info["ar"]) ^ (loc_full if info["ar_inv"] else 0)
                require(loc_ar != loc_full, "register is held in asynchronous reset")
            if info["as_"] is not None:
                loc_as = ev(info["as_"]) ^ (loc_full if info["as_inv"] else 0)
                require(loc_as != loc_full, "register is held in asynchronous preset")
            if pin in pt4_clock_roots:
                cbit, cfall = pt4_clock_roots[pin]
                loc_ck = ev(cbit) ^ (loc_full if cfall else 0)
                require(loc_ck not in (0, loc_full), "register clock is constant")
        ev.cache_clear()
        fits[pin] = gal.cover(t_val, list(loc_sigs), loc_full)

        def loc_single_or_helper(mask):
            try:
                return gal.enable_term(mask, loc_sigs, loc_full)
            except ValueError:
                helper = layout.reserve_register(used)
                fits[helper] = gal.cover(mask, list(loc_sigs), loc_full)
                loc_sigs[helper] = mask
                loc_helpers.append(helper)
                layout.helper_order.append(helper)
                return (helper,)

        if loc_ar and pin not in layout.gclr_pins:
            pt3_resets[pin] = loc_single_or_helper(loc_ar)
        if loc_ck:
            pt4_clocks[pin] = loc_single_or_helper(loc_ck)
        if loc_as:
            pt5_presets[pin] = loc_single_or_helper(loc_as)
        if loc_oe is not None:
            if pin in pt5_presets:
                require(assign_goe(layout, pin, loc_oe, loc_sigs, loc_full),
                        f"pin {pin} needs PT5 for both async preset and output enable")
            else:
                oe[pin] = loc_single_or_helper(loc_oe)
        per_out[pin] = [t_val, loc_sigs, loc_full, loc_oe, loc_ar, loc_as, loc_ck, loc_helpers]

    pack_local(layout, fits, oe, reg_pins, pt3_resets=pt3_resets, pt4_clocks=pt4_clocks, pt5_presets=pt5_presets)
    # Any remaining wide macrocell expands into helper macrocells using its local truth table.
    for pin in sorted(per_out):
        inv, terms = fits[pin]
        budget = _mc_budget(layout, pin, oe, pt3_resets, pt4_clocks, pt5_presets)
        if len(terms) <= budget:
            continue
        t_val, loc_sigs, loc_full, _, _, _, _, loc_helpers = per_out[pin]
        pending = list(terms)
        while len(pending) > budget:
            helper = layout.reserve_register(used)
            while layout.outputs[helper] in layout.cascade_donors or layout.outputs[helper] in layout.foldbacks:
                used.add(helper)
                layout.hidden.discard(helper)
                helper = layout.reserve_register(used)
            group = pending[:5]
            fits[helper] = False, tuple(group)
            val = 0
            for literals in group:
                prod = loc_full
                for lit in literals:
                    prod &= loc_sigs[abs(lit)] ^ (loc_full if lit < 0 else 0)
                val |= prod
            loc_sigs[helper] = val
            loc_helpers.append(helper)
            layout.helper_order.append(helper)
            pending = pending[5:] + [(helper,)]
        fits[pin] = inv, tuple(pending)

    bits, usage = encode(layout, fits, reg_pins, oe,
                         pt3_resets=pt3_resets, pt4_clocks=pt4_clocks, pt5_presets=pt5_presets)
    header = f"JEDEC file for: {layout.name[:9]}\nLogicRook {part} {layout.package}\n"
    raw = gal.jedec(layout, part, bits, header=header)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")
    # Include helper pins in per_out as verified nodes (verified inside each cone, skip top-level check for helpers).
    for hpin in layout.hidden - reg_pins:
        per_out.pop(hpin, None)
    _verify_per_output(layout, decoded, per_out, reg_pins)
    combinations = sum(entry[2].bit_length() for entry in per_out.values())
    est_mhz, timing = _atf_timing(layout, part, fits, reg_pins, oe, decoded, pt3_resets, pt4_clocks, pt5_presets)
    report = dict(part=part, package=layout.package, pins=pins, registers=sorted(reg_pins),
                  buried_registers=sorted(layout.hidden & reg_pins), helpers=sorted(layout.hidden - reg_pins),
                  clock=layout.clock, clocks=layout.clock_routes, register_clocks=layout.clock_select,
                  pt4_clocks=pt4_clocks, gclr=sorted(layout.gclr_pins), gclr_invert=layout.gclr_invert,
                  async_resets=pt3_resets, async_presets=pt5_presets,
                  output_enables=oe, global_output_enables=layout.goe_select, block_inputs=usage,
                  fuses=len(bits), combinations=combinations, truth_tables=len(per_out),
                  sha256=hashlib.sha256(raw).hexdigest(),
                  terms={pin: len(t) for pin, (_, t) in fits.items()}, timing=timing, status="unverified")
    if est_mhz is not None:
        report["estimated_mhz"] = est_mhz
    if layout.cascade_donors:
        report["cascade_donors"] = sorted(layout.cascade_donors)
    if layout.foldbacks:
        report["foldbacks"] = sorted(layout.foldbacks)
    if layout.reg_init:
        report["register_init"] = dict(sorted(layout.reg_init.items()))
    return report, raw


def build(args):
    part = args.device.upper()
    layout = Layout(part)
    pins = gal.read_pins(args.pcf.read_text(encoding="utf-8-sig"))
    module = gal.synthesize(args)
    inputs, outputs, drivers, regs, oe_bits, regpins, sources = _parse_atf_netlist(module, pins, layout)
    if len(set(sources.values())) > 22:
        report, raw = _build_per_output(layout, part, pins, inputs, outputs, drivers, regs, oe_bits, regpins, sources)
        (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
        (args.out / "design.jed").write_bytes(raw)
        return report
    # Reset buried reservations made during _parse_atf_netlist before calling mapped() on the <=22 path.
    layout.hidden.clear()
    truth, regs, signals, full, enables, resets, presets, pt4_clock_masks = mapped(
        module, pins, layout
    )
    fits = {p: gal.cover(t, list(signals), full) for p, t in truth.items()}
    used = set(pins.values())
    # Assign GCLR when registers reset from the dedicated CLR pad (R) with one polarity.
    if layout.clr_pin is not None and layout.clr_pin in signals:
        clr_sig = signals[layout.clr_pin]
        clr_pos = [p for p, m in resets.items() if m == clr_sig]
        clr_neg = [p for p, m in resets.items() if m == (clr_sig ^ full)]
        if clr_pos or clr_neg:
            if len(clr_neg) > len(clr_pos):
                layout.gclr_invert = True
                layout.gclr_pins = set(clr_neg)
            else:
                layout.gclr_invert = False
                layout.gclr_pins = set(clr_pos)
    pt3_resets = {}
    for pin, mask in resets.items():
        if pin in layout.gclr_pins:
            continue
        pt3_resets[pin] = single_or_helper(mask, layout, truth, signals, full, fits, used)
    pt4_clocks = {}
    for pin, mask in pt4_clock_masks.items():
        pt4_clocks[pin] = single_or_helper(mask, layout, truth, signals, full, fits, used)
    pt5_presets = {}
    for pin, mask in presets.items():
        pt5_presets[pin] = single_or_helper(mask, layout, truth, signals, full, fits, used)
    oe = {}
    for pin, mask in enables.items():
        if pin in pt5_presets:
            require(assign_goe(layout, pin, mask, signals, full),
                    f"pin {pin} needs PT5 for both async preset and output enable")
            continue
        oe[pin] = single_or_helper(mask, layout, truth, signals, full, fits, used)
    for pin in layout.hidden - regs:
        signals[pin] = truth[pin]
    pack_local(layout, fits, oe, regs, pt3_resets=pt3_resets, pt4_clocks=pt4_clocks, pt5_presets=pt5_presets)
    expand(layout, truth, signals, full, fits, oe, used, regs,
           pt3_resets=pt3_resets, pt4_clocks=pt4_clocks, pt5_presets=pt5_presets)
    (fits, regs, oe, pt3_resets, pt4_clocks, pt5_presets,
     truth, signals, resets, presets, pt4_clock_masks) = rebalance_hidden(
        layout, fits, regs, oe, pt3_resets, pt4_clocks, pt5_presets,
        truth, signals, used, resets, presets, pt4_clock_masks
    )
    bits, usage = encode(layout, fits, regs, oe,
                         pt3_resets=pt3_resets, pt4_clocks=pt4_clocks, pt5_presets=pt5_presets)
    header = f"JEDEC file for: {layout.name[:9]}\nLogicRook {part} {layout.package}\n"
    raw = gal.jedec(layout, part, bits, header=header)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")
    verify(layout, decoded, truth, regs, signals, full, enables,
           resets=resets, presets=presets, pt4_clock_masks=pt4_clock_masks)
    est_mhz, timing = _atf_timing(layout, part, fits, regs, oe, decoded, pt3_resets, pt4_clocks, pt5_presets)
    report = dict(part=part, package=layout.package, pins=pins, registers=sorted(regs),
                  buried_registers=sorted(layout.hidden & regs), helpers=sorted(layout.hidden - regs),
                  clock=layout.clock, clocks=layout.clock_routes, register_clocks=layout.clock_select,
                  pt4_clocks=pt4_clocks, gclr=sorted(layout.gclr_pins), gclr_invert=layout.gclr_invert,
                  async_resets=pt3_resets, async_presets=pt5_presets,
                  output_enables=oe, global_output_enables=layout.goe_select, block_inputs=usage,
                  fuses=len(bits), combinations=full.bit_length(), sha256=hashlib.sha256(raw).hexdigest(),
                  terms={pin: len(t) for pin, (_, t) in fits.items()}, timing=timing, status="unverified")
    if est_mhz is not None:
        report["estimated_mhz"] = est_mhz
    if layout.cascade_donors:
        report["cascade_donors"] = sorted(layout.cascade_donors)
    if layout.foldbacks:
        report["foldbacks"] = sorted(layout.foldbacks)
    if layout.reg_init:
        report["register_init"] = dict(sorted(layout.reg_init.items()))
    (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "design.jed").write_bytes(raw)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--pcf", type=Path, required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--yosys", required=True)
    parser.add_argument("--out", type=Path, required=True)
    try:
        print(json.dumps(build(parser.parse_args())))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"ATF15xx: {exc}")
