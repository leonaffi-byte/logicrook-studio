#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Vendor-free SPLD JEDEC fitter (Small PALs, PAL20X, AmPAL18P8, PAL20RA10, PEEL, FPLA).

Python standard library and Yosys only. Fuse maps are cross-checked against
MAME jedutil and primary manufacturer data sheets.
"""
import argparse
import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import open_gal as gal
from open_gal import require
import open_gal_pins as gal_pins
import open_spld_timing

CATALOG = HERE.parent / "lib/open_spld.tsv"


@lru_cache(None)
def _parts_cached():
    with CATALOG.open() as f:
        return tuple((r["part"].upper(), dict(r)) for r in csv.DictReader(f, delimiter="\t"))


def parts():
    return dict(_parts_cached())


# Exact fuse-map geometries verified against MAME jedutil and primary datasheets.
# Columns map logical DIP pin -> even fuse column (true=+pin, comp=-pin is col+1).
# Rows map logical DIP pin -> (oe_fuse_start_or_None, data_fuse_start, data_fuse_end_inclusive).
SMALL_SPECS = {
    "PAL10H8": dict(
        pins=20, width=20, count=320, polarity="H",
        cols={1: 2, 2: 0, 3: 4, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 16, 11: 18},
        rows=[(19, None, 0, 20), (18, None, 40, 60), (17, None, 80, 100), (16, None, 120, 140),
              (15, None, 160, 180), (14, None, 200, 220), (13, None, 240, 260), (12, None, 280, 300)],
    ),
    "PAL10L8": dict(
        pins=20, width=20, count=320, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 16, 11: 18},
        rows=[(19, None, 0, 20), (18, None, 40, 60), (17, None, 80, 100), (16, None, 120, 140),
              (15, None, 160, 180), (14, None, 200, 220), (13, None, 240, 260), (12, None, 280, 300)],
    ),
    "PAL12H6": dict(
        pins=20, width=24, count=384, polarity="H",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 10, 6: 12, 7: 14, 8: 16, 9: 20, 11: 22, 12: 18, 19: 6},
        rows=[(18, None, 0, 72), (17, None, 96, 120), (16, None, 144, 168),
              (15, None, 192, 216), (14, None, 240, 264), (13, None, 288, 360)],
    ),
    "PAL12L6": dict(
        pins=20, width=24, count=384, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 10, 6: 12, 7: 14, 8: 16, 9: 20, 11: 22, 12: 18, 19: 6},
        rows=[(18, None, 0, 72), (17, None, 96, 120), (16, None, 144, 168),
              (15, None, 192, 216), (14, None, 240, 264), (13, None, 288, 360)],
    ),
    "PAL14H4": dict(
        pins=20, width=28, count=448, polarity="H",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 14, 7: 16, 8: 20, 9: 24, 11: 26, 12: 22, 13: 18, 18: 10, 19: 6},
        rows=[(17, None, 0, 84), (16, None, 112, 196), (15, None, 224, 308), (14, None, 336, 420)],
    ),
    "PAL14L4": dict(
        pins=20, width=28, count=448, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 14, 7: 16, 8: 20, 9: 24, 11: 26, 12: 22, 13: 18, 18: 10, 19: 6},
        rows=[(17, None, 0, 84), (16, None, 112, 196), (15, None, 224, 308), (14, None, 336, 420)],
    ),
    "PAL16H2": dict(
        pins=20, width=32, count=512, polarity="H",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 11: 30, 12: 26, 13: 22, 14: 18, 17: 14, 18: 10, 19: 6},
        rows=[(16, None, 0, 224), (15, None, 256, 480)],
    ),
    "PAL16L2": dict(
        pins=20, width=32, count=512, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 11: 30, 12: 26, 13: 22, 14: 18, 17: 14, 18: 10, 19: 6},
        rows=[(16, None, 0, 224), (15, None, 256, 480)],
    ),
    "PAL16C1": dict(
        pins=20, width=32, count=512, polarity="C",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 11: 30, 12: 26, 13: 22, 14: 18, 17: 14, 18: 10, 19: 6},
        rows=[(16, None, 0, 480), (15, None, 0, 480)],  # 16=active-high, 15=active-low (shared)
    ),
    "PAL12L10": dict(
        pins=24, width=24, count=480, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14, 9: 16, 10: 18, 11: 20, 13: 22},
        rows=[(23, None, 0, 24), (22, None, 48, 72), (21, None, 96, 120), (20, None, 144, 168),
              (19, None, 192, 216), (18, None, 240, 264), (17, None, 288, 312), (16, None, 336, 360),
              (15, None, 384, 408), (14, None, 432, 456)],
    ),
    "PAL14L8": dict(
        pins=24, width=28, count=560, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 10, 6: 12, 7: 14, 8: 16, 9: 18, 10: 20, 11: 24, 13: 26, 14: 22, 23: 6},
        rows=[(22, None, 0, 84), (21, None, 112, 140), (20, None, 168, 196), (19, None, 224, 252),
              (18, None, 280, 308), (17, None, 336, 364), (16, None, 392, 420), (15, None, 448, 532)],
    ),
    "PAL16L6": dict(
        pins=24, width=32, count=640, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 14, 7: 16, 8: 18, 9: 20, 10: 24, 11: 28, 13: 30, 14: 26, 15: 22, 22: 10, 23: 6},
        rows=[(21, None, 0, 96), (20, None, 128, 224), (19, None, 256, 288),
              (18, None, 320, 352), (17, None, 384, 480), (16, None, 512, 608)],
    ),
    "PAL18L4": dict(
        pins=24, width=36, count=720, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 18, 8: 20, 9: 24, 10: 28, 11: 32, 13: 34, 14: 30, 15: 26, 16: 22, 21: 14, 22: 10, 23: 6},
        rows=[(20, None, 0, 180), (19, None, 216, 324), (18, None, 360, 468), (17, None, 504, 684)],
    ),
    "PAL20L2": dict(
        pins=24, width=40, count=640, polarity="L",
        cols={1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 10: 32, 11: 36, 13: 38, 14: 34, 15: 30, 16: 26, 17: 22, 20: 18, 21: 14, 22: 10, 23: 6},
        rows=[(19, None, 0, 280), (18, None, 320, 600)],
    ),
}

PAL20L10_COLS = {
    1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 10: 32, 11: 36, 13: 38,
    15: 34, 16: 30, 17: 26, 18: 22, 19: 18, 20: 14, 21: 10, 22: 6,
}
PAL20X_COLS = {
    2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 10: 32, 11: 36,
    14: 38, 15: 34, 16: 30, 17: 26, 18: 22, 19: 18, 20: 14, 21: 10, 22: 6, 23: 2,
}
AMPAL18P8_COLS = {
    1: 2, 2: 0, 3: 4, 4: 8, 5: 12, 6: 16, 7: 20, 8: 24, 9: 28, 11: 30,
    12: 34, 13: 26, 14: 22, 15: 18, 16: 14, 17: 10, 18: 6, 19: 32,
}
PEEL18CV8_COLS = {
    1: 0, 2: 4, 3: 8, 4: 12, 5: 16, 6: 20, 7: 24, 8: 28, 9: 32, 11: 2,
    12: 34, 13: 30, 14: 26, 15: 22, 16: 18, 17: 14, 18: 10, 19: 6,
}
PLS153_COLS = {
    1: 0, 2: 2, 3: 4, 4: 6, 5: 8, 6: 10, 7: 12, 8: 14,
    9: 16, 11: 18, 12: 20, 13: 22, 14: 24, 15: 26, 16: 28, 17: 30, 18: 32, 19: 34,
}
PLS100_COLS = {
    9: 0, 8: 2, 7: 4, 6: 6, 5: 8, 4: 10, 3: 12, 2: 14,
    27: 16, 26: 18, 25: 20, 24: 22, 23: 24, 22: 26, 21: 28, 20: 30,
}

# Physical package maps (DIP20/CERDIP20/SOIC20/PLCC20 -> 1..20; DIP24/CERDIP24/SOIC24 -> 1..24;
# PLCC28 -> JEDEC 28-to-24; DIP28/CERDIP28/CDIP28 -> 1..28). PLCC28_AB is the older pinout of the
# MMI and AMD "NL" codes with NC on 5, 8, 11 and 19 (AMD 1990 PAL Device Data Book pp. 2-154, 2-191).
SPLD_PACKAGES = {
    **gal_pins.PACKAGES,
    "PLCC28_AB": (24, dict(zip([p for p in range(1, 29) if p not in (5, 8, 11, 19)], range(1, 25)))),
    "CERDIP28": (28, gal_pins.DIP28_MAP),
    "CDIP28": (28, gal_pins.DIP28_MAP),
}


def normalize_spld_pins(raw_pins, package, expected_logical_pins):
    require(package in SPLD_PACKAGES, f"unsupported package {package}")
    logical_count, table = SPLD_PACKAGES[package]
    if package == "PLCC28" and expected_logical_pins == 28:
        logical_count, table = SPLD_PACKAGES["DIP28"]  # 28-pin devices use every pin 1:1
    require(logical_count == expected_logical_pins,
            f"package {package} expects {logical_count} logical pins, not {expected_logical_pins}")
    logical = {}
    pin_map = {}
    for port, phys in raw_pins.items():
        require(phys in table, f"pin {phys} is NC, reserved, or out of range for {package}")
        dip = table[phys]
        logical[port] = dip
        pin_map[port] = {"physical": phys, "logical": dip}
    return logical, pin_map


def _program_row(bits, start, width, cols, literals, flip=()):
    data = [1] * width
    for lit in literals:
        p = abs(lit)
        require(p in cols, f"pin {p} has no AND-array column")
        data[cols[p] + ((lit < 0) ^ (p in flip))] = 0
    bits[start:start + width] = data


def _eval_row(bits, start, width, col_to_pin, feedback, full):
    row = bits[start:start + width]
    if not any(row):
        return 0
    val = full
    for i, fuse in enumerate(row):
        if fuse:
            continue
        pin = col_to_pin.get(i & ~1)
        require(pin is not None, "unassigned product input")
        val &= feedback[pin] ^ (full if (i & 1) else 0)
    return val


def _row_deps(bits, start, width, col_to_pin):
    row = bits[start:start + width]
    if not any(row):
        return set()
    deps = set()
    for i in range(0, width, 2):
        if row[i] != row[i + 1]:
            p = col_to_pin.get(i)
            if p is not None:
                deps.add(p)
    return deps


def _literal_pins(*terms):
    """Pins used by product terms. A missing term is None."""
    return {abs(lit) for t in terms for lit in t or ()}


class _SimpleLayout:
    """Adapter object compatible with open_gal.mapped()."""
    v8 = ra = False

    def __init__(self, name, pins, count, inputs, outputs, *,
                 pad_feedback=False, supports_async_reset=False, powerup_pin_state=None):
        self.name = name
        self.pins = pins
        self.count = count
        self.inputs = set(inputs)
        self.outputs = list(outputs)
        self.pad_feedback = pad_feedback
        self.supports_async_reset = supports_async_reset
        self.powerup_pin_state = powerup_pin_state
        self.clock = None
        self.reg_init = {}
        self.async_ctrl = {}


# ---------------------------------------------------------------------------
# 1. Small combinational PALs (PAL10H8..PAL16C1, PAL12L10..PAL20L2)
# ---------------------------------------------------------------------------
def _build_small_comb(part, entry, module, pins):
    spec = SMALL_SPECS[entry["layout"]]
    outputs = [r[0] for r in spec["rows"]]
    layout = _SimpleLayout(entry["layout"], spec["pins"], spec["count"],
                           spec["cols"].keys(), outputs, pad_feedback=False)
    truth, regs, signals, full = gal.mapped(module, pins, layout, enables=None)
    require(not regs, f"{layout.name} is combinational only")
    bits = [0] * spec["count"]
    w = spec["width"]
    cols = spec["cols"]
    col_to_pin = {c: p for p, c in cols.items()}
    var_list = list(signals)
    term_counts = {}
    fanin = {}

    if spec["polarity"] == "C":
        # PAL16C1: pin 16 active-high, pin 15 active-low, sharing all 16 product terms.
        if 16 in truth and 15 in truth:
            require(truth[15] == (truth[16] ^ full), "PAL16C1 pin 15 must be the complement of pin 16")
            target = truth[16]
        elif 16 in truth:
            target = truth[16]
        else:
            target = truth[15] ^ full
        _, terms = gal.cover(target, var_list, full, polarities=(False,))
        require(len(terms) <= 16, f"PAL16C1 needs {len(terms)} product terms, has 16")
        for j, t in enumerate(terms):
            _program_row(bits, j * w, w, cols, t)
        for p in truth:
            term_counts[p] = len(terms)
    else:
        inv = spec["polarity"] == "L"
        for pin, _, rstart, rend in spec["rows"]:
            if pin not in truth:
                continue
            nrows = (rend - rstart) // w + 1
            _, terms = gal.cover(truth[pin], var_list, full, polarities=(inv,))
            require(len(terms) <= nrows, f"pin {pin} needs {len(terms)} product terms, has {nrows}")
            for j, t in enumerate(terms):
                _program_row(bits, rstart + j * w, w, cols, t)
            term_counts[pin] = len(terms)

    raw = gal.jedec(layout, part, bits)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")
    # Independent readback verification
    if spec["polarity"] == "C":
        val = 0
        deps = set()
        for j in range(16):
            val |= _eval_row(decoded, j * w, w, col_to_pin, signals, full)
            deps |= _row_deps(decoded, j * w, w, col_to_pin)
        if 16 in truth:
            require(val == truth[16], "PAL16C1 readback mismatch on pin 16")
            fanin[16] = deps
        if 15 in truth:
            require((val ^ full) == truth[15], "PAL16C1 readback mismatch on pin 15")
            fanin[15] = deps
    else:
        inv = spec["polarity"] == "L"
        for pin, _, rstart, rend in spec["rows"]:
            nrows = (rend - rstart) // w + 1
            val = 0
            deps = set()
            for j in range(nrows):
                val |= _eval_row(decoded, rstart + j * w, w, col_to_pin, signals, full)
                deps |= _row_deps(decoded, rstart + j * w, w, col_to_pin)
            if pin in truth:
                require((val ^ (full if inv else 0)) == truth[pin], f"readback mismatch on pin {pin}")
                fanin[pin] = deps
            else:
                require(val == 0, f"unexpected activity on unused pin {pin}")
    return raw, bits, set(), full.bit_length(), term_counts, fanin, {}, {}


# ---------------------------------------------------------------------------
# 2. PAL20L10 & XOR Registered PAL20X4 / PAL20X8 / PAL20X10
# ---------------------------------------------------------------------------
def _build_pal20lx(part, entry, module, pins):
    name = entry["layout"]
    outputs = [23, 22, 21, 20, 19, 18, 17, 16, 15, 14]
    if name == "PAL20L10":
        reg_pins = set()
        cols = PAL20L10_COLS
        in_pins = set(cols)
    else:
        nreg = int(name[6:])
        # Center nreg pins are XOR registered (PAL20X4: 20..17, PAL20X8: 22..15, PAL20X10: 23..14).
        lo = (10 - nreg) // 2
        reg_pins = set(outputs[lo:lo + nreg])
        cols = PAL20X_COLS
        in_pins = (set(cols) - reg_pins) | {13}  # pin 13 is dedicated active-low /OE
    layout = _SimpleLayout(name, 24, 1600, in_pins, outputs,
                           pad_feedback=True, powerup_pin_state=1 if reg_pins else None)
    enables = {}
    truth, regs, signals, full = gal.mapped(module, pins, layout, enables=enables)
    require(regs <= reg_pins, f"{name} only supports registers on pins {sorted(reg_pins)}")
    comb_on_reg = (set(truth) - regs) & reg_pins
    require(not comb_on_reg, f"{name} pins {sorted(comb_on_reg)} are registered only")
    # Check dedicated active-low /OE on pin 13 for registered outputs.
    for pin in regs:
        if 13 in signals:
            require(enables.get(pin) == (signals[13] ^ full),
                    "all registered outputs must share active-low OE on logical pin 13")
        else:
            require(pin not in enables, "use dedicated active-low OE on logical pin 13 for registered outputs")

    bits = [0] * 1600
    w = 40
    col_to_pin = {c: p for p, c in cols.items()}
    var_list = list(signals)
    oe_terms = {}
    term_counts = {}
    fanin = {}

    for idx, pin in enumerate(outputs):
        base = idx * 160
        if pin not in truth:
            continue
        if pin in regs:
            xor_res = gal.cover_xor(truth[pin], signals, full, max_s1=2, max_s2=2)
            require(xor_res is not None, f"pin {pin} exceeds {name} XOR product-term budget (2+2)")
            s1, s2 = xor_res
            for j, t in enumerate(s1):
                _program_row(bits, base + j * w, w, cols, t)
            for j, t in enumerate(s2):
                _program_row(bits, base + (2 + j) * w, w, cols, t)
            term_counts[pin] = len(s1) + len(s2)
        else:
            oe_t = gal.enable_term(enables.get(pin, full), signals, full)
            if oe_t is not None:
                _program_row(bits, base, w, cols, oe_t)
            if pin in enables:
                oe_terms[pin] = oe_t
            _, terms = gal.cover(truth[pin], var_list, full, polarities=(True,))
            require(len(terms) <= 3, f"pin {pin} needs {len(terms)} product terms, has 3")
            for j, t in enumerate(terms):
                _program_row(bits, base + (1 + j) * w, w, cols, t)
            term_counts[pin] = len(terms)

    raw = gal.jedec(layout, part, bits)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")
    for idx, pin in enumerate(outputs):
        base = idx * 160
        deps = set()
        for r in range(0 if pin in regs else 1, 4):  # row 0 of a combinational output is its enable
            deps |= _row_deps(decoded, base + r * w, w, col_to_pin)
        if pin in regs:
            s1 = _eval_row(decoded, base, w, col_to_pin, signals, full) | _eval_row(decoded, base + w, w, col_to_pin, signals, full)
            s2 = _eval_row(decoded, base + 2 * w, w, col_to_pin, signals, full) | _eval_row(decoded, base + 3 * w, w, col_to_pin, signals, full)
            require(((s1 ^ s2) ^ full) == truth[pin], f"readback mismatch on registered pin {pin}")
            fanin[pin] = deps
        else:
            exp_oe = enables.get(pin, full if pin in truth else 0)
            require(_eval_row(decoded, base, w, col_to_pin, signals, full) == exp_oe, f"OE mismatch on pin {pin}")
            val = 0
            for j in range(1, 4):
                val |= _eval_row(decoded, base + j * w, w, col_to_pin, signals, full)
            require((val ^ full) == truth.get(pin, full), f"readback mismatch on pin {pin}")
            if pin in truth:
                fanin[pin] = deps
    return raw, bits, regs, full.bit_length(), term_counts, fanin, oe_terms, {}


# ---------------------------------------------------------------------------
# 3. AMD AmPAL18P8 (2,600 fuses: 8 programmable-polarity tri-state outputs)
# ---------------------------------------------------------------------------
def _build_ampal18p8(part, entry, module, pins):
    outputs = [19, 18, 17, 16, 15, 14, 13, 12]
    cols = AMPAL18P8_COLS
    layout = _SimpleLayout("AMPAL18P8", 20, 2600, cols.keys(), outputs, pad_feedback=True)
    enables = {}
    truth, regs, signals, full = gal.mapped(module, pins, layout, enables=enables)
    require(not regs, "AmPAL18P8 is combinational only")
    bits = [0] * 2600
    w = 36
    col_to_pin = {c: p for p, c in cols.items()}
    var_list = list(signals)
    oe_terms = {}
    term_counts = {}
    fanin = {}

    for idx, pin in enumerate(outputs):
        base = idx * 324  # 9 rows * 36 cols? Wait: check jedutil rows: 19=0..288 (0, 36..288 = 8 rows * 36? No: 288-0=288 -> 9 rows: 0,36,72,108,144,180,216,252,288!)
        # Exact AmPAL18P8 block stride = 9 rows * 36 = 324 fuses: 1 OE row + 8 data rows!
        if pin not in truth:
            bits[2592 + idx] = 1  # active-high default for unused pin
            continue
        oe_t = gal.enable_term(enables.get(pin, full), signals, full)
        if oe_t is not None:
            _program_row(bits, base, w, cols, oe_t)
        if pin in enables:
            oe_terms[pin] = oe_t
        inv, terms = gal.cover(truth[pin], var_list, full, polarities=(False, True))
        require(len(terms) <= 8, f"pin {pin} needs {len(terms)} product terms, has 8")
        # AmPAL18P8 polarity fuse 2592+idx: 1 = active-high, 0 = active-low.
        bits[2592 + idx] = int(not inv)
        for j, t in enumerate(terms):
            _program_row(bits, base + (1 + j) * w, w, cols, t)
        term_counts[pin] = len(terms)

    raw = gal.jedec(layout, part, bits)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")
    for idx, pin in enumerate(outputs):
        base = idx * 324
        exp_oe = enables.get(pin, full if pin in truth else 0)
        require(_eval_row(decoded, base, w, col_to_pin, signals, full) == exp_oe, f"OE mismatch on pin {pin}")
        if pin not in truth:
            continue
        val = 0
        deps = set()
        for j in range(1, 9):
            val |= _eval_row(decoded, base + j * w, w, col_to_pin, signals, full)
            deps |= _row_deps(decoded, base + j * w, w, col_to_pin)
        positive = decoded[2592 + idx]
        require((val ^ (0 if positive else full)) == truth[pin], f"readback mismatch on pin {pin}")
        fanin[pin] = deps
    return raw, bits, set(), full.bit_length(), term_counts, fanin, oe_terms, {}


# ---------------------------------------------------------------------------
# 4. PAL20RA10 (3,210 fuses = GAL20RA10 without 64-bit UES)
# ---------------------------------------------------------------------------
def _build_pal20ra10(part, entry, module, pins):
    gal_ly = gal.Layout("GAL20RA10")
    enables = {}
    truth, regs, signals, full = gal.mapped(module, pins, gal_ly, enables=enables)
    oe_terms = {pin: gal.enable_term(v, signals, full) for pin, v in enables.items()}
    ra_controls, ra_expected = {}, {}
    for pin, (r_eval, r_val) in gal_ly.async_ctrl.items():
        term = gal.enable_term(r_eval, signals, full)
        if r_val == 0:
            ra_controls[pin] = (None, term)
            ra_expected[pin] = (0, r_eval)
        else:
            ra_controls[pin] = (term, None)
            ra_expected[pin] = (r_eval, 0)
    var_list = list(signals)
    fits = {pin: gal.cover(t, var_list, full) for pin, t in truth.items()}
    gal_bits = gal.encode(gal_ly, fits, regs, "LOGIROOK", oe_terms, ra_controls=ra_controls)
    # Trim the 64-bit UES (fuses 3210..3273) -> 3,210 fuses for PAL20RA10.
    bits = gal_bits[:3210]
    ly = _SimpleLayout("PAL20RA10", 24, 3210, gal_ly.inputs, gal_ly.outputs, pad_feedback=True)
    raw = gal.jedec(ly, part, bits)
    decoded = gal.decode(raw, ly)
    require(decoded == bits, "JEDEC round trip failed")
    # Verify via GAL20RA10 readback on the padded bits (all UES = 0).
    gal.verify(gal_ly, decoded + [0] * 64, truth, regs, signals, full, enables, ra_expected=ra_expected)
    fanin = {pin: {abs(lit) for t in terms for lit in t} for pin, (_, terms) in fits.items()}
    term_counts = {pin: len(terms) for pin, (_, terms) in fits.items()}
    # The array reads every output of this device from its pin.
    return raw, bits, regs, full.bit_length(), term_counts, fanin, oe_terms, dict(
        reset_fanin={pin: _literal_pins(*pair) for pin, pair in ra_controls.items()}, pad_feedback=regs)


# ---------------------------------------------------------------------------
# 5. ICT PEEL18CV8 (2,696 fuses, verified against MAME jedutil "18CV8")
# ---------------------------------------------------------------------------
def _build_peel18cv8(part, entry, module, pins):
    outputs = [19, 18, 17, 16, 15, 14, 13, 12]
    cols = PEEL18CV8_COLS
    layout = _SimpleLayout("PEEL18CV8", 20, 2696, cols.keys(), outputs,
                           pad_feedback=True, supports_async_reset=True, powerup_pin_state="polarity")
    inputs, mod_outputs, drivers, regs_map, oe_map, regpins, sources = gal._parse_netlist(
        module, pins, layout, allow_oe=True
    )
    regs = set(regpins.values())
    evaluate, signals, full = gal.gate_evaluator(sources, drivers)
    enables = {pin: evaluate(bit) for pin, bit in oe_map.items()}
    async_ctrl = {}
    for bit, w in regs_map.items():
        if w["async"] is not None:
            r_bit, r_inv, r_val = w["async"]
            async_ctrl[regpins[bit]] = (evaluate(r_bit) ^ (full if r_inv else 0), r_val)
    truth = {pin: evaluate(regs_map[bit]["D"] if regpins.get(bit) == pin else bit)
             for pin, bit in mod_outputs.items()}

    oe_terms = {pin: gal.enable_term(v, signals, full) for pin, v in enables.items()}
    forced = {p: bool(v) for p, v in layout.reg_init.items()}
    ar_term, ar_val = None, 0
    if async_ctrl:
        require(set(async_ctrl) == regs, "PEEL18CV8 asynchronous clear applies globally to all registers")
        vals = {v for v, _ in async_ctrl.values()}
        require(len(vals) == 1, "PEEL18CV8 supports a single global asynchronous clear condition")
        ar_val = next(iter(vals))
        ar_term = gal.enable_term(ar_val, signals, full)
        # Global AC clears internal Q=0: active-high (pol=0) -> 0, active-low (pol=1) -> 1.
        for pin, (_, rval) in async_ctrl.items():
            req_inv = bool(rval)
            if pin in forced:
                require(forced[pin] == req_inv, f"pin {pin} async clear conflicts with initial value")
            forced[pin] = req_inv

    var_list = list(signals)
    fits = {
        pin: gal.cover(t, var_list, full, polarities=(forced[pin],) if pin in forced else (False, True))
        for pin, t in truth.items()
    }
    sp_term = None
    sp_val = 0
    if regs and any(len(fits[p][1]) > 8 for p in regs):
        layout.v10 = True
        layout.lengths = [9] * len(outputs)
        sp_res = gal._try_sync_preset(
            layout, truth, regs, signals, full, forced, drivers, regs_map, regpins, evaluate
        )
        if sp_res is not None:
            _, sp_val, sp_term, sp_fits = sp_res
            fits.update(sp_fits)
    evaluate.cache_clear()
    # Encode 2,696 fuses:
    #   rows 0..63  (fuses 0..2303): 8 data rows * 36 cols per output (pin 19..12)
    #   rows 64..71 (fuses 2304..2591): 8 OE rows * 36 cols (pin 19..12)
    #   row 72      (fuses 2592..2627): SP (Synchronous Preset)
    #   row 73      (fuses 2628..2663): AC (Asynchronous Clear)
    #   config      (fuses 2664..2695): 4 fuses per output (pol, reg, fb1, fb2), pin 19 at 2664..2667
    bits = [0] * 2696
    w = 36
    # Registered feedback on PEEL18CV8 inverts active-low outputs in the AND array
    # (verified in MAME jedutil get_peel18cv8_pin_fuse_state).
    flip = {p for p in regs if fits[p][0]}
    for idx, pin in enumerate(outputs):
        reg = pin in regs
        inv, terms = fits.get(pin, (False, ()))
        cfg_base = 2664 + 4 * idx
        if reg:
            bits[cfg_base:cfg_base + 4] = [int(inv), 1, 0, 0]  # registered + register feedback
        else:
            bits[cfg_base:cfg_base + 4] = [int(inv), 0, 1, 1]  # combinatorial + bidirectional pad feedback
        if pin in fits:
            require(len(terms) <= 8, f"pin {pin} needs {len(terms)} product terms, has 8")
            for j, t in enumerate(terms):
                _program_row(bits, (idx * 8 + j) * w, w, cols, t, flip=flip)
            oe_t = oe_terms.get(pin, ())
            if oe_t is not None:
                _program_row(bits, 2304 + idx * w, w, cols, oe_t, flip=flip)
    if sp_term is not None:
        _program_row(bits, 2592, w, cols, sp_term, flip=())
    if ar_term is not None:
        # AC/SP rows use unswapped polarity (get_peel18cv8_pin_fuse_state skips swap on rows 2592/2628).
        _program_row(bits, 2628, w, cols, ar_term, flip=())

    raw = gal.jedec(layout, part, bits)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")

    # Verify decoded fuses against truth table.
    col_to_pin = {c: p for p, c in cols.items()}
    fb = dict(signals)
    for idx, pin in enumerate(outputs):
        pol, rtype, fb1, fb2 = decoded[2664 + 4 * idx:2668 + 4 * idx]
        if rtype == 1 and pol == 1 and fb1 == 0 and fb2 == 0 and pin in fb:
            fb[pin] ^= full
    require(_eval_row(decoded, 2592, w, col_to_pin, signals, full) == sp_val, "PEEL18CV8 SP mismatch")
    require(_eval_row(decoded, 2628, w, col_to_pin, signals, full) == ar_val, "PEEL18CV8 AR mismatch")
    fanin = {}
    for idx, pin in enumerate(outputs):
        pol, rtype, fb1, fb2 = decoded[2664 + 4 * idx:2668 + 4 * idx]
        require(rtype == int(pin in regs), f"PEEL18CV8 mode mismatch on pin {pin}")
        exp_oe = enables.get(pin, full if pin in truth else 0)
        require(_eval_row(decoded, 2304 + idx * w, w, col_to_pin, fb, full) == exp_oe, f"OE mismatch on pin {pin}")
        if pin not in truth:
            continue
        val = 0
        deps = set()
        for j in range(8):
            val |= _eval_row(decoded, (idx * 8 + j) * w, w, col_to_pin, fb, full)
            deps |= _row_deps(decoded, (idx * 8 + j) * w, w, col_to_pin)
        if rtype:
            val |= sp_val
        require((val ^ (full if pol else 0)) == truth[pin], f"PEEL18CV8 readback mismatch on pin {pin}")
        fanin[pin] = deps
    term_counts = {pin: len(terms) for pin, (_, terms) in fits.items()}
    return raw, bits, regs, full.bit_length(), term_counts, fanin, oe_terms, dict(
        reset_fanin=dict.fromkeys(regs, _row_deps(decoded, 2628, w, col_to_pin)),
        preset_fanin=dict.fromkeys(regs, _row_deps(decoded, 2592, w, col_to_pin)))


# ---------------------------------------------------------------------------
# 6. ICT PEEL22CV10A (5,828-fuse 22V10 JEDEC, verified against jedutil PAL22V10)
# ---------------------------------------------------------------------------
def _build_peel22cv10(part, entry, module, pins):
    gal_ly = gal.Layout("PALCE22V10")
    inputs, outputs, drivers, regs_map, oe_map, regpins, sources = gal._parse_netlist(
        module, pins, gal_ly, allow_oe=True
    )
    regs = set(regpins.values())
    forced_init = {p: bool(v) for p, v in gal_ly.reg_init.items()}
    evaluate, signals, full = gal.gate_evaluator(sources, drivers)
    enables = {pin: evaluate(bit) for pin, bit in oe_map.items()}
    for bit, w in regs_map.items():
        if w["async"] is not None:
            r_bit, r_inv, r_val = w["async"]
            gal_ly.async_ctrl[regpins[bit]] = (evaluate(r_bit) ^ (full if r_inv else 0), r_val)
    truth = {pin: evaluate(regs_map[bit]["D"] if regpins.get(bit) == pin else bit)
             for pin, bit in outputs.items()}
    (fits, oe_terms, ar_term, ar_val, sp_term, sp_val,
     ra_controls, ra_expected) = gal._fit_outputs_single(
        gal_ly, truth, regs, signals, full, enables, forced_init,
        drivers, regs_map, regpins, evaluate
    )
    evaluate.cache_clear()
    bits = gal.encode(gal_ly, fits, regs, "LOGIROOK", oe_terms, ar_term=ar_term, sp_term=sp_term)
    raw = gal.jedec(gal_ly, part, bits)
    decoded = gal.decode(raw, gal_ly)
    require(decoded == bits, "JEDEC round trip failed")
    gal.verify(gal_ly, decoded, truth, regs, signals, full, enables, ar_val=ar_val, sp_val=sp_val)
    fanin = {pin: {abs(lit) for t in terms for lit in t} for pin, (_, terms) in fits.items()}
    term_counts = {pin: len(terms) for pin, (_, terms) in fits.items()}
    return raw, bits, regs, full.bit_length(), term_counts, fanin, oe_terms, dict(
        reset_fanin=dict.fromkeys(regs, _literal_pins(ar_term)),
        preset_fanin=dict.fromkeys(regs, _literal_pins(sp_term)))


# ---------------------------------------------------------------------------
# 7. Signetics / Philips FPLAs: 82S153/PLS153 (1,842) & 82S100/101/PLS100/101 (1,928)
# ---------------------------------------------------------------------------
def _build_fpla(part, entry, module, pins):
    name = entry["layout"]
    is_153 = name == "PLS153"
    if is_153:
        outputs = [19, 18, 17, 16, 15, 14, 13, 12, 11, 9]  # or_col = 0..9
        cols = PLS153_COLS
        w, n_or, max_pts, total_fuses = 36, 10, 32, 1842
        layout = _SimpleLayout(name, 20, total_fuses, cols.keys(), outputs, pad_feedback=True)
    else:
        outputs = [18, 17, 16, 15, 13, 12, 11, 10]  # or_col = 0..7
        cols = PLS100_COLS
        w, n_or, max_pts, total_fuses = 32, 8, 48, 1928
        # Pin 19 is dedicated active-low /CE (chip enable).
        layout = _SimpleLayout(name, 28, total_fuses, set(cols) | {19}, outputs, pad_feedback=False)

    enables = {}
    truth, regs, signals, full = gal.mapped(module, pins, layout, enables=enables)
    require(not regs, f"{name} is a combinational FPLA")
    if not is_153:
        for pin in truth:
            if 19 in signals:
                require(enables.get(pin) == (signals[19] ^ full),
                        f"{name} outputs must share dedicated active-low /CE on pin 19")
            else:
                require(pin not in enables, f"{name} uses dedicated active-low /CE on pin 19")

    var_list = list(signals)
    fits = {pin: gal.cover(t, var_list, full, polarities=(False, True)) for pin, t in truth.items()}

    # Share identical product terms across outputs in the programmable OR plane!
    shared_terms = []
    term_to_row = {}
    out_rows = {}
    for pin, (inv, terms) in fits.items():
        rlist = []
        for t in terms:
            canon = tuple(sorted(t, key=lambda x: (abs(x), x < 0)))
            if canon not in term_to_row:
                term_to_row[canon] = len(shared_terms)
                shared_terms.append(canon)
            rlist.append(term_to_row[canon])
        out_rows[pin] = rlist
    require(len(shared_terms) <= max_pts,
            f"{name} needs {len(shared_terms)} shared product terms, has {max_pts}")

    bits = [0] * total_fuses
    stride = w + n_or
    or_col_by_pin = {p: i for i, p in enumerate(outputs)}
    # Initialize all OR-plane fuses to 1 (disconnected) and AND-plane fuses to 0 (disabled).
    for r in range(max_pts):
        bits[r * stride + w:(r + 1) * stride] = [1] * n_or
    for r, t in enumerate(shared_terms):
        _program_row(bits, r * stride, w, cols, t)
    for pin, rlist in out_rows.items():
        oc = or_col_by_pin[pin]
        for r in rlist:
            bits[r * stride + w + oc] = 0  # 0 = connected in FPLA OR plane!

    oe_terms = {}
    if is_153:
        # OE rows: pin 9 at 1472, pin 11 at 1508, ..., pin 19 at 1796.
        oe_order = [9, 11, 12, 13, 14, 15, 16, 17, 18, 19]
        for idx, pin in enumerate(oe_order):
            oe_start = 1472 + idx * w
            pol_fuse = 1832 + (9 - idx)
            if pin not in fits:
                bits[pol_fuse] = 0
                continue
            inv, _ = fits[pin]
            bits[pol_fuse] = int(inv)  # 0 = active-high, 1 = active-low
            oe_t = gal.enable_term(enables.get(pin, full), signals, full)
            if oe_t is not None:
                _program_row(bits, oe_start, w, cols, oe_t)
            if pin in enables:
                oe_terms[pin] = oe_t
    else:
        for idx, pin in enumerate(outputs):
            inv = fits[pin][0] if pin in fits else False
            bits[1920 + idx] = int(inv)  # 0 = active-high, 1 = active-low

    raw = gal.jedec(layout, part, bits)
    decoded = gal.decode(raw, layout)
    require(decoded == bits, "JEDEC round trip failed")

    # Independent readback verification of AND + OR + OE + polarity planes.
    col_to_pin = {c: p for p, c in cols.items()}
    row_vals = [_eval_row(decoded, r * stride, w, col_to_pin, signals, full) for r in range(max_pts)]
    row_deps = [_row_deps(decoded, r * stride, w, col_to_pin) for r in range(max_pts)]
    fanin = {}
    for idx, pin in enumerate(outputs):
        if is_153:
            oe_idx = [9, 11, 12, 13, 14, 15, 16, 17, 18, 19].index(pin)
            oe_start = 1472 + oe_idx * w
            exp_oe = enables.get(pin, full if pin in truth else 0)
            require(_eval_row(decoded, oe_start, w, col_to_pin, signals, full) == exp_oe,
                    f"OE mismatch on pin {pin}")
            pol = decoded[1832 + (9 - oe_idx)]
        else:
            pol = decoded[1920 + idx]
        deps = set()
        if pin not in truth:
            continue
        val = 0
        for r in range(max_pts):
            if decoded[r * stride + w + idx] == 0:
                val |= row_vals[r]
                deps |= row_deps[r]
        require((val ^ (full if pol else 0)) == truth[pin], f"FPLA readback mismatch on pin {pin}")
        fanin[pin] = deps

    term_counts = {pin: len(terms) for pin, (_, terms) in fits.items()}
    return raw, bits, set(), full.bit_length(), term_counts, fanin, oe_terms, {}


def build(args):
    part = args.device.upper()
    entry = parts().get(part)
    require(entry, "choose an exact supported SPLD order code from lib/open_spld.tsv")
    layout_name = entry["layout"]
    package = entry["package"]
    if layout_name in SMALL_SPECS:
        expected_pins = SMALL_SPECS[layout_name]["pins"]
    elif layout_name in ("AMPAL18P8", "PEEL18CV8", "PLS153"):
        expected_pins = 20
    elif layout_name in ("PLS100", "PLS101"):
        expected_pins = 28
    else:
        expected_pins = 24
    raw_pins = gal.read_pins(args.pcf.read_text(encoding="utf-8-sig"))
    pins, pin_map = normalize_spld_pins(raw_pins, package, expected_pins)
    module = gal.synthesize(args)

    if layout_name in SMALL_SPECS:
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_small_comb(part, entry, module, pins)
    elif layout_name in ("PAL20L10", "PAL20X4", "PAL20X8", "PAL20X10"):
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_pal20lx(part, entry, module, pins)
    elif layout_name == "AMPAL18P8":
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_ampal18p8(part, entry, module, pins)
    elif layout_name == "PAL20RA10":
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_pal20ra10(part, entry, module, pins)
    elif layout_name == "PEEL18CV8":
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_peel18cv8(part, entry, module, pins)
    elif layout_name == "PEEL22CV10":
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_peel22cv10(part, entry, module, pins)
    elif layout_name in ("PLS153", "PLS100", "PLS101"):
        raw, bits, regs, comb, terms, fanin, oe_terms, controls = _build_fpla(part, entry, module, pins)
    else:
        raise ValueError(f"unsupported SPLD layout {layout_name}")

    enable_fanin = {pin: _literal_pins(term) for pin, term in oe_terms.items()}
    controls["pad_feedback"] = controls.get("pad_feedback", set()) | (set(oe_terms) - regs)
    est_mhz, timing = open_spld_timing.estimate_timing(part, fanin, regs, set(terms),
                                                       enable_fanin=enable_fanin, **controls)
    report = dict(
        part=part,
        family=entry["family"],
        device=entry["device"],
        layout=layout_name,
        package=package,
        jedutil=entry["jedutil"],
        pins=raw_pins,
        logical_pins=pins,
        pin_map=pin_map,
        registers=sorted(regs),
        output_enables=oe_terms,
        fuses=len(bits),
        combinations=comb,
        terms=terms,
        sha256=hashlib.sha256(raw).hexdigest(),
        timing=timing,
        status="unverified",
    )
    if est_mhz is not None:
        report["estimated_mhz"] = est_mhz
    (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "design.jed").write_bytes(raw)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device", required=True)
    p.add_argument("--source", type=Path, action="append", required=True)
    p.add_argument("--pcf", type=Path, required=True)
    p.add_argument("--top", required=True)
    p.add_argument("--yosys", required=True)
    p.add_argument("--out", type=Path, required=True)
    try:
        print(json.dumps(build(p.parse_args())))
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"SPLD: {exc}")
