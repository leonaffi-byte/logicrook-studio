#!/usr/bin/env python3
"""Verilog to GAL-mode JEDEC. Python standard library and Yosys only."""
import argparse
import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

CATALOG = Path(__file__).resolve().parents[1] / "lib/open_gal.tsv"
ID = r"[a-zA-Z_][a-zA-Z0-9_]*"

ASYNC_DFF_TYPES = {
    "$_DFF_PP0_": (False, False, 0),
    "$_DFF_PN0_": (False, True, 0),
    "$_DFF_PP1_": (False, False, 1),
    "$_DFF_PN1_": (False, True, 1),
    "$_DFF_NP0_": (True, False, 0),
    "$_DFF_NN0_": (True, True, 0),
    "$_DFF_NP1_": (True, False, 1),
    "$_DFF_NN1_": (True, True, 1),
}

LAYOUT_SPECS = {
    "GAL16V8": dict(
        pins=20, width=32, rows=64, count=2194,
        outputs=[19, 18, 17, 16, 15, 14, 13, 12],
        inputs={2, 3, 4, 5, 6, 7, 8, 9},
        oe_pin=11, gnd=10, vcc=20, ues=True,
        lengths=[8] * 8,
    ),
    "GAL20V8": dict(
        pins=24, width=40, rows=64, count=2706,
        outputs=[22, 21, 20, 19, 18, 17, 16, 15],
        inputs={2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 14, 23},
        oe_pin=13, gnd=12, vcc=24, ues=True,
        lengths=[8] * 8,
    ),
    "GAL16VP8": dict(
        pins=20, width=32, rows=64, count=2202,
        outputs=[19, 18, 17, 16, 14, 13, 12, 11],
        inputs={2, 3, 4, 6, 7, 8, 9, 20},
        oe_pin=10, gnd=15, vcc=5, ues=True,
        lengths=[8] * 8,
    ),
    "GAL20VP8": dict(
        pins=24, width=40, rows=64, count=2714,
        outputs=[22, 21, 20, 19, 17, 16, 15, 14],
        inputs={2, 3, 4, 5, 7, 8, 9, 10, 11, 13, 23, 24},
        oe_pin=12, gnd=18, vcc=6, ues=True,
        lengths=[8] * 8,
    ),
    "GAL22V10": dict(
        pins=24, width=44, rows=132, count=5892,
        outputs=[23, 22, 21, 20, 19, 18, 17, 16, 15, 14],
        inputs={1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13},
        oe_pin=None, gnd=12, vcc=24, ues=True,
        lengths=[9, 11, 13, 15, 17, 17, 15, 13, 11, 9],
    ),
    "PALCE22V10": dict(
        pins=24, width=44, rows=132, count=5828,
        outputs=[23, 22, 21, 20, 19, 18, 17, 16, 15, 14],
        inputs={1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13},
        oe_pin=None, gnd=12, vcc=24, ues=False,
        lengths=[9, 11, 13, 15, 17, 17, 15, 13, 11, 9],
    ),
    "GAL18V10": dict(
        pins=20, width=36, rows=96, count=3540,
        outputs=[19, 18, 17, 16, 15, 14, 13, 12, 11, 9],
        inputs={1, 2, 3, 4, 5, 6, 7, 8},
        oe_pin=None, gnd=10, vcc=20, ues=True,
        lengths=[9, 9, 9, 9, 11, 11, 9, 9, 9, 9],
    ),
    "GAL26CV12": dict(
        pins=28, width=52, rows=122, count=6432,
        outputs=[27, 26, 25, 24, 23, 22, 20, 19, 18, 17, 16, 15],
        inputs={1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 28},
        oe_pin=None, gnd=21, vcc=7, ues=True,
        lengths=[9, 9, 9, 9, 11, 13, 13, 11, 9, 9, 9, 9],
    ),
    "GAL20RA10": dict(
        pins=24, width=40, rows=80, count=3274,
        outputs=[23, 22, 21, 20, 19, 18, 17, 16, 15, 14],
        inputs={2, 3, 4, 5, 6, 7, 8, 9, 10, 11},
        oe_pin=13, gnd=12, vcc=24, ues=True,
        lengths=[8] * 10,
    ),
    "GAL20XV10": dict(
        pins=24, width=40, rows=40, count=1671,
        outputs=[23, 22, 21, 20, 19, 18, 17, 16, 15, 14],
        inputs={2, 3, 4, 5, 6, 7, 8, 9, 10, 11},
        oe_pin=13, gnd=12, vcc=24, ues=True,
        lengths=[4] * 10,
    ),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


@lru_cache(None)
def _parts_cached(with_package):
    with CATALOG.open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if with_package:
        return tuple(
            (
                r["part"].upper(),
                (
                    r["layout"],
                    r.get("package") or (
                        "DIP20" if r["layout"] in ("GAL16V8", "GAL16VP8", "GAL18V10")
                        else "DIP28" if r["layout"] == "GAL26CV12" else "DIP24"
                    ),
                ),
            )
            for r in rows
        )
    return tuple((r["part"].upper(), r["layout"]) for r in rows)


def parts(with_package=False):
    return dict(_parts_cached(bool(with_package)))


class Layout:
    """Package pin numbers are one-based, matrix columns and rows zero-based."""
    pad_feedback = True

    def __init__(self, layout):
        require(layout in LAYOUT_SPECS, f"unsupported layout {layout}")
        spec = LAYOUT_SPECS[layout]
        self.name = layout
        self.ra = layout == "GAL20RA10"
        self.vp8 = layout in ("GAL16VP8", "GAL20VP8")
        self.v8 = layout in ("GAL16V8", "GAL20V8", "GAL16VP8", "GAL20VP8")
        self.v10 = layout in ("GAL22V10", "PALCE22V10", "GAL18V10", "GAL26CV12")
        self.xv10 = layout == "GAL20XV10"
        self.small = layout in ("GAL16V8", "GAL16VP8")
        self.has_ues = spec["ues"]
        self.pins = spec["pins"]
        self.width = spec["width"]
        self.rows = spec["rows"]
        self.count = spec["count"]
        self.outputs = list(spec["outputs"])
        self.inputs = set(spec["inputs"])
        self.oe_pin = spec["oe_pin"]
        self.gnd_pin = spec["gnd"]
        self.vcc_pin = spec["vcc"]
        self.lengths = list(spec["lengths"])
        self.supports_async_reset = self.v10 or self.ra
        # Datasheet power-up reset: internal Q clears to 0. On 22V10-family
        # S0 polarity chooses output pin power-up 0 or 1; on V8/VP8/20RA10/20XV10
        # the inverting output buffer makes registered pins power up HIGH (1).
        self.powerup_pin_state = "polarity" if self.v10 else 1
        self.simple_mode = False
        self.xv10_input_mode = False
        self.xv10_xor_pins = set()
        self.reg_init = {}
        self.clock = None
        self.async_ctrl = {}
        self.ra_clocks = {}
        if self.ra:
            # GAL20RA10 has an independent clock product term per macrocell.
            self.clocks = self.inputs | set(self.outputs)
            self.assign_clocks = self._assign_ra_clocks

    def _assign_ra_clocks(self, assignments):
        self.ra_clocks = dict(assignments)

    def blocks(self):
        start = int(self.v10)  # row 0 and last row are 22V10-family AR and SP
        for pin, length in zip(self.outputs, self.lengths):
            yield pin, start, length
            start += length

    def columns(self, clocked, simple=None):
        if simple is None:
            simple = self.simple_mode
        if self.name == "GAL16V8":
            cols = {p: 4 * (p - 2) for p in range(2, 10)}
            if clocked:
                right = [19, 18, 17, 16, 15, 14, 13, 12]
            elif simple:
                right = [1, 19, 18, 17, 14, 13, 12, 11]
            else:
                right = [1, 18, 17, 16, 15, 14, 13, 11]
            for i, p in enumerate(right):
                cols[p] = 2 + 4 * i
            return cols
        if self.name == "GAL20V8":
            cols = {p: 4 * (p - 2) for p in range(2, 12)}
            if clocked:
                right = [23, 22, 21, 20, 19, 18, 17, 16, 15, 14]
            elif simple:
                right = [1, 23, 22, 21, 20, 17, 16, 15, 14, 13]
            else:
                right = [1, 23, 21, 20, 19, 18, 17, 16, 14, 13]
            for i, p in enumerate(right):
                cols[p] = 2 + 4 * i
            return cols
        if self.name == "GAL16VP8":
            left = [20, 2, 3, 4, 6, 7, 8, 9]
            if clocked:
                right = [19, 18, 17, 16, 14, 13, 12, 11]
            elif simple:
                right = [1, 19, 18, 17, 13, 12, 11, 10]
            else:
                right = [1, 18, 17, 16, 14, 13, 12, 10]
            cols = {p: 4 * i for i, p in enumerate(left)}
            cols.update({p: 2 + 4 * i for i, p in enumerate(right)})
            return cols
        if self.name == "GAL20VP8":
            left = [24, 2, 3, 4, 5, 7, 8, 9, 10, 11]
            if clocked:
                right = [23, 22, 21, 20, 19, 17, 16, 15, 14, 13]
            elif simple:
                right = [23, 1, 22, 21, 20, 16, 15, 14, 12, 13]
            else:
                right = [23, 1, 21, 20, 19, 17, 16, 15, 12, 13]
            cols = {p: 4 * i for i, p in enumerate(left)}
            cols.update({p: 2 + 4 * i for i, p in enumerate(right)})
            return cols
        if self.name in ("GAL22V10", "PALCE22V10"):
            cols = {p: 4 * (p - 1) for p in range(1, 12)}
            cols.update({p: 2 + 4 * (23 - p) for p in range(23, 12, -1)})
            return cols
        if self.name == "GAL18V10":
            return {
                1: 0, 19: 2, 2: 4, 18: 6, 3: 8, 17: 10, 4: 12, 16: 14,
                5: 16, 15: 18, 6: 20, 14: 22, 7: 24, 13: 26, 8: 28, 12: 30,
                11: 32, 9: 34,
            }
        if self.name == "GAL26CV12":
            left = [1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14]
            right = [28, 27, 26, 25, 24, 23, 22, 20, 19, 18, 17, 16, 15]
            cols = {p: 4 * i for i, p in enumerate(left)}
            cols.update({p: 2 + 4 * i for i, p in enumerate(right)})
            return cols
        if self.name == "GAL20RA10":
            cols = {p: 4 * (p - 2) for p in range(2, 12)}
            cols.update({p: 2 + 4 * (23 - p) for p in range(23, 13, -1)})
            return cols
        if self.name == "GAL20XV10":
            input_mode = self.xv10_input_mode if simple is None else simple
            cols = {p: 4 * (p - 2) for p in range(2, 12)}
            if input_mode:
                right = [1, 22, 21, 20, 19, 18, 17, 16, 15, 13]
            else:
                right = [23, 22, 21, 20, 19, 18, 17, 16, 15, 14]
            cols.update({p: 2 + 4 * i for i, p in enumerate(right)})
            return cols
        raise ValueError(f"unsupported layout {self.name}")


def read_pins(text):
    pins = {}
    for n, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if not line:
            continue
        m = re.fullmatch(rf"set_io\s+({ID}(?:\[\d+\])?)\s+P?([1-9]\d{{0,2}})", line)
        require(m, f"line {n}: expected set_io PORT PIN")
        pin = int(m[2])
        require(m[1] not in pins and pin not in pins.values(), f"duplicate pin or port on line {n}")
        pins[m[1]] = pin
    return pins


def _parse_netlist(module, pins, layout, allow_oe=True):
    buffers = {}
    inputs, outputs, drivers, regs = {}, {}, {}, {}
    count = 0
    bidirectional = set()
    for name, port in module["ports"].items():
        inout = port["direction"] == "inout"
        require(port["direction"] in ("input", "output") or
                (inout and getattr(layout, "pad_feedback", False)), "inout port")
        for j, bit in enumerate(port["bits"]):
            # Yosys numbers bits from the right-hand end of the declared range.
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
            bits_list = net.get("bits", [])
            # Yosys stores init strings MSB-first while net["bits"] is LSB-first.
            for bit, ch in zip(bits_list, reversed(init)):
                if ch in "01":
                    val = int(ch)
                    require(isinstance(bit, int), "explicit register startup state is unsupported")
                    if bit in init_bits:
                        require(init_bits[bit] == val, "conflicting register startup state")
                    init_bits[bit] = val
    allow_async = getattr(layout, "supports_async_reset", False)
    allow_falling = hasattr(layout, "assign_clocks")
    for c in module["cells"].values():
        kind, wires = c["type"], c["connections"]
        require(all(len(w) == 1 for w in wires.values()), f"unmapped cell {kind}")
        w = {k: v[0] for k, v in wires.items()}
        if kind == "$_TBUF_" and allow_oe:
            buffers[w["Y"]] = w
        elif kind == "$_DFF_P_" or (kind == "$_DFF_N_" and allow_falling):
            w["falling"] = kind == "$_DFF_N_"
            w["async"] = None
            regs[w["Q"]] = w
        elif allow_async and kind in ASYNC_DFF_TYPES:
            falling, r_inv, r_val = ASYNC_DFF_TYPES[kind]
            require(not falling or allow_falling, f"unsupported gate or storage type {kind}")
            w["falling"] = falling
            w["async"] = (w["R"], r_inv, r_val)
            regs[w["Q"]] = w
        else:
            require(kind in ("$_NOT_", "$_AND_", "$_OR_", "$_XOR_", "$_MUX_", "$_XNOR_"),
                    f"unsupported gate or storage type {kind}")
            drivers[w["Y"]] = (kind, w)
    # Bidirectional pads have an explicit independent input path. A sampled
    # pad level is separate from both the output data and any buried state.
    oe = {}
    for pin, bit in outputs.items():
        if bit in buffers:
            oe[pin] = buffers[bit]["E"]
            outputs[pin] = buffers[bit]["A"]
    require(bidirectional <= oe.keys(), "inout must have a terminal tri-state buffer")
    require(len(oe) == len(buffers), "internal or shared tri-state buffer")
    clocks = {inputs.get(w["C"]) for w in regs.values()}
    allowed = getattr(layout, "clocks", {2 if layout.ra else 1})
    if hasattr(layout, "assign_clocks"):
        require(clocks <= allowed, f"use dedicated global clock pins {sorted(allowed)}")
    else:
        require(not regs or (len(clocks) == 1 and clocks <= allowed),
                f"use a single clock on one of pins {sorted(allowed)}")
    layout.clock = next(iter(clocks)) if len(clocks) == 1 else None
    clock = layout.clock
    usable = layout.inputs.copy()
    is_gal_layout = isinstance(layout, Layout)
    if is_gal_layout:
        layout.simple_mode = False
        layout.xv10_input_mode = False
        layout.xv10_xor_pins = set()
        layout.reg_init = {}
        layout.async_ctrl = {}
        if layout.v8 and not regs:
            usable.update([1, layout.oe_pin])
            # Complex mode supports feedback on the 6 inner OLMCs; Simple mode
            # supports feedback on the 6 non-center OLMCs when no tri-state OE is used.
            outer = {layout.outputs[0], layout.outputs[-1]}
            center = {layout.outputs[3], layout.outputs[4]}
            mc_inputs = set(inputs.values()) & set(layout.outputs)
            if mc_inputs & outer:
                require(not oe and not bidirectional and not (mc_inputs & center),
                        "outer V8/VP8 macrocell pins require simple mode without tri-state or center-pin inputs")
                layout.simple_mode = True
                usable.update(set(layout.outputs) - center)
            else:
                usable.update(set(layout.outputs) - outer)
        elif layout.xv10:
            outer = {layout.outputs[0], layout.outputs[-1]}
            in_pins = set(inputs.values())
            needs_input_mode = bool((in_pins - {clock}) & {1, layout.oe_pin})
            reg_out_pins = {p for p, b in outputs.items() if b in regs and p not in bidirectional}
            needs_outer_fb = bool((in_pins | reg_out_pins) & outer)
            if needs_input_mode:
                require(not needs_outer_fb,
                        "GAL20XV10 cannot use pin 1 or 13 as data inputs together with pin 14 or 23 feedback")
                layout.xv10_input_mode = True
                usable.update([1, layout.oe_pin])
                usable.update(set(layout.outputs) - outer)
            else:
                layout.xv10_input_mode = not regs and not needs_outer_fb
                if layout.xv10_input_mode:
                    usable.update([1, layout.oe_pin])
                    usable.update(set(layout.outputs) - outer)
                else:
                    usable.update(layout.outputs)
        else:
            usable.update(layout.outputs)
    elif layout.v8 and not regs:
        usable.update([1, layout.pins // 2 + 1])
    require(set(inputs.values()) - {clock} <= usable, "reserved input, power, clock, OE or macrocell pin")
    regpins = {}
    # Some CPLDs can keep state in a macrocell without driving its pad.
    # The fitter must explicitly reserve those sites and turn their outputs off.
    reserve = getattr(layout, "reserve_register", None)
    used = set(inputs.values()) | set(outputs)
    for bit in regs:
        matches = [p for p, b in outputs.items() if b == bit and p not in bidirectional]
        if not matches and reserve:
            pin = reserve(used)
            require(pin not in used and pin in layout.outputs, "invalid register site")
            used.add(pin)
            outputs[pin] = bit
            matches.append(pin)
        require(len(matches) == 1, "each register must drive exactly one top-level pin directly")
        regpins[bit] = matches[0]
    if init_bits:
        powerup = getattr(layout, "powerup_pin_state", None)
        for bit, val in init_bits.items():
            require(powerup is not None and bit in regpins, "explicit register startup state is unsupported")
            pin = regpins[bit]
            if powerup == "polarity":
                layout.reg_init[pin] = val
            else:
                require(val == powerup,
                        f"{layout.name} registered pin {pin} powers up to {powerup}, cannot initialize to {val}")
                if hasattr(layout, "reg_init"):
                    layout.reg_init[pin] = val
    if hasattr(layout, "assign_clocks"):
        layout.assign_clocks({regpins[b]: (inputs[w["C"]], w["falling"]) for b, w in regs.items()})
    sources = {**inputs, **regpins}
    if clock is not None and (layout.v8 or (is_gal_layout and layout.xv10 and not layout.xv10_input_mode)):
        sources = {k: p for k, p in sources.items() if p != clock}
    return inputs, outputs, drivers, regs, oe, regpins, sources


def mapped(module, pins, layout, enables=None, *, grouped=False):
    inputs, outputs, drivers, regs, oe, regpins, sources = _parse_netlist(
        module, pins, layout, allow_oe=(enables is not None)
    )
    allow_async = getattr(layout, "supports_async_reset", False)
    is_gal_layout = isinstance(layout, Layout)
    if grouped:
        require(not allow_async and not layout.v8, "unsupported local truth table controls")
        data = {p: regs[b]["D"] if regpins.get(b) == p else b for p, b in outputs.items()}
        return map_groups(sources, drivers, data, oe, set(regpins.values()))
    evaluate, signals, full = gate_evaluator(sources, drivers)
    if enables is not None:
        for pin, bit in oe.items():
            require(not (layout.v8 and pin in regpins.values()), "registered V8 uses the dedicated OE pin")
            enables[pin] = evaluate(bit)
    if is_gal_layout and allow_async:
        for bit, w in regs.items():
            if w["async"] is not None:
                r_bit, r_inv, r_val = w["async"]
                r_eval = evaluate(r_bit) ^ (full if r_inv else 0)
                layout.async_ctrl[regpins[bit]] = (r_eval, r_val)
    truth = {pin: evaluate(regs[bit]["D"] if regpins.get(bit) == pin else bit) for pin, bit in outputs.items()}
    evaluate.cache_clear()
    return truth, set(regpins.values()), signals, full


def gate_evaluator(sources, drivers):
    variables = sorted(set(sources.values()))
    require(len(variables) <= 22, "too many variables")
    full = (1 << (1 << len(variables))) - 1
    signals = {}
    for i, pin in enumerate(variables):
        step = 1 << i
        # Repeat the alternating runs by doubling their length. Dividing a
        # multi-megabit truth table for each pin is costly on full 22V10s.
        pattern = ((1 << step) - 1) << step
        span = 2 * step
        while span < full.bit_length():
            pattern |= pattern << span
            span *= 2
        signals[pin] = pattern

    @lru_cache(None)
    def evaluate(bit):
        if bit in ("0", "1"):
            return full if bit == "1" else 0
        if bit in sources:
            return signals[sources[bit]]
        require(bit in drivers, "unknown logic value or dedicated clock used as data")
        kind, wire = drivers[bit]
        a = evaluate(wire["A"])
        if kind == "$_NOT_":
            return a ^ full
        b = evaluate(wire["B"])
        if kind == "$_AND_":
            return a & b
        if kind == "$_OR_":
            return a | b
        if kind == "$_MUX_":
            return a ^ ((a ^ b) & evaluate(wire["S"]))
        return a ^ b ^ (full if kind == "$_XNOR_" else 0)

    return evaluate, signals, full


def map_groups(sources, drivers, data, oe, regsites):
    # Small designs share a single truth table. On larger CPLDs each local
    # function depends only on the state and inputs reachable from D and OE.
    if len(sources) <= 22:
        return [local_table(sources, drivers, data, oe, regsites)]
    groups = {}
    for pin in sorted(data):
        stack = [data[pin]]
        if pin in oe:
            stack.append(oe[pin])
        seen, leaves = set(), set()
        while stack:
            b = stack.pop()
            if b in seen or b in ("0", "1"):
                continue
            seen.add(b)
            if b in sources:
                leaves.add(b)
                require(len(leaves) <= 22, f"too many variables for macrocell {pin}")
            else:
                require(b in drivers, "missing driver in local logic")
                stack.extend(v for port, v in drivers[b][1].items() if port != "Y")
        groups.setdefault(frozenset(leaves), {})[pin] = data[pin]
    tables = []
    for leaves, subset in groups.items():
        local = {b: sources[b] for b in leaves}
        terms = {p: oe[p] for p in subset if p in oe}
        tables.append(local_table(local, drivers, subset, terms, regsites))
    return tables


def local_table(sources, drivers, data, oe, regsites):
    evaluate, signals, full = gate_evaluator(sources, drivers)
    enables = {p: evaluate(b) for p, b in oe.items()}
    truth = {p: evaluate(b) for p, b in data.items()}
    evaluate.cache_clear()
    return truth, regsites, signals, full, enables


def enable_term(value, signals, full):
    """An OE row is a single conjunction, including always on and always off."""
    if not value:
        return None
    term = []
    result = full
    for pin, mask in signals.items():
        if value & mask == value:
            term.append(pin)
            result &= mask
        elif not value & mask:
            term.append(-pin)
            result &= full ^ mask
    require(result == value, "output enable needs more than one product term")
    return tuple(term)


def cover(truth, variables, full, *, polarities=(False, True), dont_care=0):
    """Irredundant sum of products from lower/upper cofactors, in both polarities."""
    class TooManyTerms(Exception):
        pass

    nvars = len(variables)
    masks = [(1 << (1 << i)) - 1 for i in range(nvars + 1)]

    @lru_cache(maxsize=4096)
    def solve(k, lower, upper):
        if not lower:
            return (), 0
        mask = masks[k]
        if upper == mask:
            return ((),), mask
        half = 1 << (k - 1)
        m = masks[k - 1]
        lo, hi = lower & m, lower >> half
        a, b = upper & m, upper >> half
        if lo == hi and a == b:
            same, val = solve(k - 1, lo, a)
            return same, val | (val << half)
        left, lv = solve(k - 1, lo & ~b, a)
        right, rv = solve(k - 1, hi & ~a, b)
        both, bv = solve(k - 1, (lo & ~lv) | (hi & ~rv), a & b)
        if len(left) + len(right) + len(both) > 256:
            raise TooManyTerms
        pin = variables[k - 1]
        terms = tuple(t + (-pin,) for t in left) + tuple(t + (pin,) for t in right) + both
        return terms, (lv | bv) | ((rv | bv) << half)

    care = full ^ dont_care
    choices = []
    for inverted in polarities:
        val = truth ^ (full if inverted else 0)
        lo_val = val & care
        hi_val = val | dont_care
        try:
            terms, check = solve(nvars, lo_val, hi_val)
        except TooManyTerms:
            # The complementary function can still fit a single macrocell.
            continue
        require((check & care) == lo_val, "internal cover mismatch")
        choices.append((len(terms), sum(map(len, terms)), inverted, terms))
    solve.cache_clear()
    require(choices, "logic exceeds product term budget in both polarities")
    return min(choices)[2:]


def cover_xor(truth, signals, full, *, max_s1=2, max_s2=2):
    """Decompose ~(S1 ^ S2) == truth where S1 has <= max_s1 and S2 has <= max_s2 terms."""
    variables = list(signals)
    target = truth ^ full

    def eval_term(t):
        v = full
        for lit in t:
            s = signals[abs(lit)]
            v &= (s ^ full) if lit < 0 else s
        return v

    def try_sop(val, limit):
        try:
            _, terms = cover(val, variables, full, polarities=(False,))
        except ValueError:
            return None
        return terms if len(terms) <= limit else None

    # 1. Direct SOP for target (<= max_s1 terms, or disjoint split into S1 and S2).
    t_terms = try_sop(target, max_s1 + max_s2)
    if t_terms is not None:
        if len(t_terms) <= max_s1:
            return t_terms, ()
        if len(t_terms) <= max_s2:
            return (), t_terms
        masks_t = [eval_term(t) for t in t_terms]
        n = len(t_terms)
        for mask in range(1, 1 << n):
            k = mask.bit_count()
            if k > max_s1 or (n - k) > max_s2:
                continue
            v1 = v2 = 0
            for i in range(n):
                if (mask >> i) & 1:
                    v1 |= masks_t[i]
                else:
                    v2 |= masks_t[i]
            if (v1 ^ v2) == target:
                s1 = tuple(t_terms[i] for i in range(n) if (mask >> i) & 1)
                s2 = tuple(t_terms[i] for i in range(n) if not ((mask >> i) & 1))
                return s1, s2

    # 2. Complement: 1 ^ truth == target.
    p_terms = try_sop(truth, max_s2)
    if p_terms is not None and max_s1 >= 1:
        return ((),), p_terms

    # 3. Single literal S1 = (lit,) XOR S2 (handles counters and register toggles).
    best = None
    for v in variables:
        sv = signals[v]
        for lit, m in ((v, sv), (-v, sv ^ full)):
            rem = try_sop(target ^ m, max_s2)
            if rem is not None:
                cand = (1 + len(rem), 1 + sum(map(len, rem)), ((lit,),), rem)
                if best is None or cand < best:
                    best = cand
    if best is not None:
        return best[2], best[3]

    # 4. Single cube S1 from target's terms (or pair of literals when <= 10 vars).
    cand_cubes = []
    if t_terms:
        cand_cubes.extend(t_terms)
    if len(variables) <= 10:
        for i in range(len(variables)):
            for j in range(i + 1, len(variables)):
                vi, vj = variables[i], variables[j]
                for a in (vi, -vi):
                    for b in (vj, -vj):
                        cand_cubes.append((a, b))
    seen_c = set()
    for cube in cand_cubes:
        if cube in seen_c:
            continue
        seen_c.add(cube)
        rem = try_sop(target ^ eval_term(cube), max_s2)
        if rem is not None:
            return (cube,), rem
    return None


def encode(layout, fits, registers, signature, oe_terms=None, *, ar_term=None, sp_term=None, ra_controls=None):
    bits = [0] * (layout.width * layout.rows)
    simple = layout.v8 and not registers and layout.simple_mode
    cols = layout.columns(bool(registers), simple=layout.xv10_input_mode if layout.xv10 else simple)
    flags = []
    # In registered 22V10-family mode the array sees the complement of the internal Q.
    flip = {p for p in registers if layout.v10 and not fits[p][0]}

    def row(index, literals):
        data = [1] * layout.width
        for literal in literals:
            p = abs(literal)
            data[cols[p] + ((literal < 0) ^ (p in flip))] = 0
        bits[index * layout.width:(index + 1) * layout.width] = data

    if layout.v10 and ar_term is not None:
        row(0, ar_term)
    if layout.v10 and sp_term is not None:
        row(layout.rows - 1, sp_term)

    ra_clocks = layout.ra_clocks if layout.ra and layout.ra_clocks else {p: (2, False) for p in registers}
    ra_controls = ra_controls or {}

    if layout.xv10:
        xor_bits, ac0_bits, ac1_bits = [], [], []
        for pin, start, length in layout.blocks():
            reg = pin in registers
            ac1_bits.append(int(not reg))
            if pin in layout.xv10_xor_pins:
                _, s1, s2 = fits[pin]
                require(len(s1) <= 2 and len(s2) <= 2, f"pin {pin} exceeds GAL20XV10 XOR term budget")
                xor_bits.append(1)
                ac0_bits.append(0)
                for j, term in enumerate(s1):
                    row(start + j, term)
                for j, term in enumerate(s2):
                    row(start + 2 + j, term)
            else:
                inverted, terms = fits.get(pin, (False, ()))
                # GAL20XV10 datasheet p. 4/6: XOR=1 Active Low, XOR=0 Active High.
                xor_bits.append(int(inverted))
                ac0_bits.append(1)
                if pin in fits:
                    enable = (oe_terms or {}).get(pin, ())
                    if enable is not None:
                        row(start, enable)
                    require(len(terms) <= 3, f"pin {pin} needs {len(terms)} product terms, has 3")
                    for j, term in enumerate(terms):
                        row(start + 1 + j, term)
        bits.extend(xor_bits)
        bits.extend(ac0_bits)
        bits.extend(ac1_bits)
        bits.append(int(layout.xv10_input_mode))
        # GAL20XV10 has a 40-bit (5-byte) User Electronic Signature.
        ues5 = (signature + "     ")[:5]
        bits.extend(int(b) for c in ues5 for b in f"{ord(c):08b}")
        require(len(bits) == layout.count, "bad fuse count")
        return bits

    for i, (pin, start, length) in enumerate(layout.blocks()):
        reg = pin in registers
        inverted, terms = fits.get(pin, (False, ()))
        if simple:
            # Simple mode: AC1=0 for outputs and the center pair, AC1=1 for inputs/unused.
            ac1 = 0 if (pin in fits or i in (3, 4)) else 1
            flags.append((int(not inverted), ac1))
        else:
            flags.append((int(not inverted), int(not reg)))
        offset = 4 if layout.ra else 0 if (layout.v8 and (reg or simple)) else 1
        if layout.ra and not reg:
            # Assert both preset and reset to bypass storage, including on
            # disabled outputs. The enable term itself remains disconnected.
            row(start + 2, ())
            row(start + 3, ())
        if pin in fits:
            enable = (oe_terms or {}).get(pin, ())
            if offset and enable is not None:
                row(start, enable)
            if layout.ra and reg:
                clk_pin, falling = ra_clocks[pin]
                row(start + 1, (-clk_pin if falling else clk_pin,))
                ar_t, ap_t = ra_controls.get(pin, (None, None))
                if ar_t is not None:
                    row(start + 2, ar_t)
                if ap_t is not None:
                    row(start + 3, ap_t)
            require(len(terms) <= length - offset, f"pin {pin} needs {len(terms)} product terms, has {length-offset}")
            for j, term in enumerate(terms):
                row(start + offset + j, term)
    bits.extend(v for pair in flags for v in (pair if layout.v10 else pair[:1]))
    if layout.has_ues:
        bits.extend(int(b) for c in signature for b in f"{ord(c):08b}")
    if layout.v8:
        bits.extend(pair[1] for pair in flags)
        bits.extend([1] * 64 + [int(not registers), int(not simple)])
        if layout.vp8:
            # AC2 = 1 selects standard totem-pole output drivers on all 8 OLMCs.
            bits.extend([1] * 8)
    require(len(bits) == layout.count, "bad fuse count")
    return bits


_B01 = bytes.maketrans(b"\x00\x01", b"01")
_B10 = bytes.maketrans(b"01", b"\x00\x01")
_RE_L = re.compile(rb"L(\d+)\s+([01]+)")


def checksum(bits):
    n = len(bits)
    if not n:
        return 0
    s = bytes(bits).translate(_B01)
    return sum(int(s[::-1], 2).to_bytes((n + 7) >> 3, "little")) & 0xffff


def jedec(layout, part, bits, *, header=None):
    header = header or f"\nLogicRook {part} {layout.name}"
    s_bytes = bytes(bits).translate(_B01)
    s = s_bytes.decode("ascii")
    n = len(s)
    chunks = [f"\x02{header}*\nQF{n}*\nF0*\nG0*\n"]
    for i in range(0, n, 32):
        blk = s[i:i + 32]
        if "1" in blk:
            chunks.append(f"L{i:04d} {blk}*\n")
    csum = sum(int(s_bytes[::-1], 2).to_bytes((n + 7) >> 3, "little")) & 0xffff if n else 0
    chunks.append(f"C{csum:04X}*\n\x03")
    raw = "".join(chunks).encode("ascii")
    return raw + f"{sum(raw) & 65535:04X}\n".encode("ascii")


def decode(raw, layout):
    body, tail = raw.split(b"\x03")
    require(body.startswith(b"\x02") and int(tail.strip(), 16) == (sum(body) + 3) & 65535,
            "JEDEC transmission checksum mismatch")
    bits = bytearray(layout.count)
    records = [x.strip() for x in body.split(b"*")[1:] if x.strip()]
    require(sorted(x for x in records if x[0] in (70, 81, 71)) == [b"F0", b"G0", f"QF{layout.count}".encode("ascii")],
            "invalid JEDEC controls")
    end = 0
    c_records = []
    for r in records:
        c0 = r[0]
        if c0 == 76:  # 'L'
            m = _RE_L.fullmatch(r)
            require(m and end <= int(m[1]) and int(m[1]) + len(m[2]) <= len(bits), "invalid fuse record")
            addr = int(m[1])
            data = m[2]
            end = addr + len(data)
            bits[addr:end] = data.translate(_B10)
        elif c0 == 67:  # 'C'
            c_records.append(int(r[1:], 16))
    out = list(bits)
    require(c_records == [checksum(out)], "fuse checksum mismatch")
    return out


def verify(layout, bits, truth, registers, signals, full, enables=None, *, ar_val=0, sp_val=0, ra_expected=None):
    """Evaluate programmed rows directly for every data input and register state."""
    width = layout.width
    base = width * layout.rows
    simple = layout.v8 and not registers and layout.simple_mode
    if layout.v8:
        tail = bits[-74:-8] if layout.vp8 else bits[-66:]
        require(tail == [1] * 64 + [int(not registers), int(not simple)], "incorrect V8 global mode")
        if layout.vp8:
            require(bits[-8:] == [1] * 8, "incorrect VP8 AC2 output drive bits")
    columns = layout.columns(bool(registers), simple=layout.xv10_input_mode if layout.xv10 else simple)
    feedback = dict(signals)
    if layout.v10:
        for i, pin in enumerate(layout.outputs):
            if pin in registers and bits[base + 2 * i]:
                feedback[pin] ^= full
    col_to_pin = {col: p for p, col in columns.items() if p in feedback}

    def product(idx):
        row = bits[width*idx:width*(idx+1)]
        if not any(row):
            return 0
        value = full
        for i, fuse in enumerate(row):
            if fuse:
                continue
            pin = col_to_pin.get(i & ~1)
            require(pin is not None, "unassigned product input")
            value &= feedback[pin] ^ (full if i & 1 else 0)
        return value

    if layout.xv10:
        require(bits[1630] == int(layout.xv10_input_mode), "incorrect GAL20XV10 SYN mode")
        for i, (pin, start, size) in enumerate(layout.blocks()):
            xor_bit = bits[1600 + i]
            ac0 = bits[1610 + i]
            ac1 = bits[1620 + i]
            reg = pin in registers
            require(ac1 == int(not reg), "wrong GAL20XV10 macrocell mode")
            if ac0 == 0:
                require(pin in truth and pin not in (enables or {}), "unexpected GAL20XV10 XOR enable")
                s1 = product(start) | product(start + 1)
                s2 = product(start + 2) | product(start + 3)
                require(((s1 ^ s2) ^ full) == truth[pin], f"readback mismatch on pin {pin}")
            else:
                expected = (enables or {}).get(pin, full if pin in truth else 0)
                require(product(start) == expected, "output enable mismatch")
                if pin not in truth:
                    continue
                val = product(start + 1) | product(start + 2) | product(start + 3)
                require((val ^ (full if xor_bit else 0)) == truth[pin], f"readback mismatch on pin {pin}")
        return

    if layout.v10:
        require(product(0) == ar_val, "asynchronous reset mismatch")
        if sp_val:
            require(product(layout.rows - 1) == sp_val, "synchronous preset mismatch")
        else:
            require(not any(bits[base - width:base]), "unexpected synchronous preset")

    ra_clocks = layout.ra_clocks if layout.ra and layout.ra_clocks else {p: (2, False) for p in registers}
    ra_expected = ra_expected or {}

    for i, (pin, start, size) in enumerate(layout.blocks()):
        positive = bits[base + i * (2 if layout.v10 else 1)]
        reg = pin in registers
        if not layout.ra:
            mode = bits[base + 2 * i + 1] if layout.v10 else bits[base + 72 + i]
            expected_mode = (0 if (pin in truth or i in (3, 4)) else 1) if simple else int(not reg)
            require(mode == expected_mode, "wrong macrocell mode")
        first = start
        if not (layout.v8 and (reg or simple)):
            expected = (enables or {}).get(pin, full if pin in truth else 0)
            require(product(first) == expected, "output enable mismatch")
            first += 1
        if pin not in truth:
            continue
        if layout.ra:
            if reg:
                clk_pin, falling = ra_clocks[pin]
                expected_clk = signals[clk_pin] ^ (full if falling else 0)
                exp_ar, exp_ap = ra_expected.get(pin, (0, 0))
            else:
                expected_clk = 0
                exp_ar = exp_ap = full
            require(product(start + 1) == expected_clk, "wrong clock")
            require(product(start + 2) == exp_ar and product(start + 3) == exp_ap, "reset/preset mismatch")
            first += 3
        val = 0
        for j in range(first, start + size):
            val |= product(j)
        actual = val ^ (0 if positive else full)
        if layout.v10 and reg and sp_val:
            actual = ((full if positive else 0) & sp_val) | (actual & (full ^ sp_val))
        require(actual == truth[pin], f"readback mismatch on pin {pin}")


def equations(layout, fits, registers, signature, oe_terms=None, *, ar_term=None, sp_term=None, ra_controls=None):
    # Independent assembler cross-check input. Explicitly disable unused outputs.
    pins = ["P" + str(n) for n in range(1, layout.pins + 1)]
    pins[layout.gnd_pin - 1] = "GND"
    pins[layout.vcc_pin - 1] = "VCC"
    mid = len(pins) // 2
    lines = [layout.name, signature, "", " ".join(pins[:mid]), " ".join(pins[mid:]), ""]
    if layout.v10 and ar_term is not None:
        expr = " * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in ar_term) or "VCC"
        lines.append("AR = " + expr)
    if layout.v10 and sp_term is not None:
        expr = " * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in sp_term) or "VCC"
        lines.append("SP = " + expr)
    ra_clocks = layout.ra_clocks if layout.ra and layout.ra_clocks else {p: (2, False) for p in registers}
    ra_controls = ra_controls or {}
    simple = layout.v8 and not registers and layout.simple_mode
    for pin in layout.outputs:
        if simple and pin not in fits:
            continue
        reg = pin in registers
        name = f"P{pin}"
        if layout.xv10 and pin in layout.xv10_xor_pins:
            _, s1, s2 = fits[pin]
            e1 = " + ".join(" * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in t) or "VCC" for t in s1) or "GND"
            e2 = " + ".join(" * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in t) or "VCC" for t in s2) or "GND"
            lines.append(f"/{name}{'.R' if reg else '.T'} = ({e1}) :+: ({e2})")
            continue
        inverted, terms = fits.get(pin, (False, ()))
        expr = " + ".join(" * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in t)
                          or "VCC" for t in terms) or "GND"
        suffix = "" if simple else (".R" if reg else ".T")
        lines.append(("/" if inverted else "") + name + suffix + " = " + expr)
        if not simple and (not reg or pin in (oe_terms or {})):
            oe = (oe_terms or {}).get(pin, () if pin in fits else None)
            expr = " * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in oe or ())
            lines.append(name + ".E = " + (expr or ("GND" if oe is None else "VCC")))
        if reg and layout.ra:
            clk_pin, falling = ra_clocks[pin]
            lines.append(f"{name}.CLK = {'/' if falling else ''}P{clk_pin}")
            ar_t, ap_t = ra_controls.get(pin, (None, None))
            if ar_t is not None:
                e = " * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in ar_t) or "VCC"
                lines.append(f"{name}.ARST = {e}")
            if ap_t is not None:
                e = " * ".join(("/" if n < 0 else "") + f"P{abs(n)}" for n in ap_t) or "VCC"
                lines.append(f"{name}.APRST = {e}")
    return "\n".join(lines) + "\n"


def check_drivers(folder, top):
    # A constant tie (including z) can silently replace other drivers during
    # optimization. Inspect flattened drivers while their outputs still exist.
    early = json.loads((Path(folder) / "early.json").read_bytes())["modules"][top]
    for cell in early["cells"].values():
        for port, bits in cell["connections"].items():
            require(cell["port_directions"].get(port) != "output" or all(isinstance(b, int) for b in bits),
                    "a net has both a constant and another driver")


def synthesize(args):
    require(re.fullmatch(ID, args.top), "invalid top")
    args.out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        commands = []
        for n, file in enumerate(args.source):
            ext = file.suffix.lower()
            require(ext in (".v", ".sv"), "expected standalone Verilog or SystemVerilog")
            src = f"s{n}{ext}"
            (Path(tmp) / src).write_bytes(file.read_bytes())
            commands.append("read_verilog " + ("-sv " if ext == ".sv" else "") + src)
        commands = open_tristate.resolve(args.yosys, tmp, commands, args.top)
        commands += [f"hierarchy -check -top {args.top}", "proc", "flatten", "write_json early.json",
                     "tribuf", "opt_clean", "check -assert",
                     f"synth -top {args.top} -flatten -noabc", "dffunmap", "techmap", "opt_clean",
                     "check -assert", "write_json mapped.json"]
        with (args.out / "yosys.log").open("wb") as log:
            subprocess.run([args.yosys, "-Q", "-T", "-p", "; ".join(commands)],
                           stdout=log, stderr=subprocess.STDOUT, timeout=90, cwd=tmp, check=True)
        check_drivers(tmp, args.top)
        return open_tristate.echo(open_tristate.clean(json.loads((Path(tmp) / "mapped.json").read_bytes())["modules"][args.top]))


def _collect_cone_leaves(roots, sources, drivers, pin_label):
    stack = list(roots)
    seen, leaves = set(), set()
    while stack:
        b = stack.pop()
        if b in seen or b in ("0", "1"):
            continue
        seen.add(b)
        if b in sources:
            leaves.add(b)
        else:
            require(b in drivers, "unknown logic value or dedicated clock used as data")
            stack.extend(v for port, v in drivers[b][1].items() if port != "Y")
    local_vars = {sources[b] for b in leaves}
    require(len(local_vars) <= 22, f"too many variables ({len(local_vars)}) for pin {pin_label}")
    return leaves


def _try_sync_preset(layout, truth, registers, signals, full, forced_polarity, drivers, regs, regpins, evaluate):
    """Find a single-cube synchronous preset/reset condition across all 22V10 registers."""
    if not (layout.v10 and registers):
        return None
    # Collect candidate conditions: input/feedback literals and MUX selector nets on register D trees.
    cand_masks = []
    seen_masks = set()

    def add_cand(m):
        if m not in (0, full) and m not in seen_masks:
            seen_masks.add(m)
            cand_masks.append(m)

    for bit, w in regs.items():
        d_bit = w["D"]
        if d_bit in drivers and drivers[d_bit][0] == "$_MUX_":
            s_mask = evaluate(drivers[d_bit][1]["S"])
            add_cand(s_mask)
            add_cand(s_mask ^ full)
    for p, m in signals.items():
        add_cand(m)
        add_cand(m ^ full)

    best = None
    var_list = list(signals)
    lengths_by_pin = dict(zip(layout.outputs, layout.lengths))
    for sp_val in cand_masks:
        # Must be a single product term.
        try:
            sp_term = enable_term(sp_val, signals, full)
        except ValueError:
            continue
        if sp_term is None:
            continue
        # Every register must be forced to a constant (0 or 1) whenever sp_val is 1,
        # and the required S0 polarity must not conflict with AR or init constraints.
        req_pol = {}
        ok = True
        for p in registers:
            t_on = truth[p] & sp_val
            if t_on == sp_val:
                inv = False  # pin=1 on SP -> S0=1 (active high)
            elif t_on == 0:
                inv = True   # pin=0 on SP -> S0=0 (active low)
            else:
                ok = False
                break
            if p in forced_polarity and forced_polarity[p] != inv:
                ok = False
                break
            req_pol[p] = inv
        if not ok:
            continue
        sp_fits = {}
        total_terms = 0
        total_lits = 0
        for p in registers:
            try:
                inv, terms = cover(truth[p], var_list, full, polarities=(req_pol[p],), dont_care=sp_val)
            except ValueError:
                ok = False
                break
            if len(terms) > lengths_by_pin[p] - 1:
                ok = False
                break
            sp_fits[p] = (inv, terms)
            total_terms += len(terms)
            total_lits += sum(map(len, terms))
        if ok:
            score = (total_terms, total_lits, len(sp_term))
            if best is None or score < best[0]:
                best = (score, sp_val, sp_term, sp_fits)
    return best


def _fit_outputs_single(layout, truth, registers, signals, full, enables, forced_polarity,
                        drivers, regs, regpins, evaluate):
    oe_terms = {pin: enable_term(v, signals, full) for pin, v in enables.items()}
    ar_term = None
    ar_val = 0
    sp_term = None
    sp_val = 0
    ra_controls = {}
    ra_expected = {}
    forced = dict(forced_polarity)

    if layout.v10 and layout.async_ctrl:
        require(set(layout.async_ctrl) == registers,
                "22V10-family asynchronous reset applies globally to all registers")
        vals = {v for v, _ in layout.async_ctrl.values()}
        require(len(vals) == 1, "22V10-family supports a single global asynchronous reset condition")
        ar_val = next(iter(vals))
        ar_term = enable_term(ar_val, signals, full)
        # Global AR clears internal Q=0: S0=1 (active-high) clears pin to 0,
        # S0=0 (active-low) presets pin to 1.
        for pin, (_, rval) in layout.async_ctrl.items():
            req_inv = bool(rval)
            if pin in forced:
                require(forced[pin] == req_inv,
                        f"pin {pin} async reset value conflicts with explicit register initial value")
            forced[pin] = req_inv
    elif layout.ra and layout.async_ctrl:
        for pin, (r_eval, r_val) in layout.async_ctrl.items():
            term = enable_term(r_eval, signals, full)
            # GAL20RA10 inverting output buffer: AP (row+3) clears pin to 0,
            # AR (row+2) sets pin to 1, independent of XOR polarity.
            if r_val == 0:
                ra_controls[pin] = (None, term)
                ra_expected[pin] = (0, r_eval)
            else:
                ra_controls[pin] = (term, None)
                ra_expected[pin] = (r_eval, 0)

    var_list = list(signals)
    if layout.xv10:
        fits = {}
        layout.xv10_xor_pins = set()
        for pin, t in truth.items():
            std_fit = None
            try:
                inv, terms = cover(t, var_list, full)
                if len(terms) <= 3:
                    std_fit = (inv, terms)
            except ValueError:
                pass
            if std_fit is not None:
                fits[pin] = std_fit
            else:
                require(pin not in oe_terms,
                        f"GAL20XV10 pin {pin} needs XOR mode which uses the dedicated OE pin")
                xor_res = cover_xor(t, signals, full)
                require(xor_res is not None, f"pin {pin} exceeds GAL20XV10 product term and XOR budget")
                layout.xv10_xor_pins.add(pin)
                fits[pin] = ("xor", xor_res[0], xor_res[1])
        return fits, oe_terms, ar_term, ar_val, sp_term, sp_val, ra_controls, ra_expected

    lengths_by_pin = dict(zip(layout.outputs, layout.lengths))
    fits = {}
    normal_reg_failed = False
    for pin, t in truth.items():
        pols = (forced[pin],) if pin in forced else (False, True)
        try:
            fit_pair = cover(t, var_list, full, polarities=pols)
            fits[pin] = fit_pair
            if layout.v10 and pin in registers and len(fit_pair[1]) > lengths_by_pin[pin] - 1:
                normal_reg_failed = True
        except ValueError:
            if layout.v10 and pin in registers:
                normal_reg_failed = True
            else:
                raise

    if layout.v10 and registers:
        sp_best = _try_sync_preset(layout, truth, registers, signals, full, forced,
                                   drivers, regs, regpins, evaluate)
        if sp_best is not None:
            (sp_terms_cnt, _, _), cand_sp_val, cand_sp_term, sp_fits = sp_best
            normal_reg_terms = sum(len(fits[p][1]) for p in registers) if not normal_reg_failed else 10**9
            if normal_reg_failed or sp_terms_cnt < normal_reg_terms:
                sp_val = cand_sp_val
                sp_term = cand_sp_term
                fits.update(sp_fits)
        require(all(p in fits for p in truth), "logic exceeds product term budget in both polarities")

    if (layout.v8 and not registers and not layout.simple_mode and not oe_terms
            and any(len(t) == 8 for _, t in fits.values())):
        center = {layout.outputs[3], layout.outputs[4]}
        mc_inputs = set(signals) & set(layout.outputs)
        if not (mc_inputs & center):
            layout.simple_mode = True
    return fits, oe_terms, ar_term, ar_val, sp_term, sp_val, ra_controls, ra_expected


def _verify_per_output(layout, bits, per_out, registers, ar_term=None):
    """Verify each output pin against its own local truth table (>22 total variables)."""
    width = layout.width
    base = width * layout.rows
    simple = layout.v8 and not registers and layout.simple_mode
    columns = layout.columns(bool(registers), simple=layout.xv10_input_mode if layout.xv10 else simple)
    ra_clocks = layout.ra_clocks if layout.ra and layout.ra_clocks else {p: (2, False) for p in registers}

    def eval_row(idx, fb_signals, full):
        row = bits[width * idx:width * (idx + 1)]
        if not any(row):
            return 0
        col_to_pin = {col: p for p, col in columns.items() if p in fb_signals}
        value = full
        for i, fuse in enumerate(row):
            if fuse:
                continue
            pin = col_to_pin.get(i & ~1)
            require(pin is not None, "unassigned product input")
            value &= fb_signals[pin] ^ (full if i & 1 else 0)
        return value

    if layout.v10:
        require(not any(bits[base - width:base]), "unexpected synchronous preset")
        if ar_term is None:
            require(not any(bits[:width]), "unexpected asynchronous reset")

    for i, (pin, start, size) in enumerate(layout.blocks()):
        positive = bits[base + i * (2 if layout.v10 else 1)]
        reg = pin in registers
        if not layout.ra and not layout.xv10:
            mode = bits[base + 2 * i + 1] if layout.v10 else bits[base + 72 + i]
            expected_mode = (0 if (pin in per_out or i in (3, 4)) else 1) if simple else int(not reg)
            require(mode == expected_mode, "wrong macrocell mode")
        if pin not in per_out:
            if not (layout.v8 and (reg or simple)):
                require(not any(bits[width * start:width * (start + 1)]), "output enable mismatch")
            continue
        t_val, oe_val, loc_sigs, loc_full, loc_ar, loc_ra = per_out[pin]
        fb = dict(loc_sigs)
        if layout.v10:
            for k, op in enumerate(layout.outputs):
                if op in registers and op in fb and bits[base + 2 * k]:
                    fb[op] ^= loc_full
        if layout.v10 and ar_term is not None and reg:
            require(eval_row(0, fb, loc_full) == loc_ar, "asynchronous reset mismatch")
        first = start
        if not (layout.v8 and (reg or simple)):
            expected_oe = oe_val if oe_val is not None else loc_full
            require(eval_row(first, fb, loc_full) == expected_oe, "output enable mismatch")
            first += 1
        if layout.ra:
            if reg:
                clk_pin, falling = ra_clocks[pin]
                expected_clk = loc_sigs[clk_pin] ^ (loc_full if falling else 0)
                exp_ar, exp_ap = loc_ra
            else:
                expected_clk = 0
                exp_ar = exp_ap = loc_full
            require(eval_row(start + 1, fb, loc_full) == expected_clk, "wrong clock")
            require(eval_row(start + 2, fb, loc_full) == exp_ar
                    and eval_row(start + 3, fb, loc_full) == exp_ap, "reset/preset mismatch")
            first += 3
        val = 0
        for j in range(first, start + size):
            val |= eval_row(j, fb, loc_full)
        require(val ^ (0 if positive else loc_full) == t_val, f"readback mismatch on pin {pin}")


def build(args):
    part = args.device.upper()
    catalog = parts(with_package=True)
    require(part in catalog, "choose an exact GAL, PALCE or ATF order code")
    layout_name, package = catalog[part]
    layout = Layout(layout_name)
    raw_pins = read_pins(args.pcf.read_text(encoding="utf-8-sig"))
    scripts_dir = str(Path(__file__).resolve().parent)
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import open_gal_pins
    pins, pin_map = open_gal_pins.normalize_pins(raw_pins, package, layout.pins, part=part)
    module = synthesize(args)
    inputs, outputs, drivers, regs, oe, regpins, sources = _parse_netlist(module, pins, layout, allow_oe=True)
    registers = set(regpins.values())
    forced_init = {p: bool(v) for p, v in layout.reg_init.items()} if layout.v10 else {}
    all_vars = sorted(set(sources.values()))
    sig = "LOGIROOK"

    if len(all_vars) <= 22:
        evaluate, signals, full = gate_evaluator(sources, drivers)
        enables = {}
        for pin, bit in oe.items():
            require(not (layout.v8 and pin in registers), "registered V8 uses the dedicated OE pin")
            enables[pin] = evaluate(bit)
        if layout.supports_async_reset:
            for bit, w in regs.items():
                if w["async"] is not None:
                    r_bit, r_inv, r_val = w["async"]
                    r_eval = evaluate(r_bit) ^ (full if r_inv else 0)
                    layout.async_ctrl[regpins[bit]] = (r_eval, r_val)
        truth = {pin: evaluate(regs[bit]["D"] if regpins.get(bit) == pin else bit)
                 for pin, bit in outputs.items()}
        (fits, oe_terms, ar_term, ar_val, sp_term, sp_val,
         ra_controls, ra_expected) = _fit_outputs_single(
            layout, truth, registers, signals, full, enables, forced_init,
            drivers, regs, regpins, evaluate
        )
        evaluate.cache_clear()
        bits = encode(layout, fits, registers, sig, oe_terms,
                      ar_term=ar_term, sp_term=sp_term, ra_controls=ra_controls)
        raw = jedec(layout, part, bits)
        decoded = decode(raw, layout)
        require(bits == decoded, "JEDEC round trip failed")
        verify(layout, decoded, truth, registers, signals, full, enables,
               ar_val=ar_val, sp_val=sp_val, ra_expected=ra_expected)
        combinations = full.bit_length()
        truth_tables = 1
    else:
        # Per-output cone evaluation removes the global 22-variable cap (e.g. GAL26CV12).
        fits = {}
        oe_terms = {}
        per_out = {}
        ar_term = None
        sp_term = None
        ra_controls = {}
        ar_terms_seen = set()
        ar_reg_pins = set()
        bit_by_pin = {p: b for p, b in outputs.items()}
        for pin in sorted(outputs):
            bit = bit_by_pin[pin]
            reg = regpins.get(bit) == pin
            d_root = regs[bit]["D"] if reg else bit
            roots = [d_root]
            if pin in oe:
                require(not (layout.v8 and reg), "registered V8 uses the dedicated OE pin")
                roots.append(oe[pin])
            async_info = regs[bit]["async"] if (reg and layout.supports_async_reset) else None
            if async_info is not None:
                roots.append(async_info[0])
            leaves = _collect_cone_leaves(roots, sources, drivers, pin)
            if layout.ra and reg:
                clk_pin, _ = layout.ra_clocks[pin]
                for kb, vp in sources.items():
                    if vp == clk_pin:
                        leaves.add(kb)
                        break
            local_sources = {b: sources[b] for b in leaves}
            ev, loc_sigs, loc_full = gate_evaluator(local_sources, drivers)
            t_val = ev(d_root)
            oe_val = ev(oe[pin]) if pin in oe else None
            if oe_val is not None:
                oe_terms[pin] = enable_term(oe_val, loc_sigs, loc_full)
            loc_ar = 0
            loc_ra = (0, 0)
            forced_pol = forced_init.get(pin)
            if async_info is not None:
                r_bit, r_inv, r_val = async_info
                r_eval = ev(r_bit) ^ (loc_full if r_inv else 0)
                r_term = enable_term(r_eval, loc_sigs, loc_full)
                if layout.v10:
                    ar_reg_pins.add(pin)
                    ar_terms_seen.add(r_term)
                    loc_ar = r_eval
                    req_inv = bool(r_val)
                    if forced_pol is not None:
                        require(forced_pol == req_inv,
                                f"pin {pin} async reset value conflicts with explicit register initial value")
                    forced_pol = req_inv
                elif layout.ra:
                    if r_val == 0:
                        ra_controls[pin] = (None, r_term)
                        loc_ra = (0, r_eval)
                    else:
                        ra_controls[pin] = (r_term, None)
                        loc_ra = (r_eval, 0)
            ev.cache_clear()
            pols = (forced_pol,) if forced_pol is not None else (False, True)
            fits[pin] = cover(t_val, list(loc_sigs), loc_full, polarities=pols)
            per_out[pin] = (t_val, oe_val, loc_sigs, loc_full, loc_ar, loc_ra)
        if layout.v10 and ar_reg_pins:
            require(ar_reg_pins == registers,
                    "22V10-family asynchronous reset applies globally to all registers")
            require(len(ar_terms_seen) == 1,
                    "22V10-family supports a single global asynchronous reset condition")
            ar_term = next(iter(ar_terms_seen))
        bits = encode(layout, fits, registers, sig, oe_terms, ar_term=ar_term, ra_controls=ra_controls)
        raw = jedec(layout, part, bits)
        decoded = decode(raw, layout)
        require(bits == decoded, "JEDEC round trip failed")
        _verify_per_output(layout, decoded, per_out, registers, ar_term=ar_term)
        combinations = sum(entry[3].bit_length() for entry in per_out.values())
        truth_tables = len(per_out)

    import open_spld_timing
    fanin = {}
    for pin, entry in fits.items():
        terms_all = (entry[1] + entry[2]) if len(entry) == 3 else entry[1]
        fanin[pin] = {abs(lit) for t in terms_all for lit in t}

    def pins_of(*terms):
        return {abs(lit) for t in terms for lit in t or ()}
    if layout.v10:
        resets = dict.fromkeys(registers, pins_of(ar_term))
    else:
        resets = {pin: pins_of(*pair) for pin, pair in ra_controls.items()}
    # The RA10 array reads every output from its pin. Other registers feed back internally.
    pads = set(oe_terms) | registers if layout.ra else set(oe_terms) - registers
    est_mhz, timing = open_spld_timing.estimate_timing(
        part, fanin, registers, set(fits),
        enable_fanin={pin: pins_of(term) for pin, term in oe_terms.items()}, reset_fanin=resets,
        preset_fanin=dict.fromkeys(registers, pins_of(sp_term)), pad_feedback=pads)

    term_counts = {
        pin: (len(v[1]) + len(v[2]) if len(v) == 3 else len(v[1]))
        for pin, v in fits.items()
    }
    report = dict(output_enables=oe_terms, part=part, layout=layout.name, package=package, pins=raw_pins,
                  logical_pins=pins, pin_map=pin_map, registers=sorted(registers),
                  fuses=len(bits), combinations=combinations, sha256=hashlib.sha256(raw).hexdigest(),
                  terms=term_counts, timing=timing, status="unverified")
    if est_mhz is not None:
        report["estimated_mhz"] = est_mhz
    if sp_term is not None:
        report["synchronous_preset"] = sp_term
    if layout.reg_init:
        report["register_init"] = dict(sorted(layout.reg_init.items()))
    if truth_tables > 1:
        report["truth_tables"] = truth_tables
    (args.out / "design.pld").write_text(
        equations(layout, fits, registers, sig, oe_terms, ar_term=ar_term, sp_term=sp_term, ra_controls=ra_controls),
        encoding="ascii",
    )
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
        sys.exit(f"GAL: {exc}")
