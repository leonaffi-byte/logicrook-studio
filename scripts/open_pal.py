#!/usr/bin/env python3
"""Fixed-output PAL16 and PAL20 fitter. Standalone HDL and physical PCF pins."""
import argparse
import csv
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_gal as gal
from open_gal import require

CATALOG = Path(__file__).resolve().parents[1] / "lib/open_pal.tsv"


@lru_cache(None)
def _parts_cached():
    with CATALOG.open() as f:
        return tuple((r["part"], r) for r in csv.DictReader(f, delimiter="\t"))


def parts():
    return dict(_parts_cached())


# From the top views in AMD 16492D and 16490D, in logical DIP order.
# A zero is a supply. Missing physical assignments are NCs or extra grounds.
CARRIERS = {
    "PLCC28_16": [24, 25, 26, 27, 28, 2, 3, 4, 5, 0, 7, 8, 10, 12, 14, 16, 18, 20, 22, 0],
    "PLCC28": [2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 0, 16, 17, 18, 19, 20, 21, 23, 24, 25, 26, 27, 0],
    "PLCC28_AB": [1, 2, 3, 4, 6, 7, 9, 10, 12, 13, 14, 0, 16, 17, 18, 20, 21, 22, 23, 24, 25, 26, 27, 0],
}


class Layout:
    v8 = ra = False
    pad_feedback = True
    # AMD 16492D/16490D: power-up reset clears flip-flops to 0; inverting output
    # buffers make registered pins power up HIGH (1).
    powerup_pin_state = 1

    def __init__(self, code):
        entry = parts().get(code)
        require(entry, "choose an exact PAL order code")
        self.name = entry["layout"]
        self.package = entry["package"]
        n = int(self.name[3:5])
        r = int(self.name[-1]) if "R" in self.name else 0
        qty = n + 4
        self.width = n * 2
        self.count = 64 * self.width
        self.physical = CARRIERS.get(self.package, list(range(1, qty + 1)))
        require(len(self.physical) == qty, "incorrect package")
        self.reverse = {pad: i for i, pad in enumerate(self.physical, 1)
                        if pad and i not in (qty // 2, qty)}
        self.oe = qty // 2 + 1
        self.outputs = list(range(19, 11, -1) if n == 16 else range(22, 14, -1))
        self.registered = set(self.outputs[4-r//2:4+r//2])
        # Each input pair is followed by the feedback or dedicated right-hand pair.
        right = list(range(qty-1, qty//2+1, -1))
        if not r:
            # The L8's outer output pair lacks feedback. On the 24-pin
            # part, dedicated inputs 23 and 14 shift in one position.
            right = [1, *(p for p in right if p not in (self.outputs[0], self.outputs[-1])), self.oe]
        self.columns = [pin for pair in zip(range(2, qty//2), right) for pin in pair]
        self.inputs = set(self.columns) - self.registered
        if r:
            self.inputs.add(self.oe)

    def normalize(self, pins):
        for pad in pins.values():
            require(pad in self.reverse, f"pin {pad} is reserved or outside {self.package}")
        return {name: self.reverse[pad] for name, pad in pins.items()}


def cover(mask, signals, full):
    """Irredundant cover in the one polarity implemented by the fixed inverter."""
    variables = list(signals)
    nvars = len(variables)
    masks = [(1 << (1 << i)) - 1 for i in range(nvars + 1)]

    @lru_cache(maxsize=1024)
    def solve(k, need, allowed):
        if need == 0:
            return (), 0
        if allowed == masks[k]:
            return ((),), allowed
        size = 1 << (k - 1)
        half = masks[k - 1]
        a, b = need & half, need >> size
        u, v = allowed & half, allowed >> size
        if a == b and u == v:
            terms, val = solve(k - 1, a, u)
            return terms, val | (val << size)
        low, l = solve(k - 1, a & ~v, u)
        high, h = solve(k - 1, b & ~u, v)
        both, shared = solve(k - 1, (a & ~l) | (b & ~h), u & v)
        require(len(low) + len(high) + len(both) <= 8, "product term budget exceeded")
        pin = variables[k-1]
        terms = tuple(t + (-pin,) for t in low) + tuple(t + (pin,) for t in high) + both
        return terms, (l | shared) | ((h | shared) << size)

    terms, result = solve(nvars, mask ^ full, mask ^ full)
    solve.cache_clear()
    require(result == mask ^ full, "active-low cover mismatch")
    return terms


def fit(layout, truth, regs, signals, full, enables):
    require(regs == layout.registered, "each fixed register must drive its designated output")
    # Registered outputs have no individual disable fuse. A physical active-low
    # OE pad is shared by the entire bank, outside the AND array.
    for pin in regs:
        if layout.oe in signals:
            require(enables.get(pin) == (signals[layout.oe] ^ full),
                    "all registered outputs must use the dedicated active-low OE together")
        else:
            require(pin not in enables, "use the dedicated active-low OE for registered outputs")
    bits = [0] * layout.count
    cols = {pin: i * 2 for i, pin in enumerate(layout.columns)}

    def program(row, product):
        start = row * layout.width
        bits[start:start + layout.width] = [1] * layout.width
        for literal in product:
            require(abs(literal) in cols, "dedicated clock or OE used as data")
            bits[start + cols[abs(literal)] + int(literal < 0)] = 0

    for i, pin in enumerate(layout.outputs):
        if pin not in truth:
            continue
        offset = 8*i
        if pin not in regs:
            oe = gal.enable_term(enables.get(pin, full), signals, full)
            if oe is not None:
                program(offset, oe)
            offset += 1
        terms = cover(truth[pin], signals, full)
        require(len(terms) <= 8*(i+1)-offset, f"too many terms for output {pin}")
        for j, term in enumerate(terms):
            program(offset + j, term)
    return bits


def verify(layout, bits, truth, regs, signals, full, enables):
    """Recover products from serialized fuses. A pair of intact links forces zero."""
    def row(index):
        start = index * layout.width
        val = full
        for i, pin in enumerate(layout.columns):
            pair = bits[start + 2*i:start + 2*i + 2]
            if pair == [0, 0]:
                return 0
            if pair == [1, 1]:
                continue
            require(pin in signals, f"disconnected literal on logical pin {pin}")
            val &= signals[pin] ^ (full if pair[0] else 0)
        return val

    for group, pin in enumerate(layout.outputs):
        first = group * 8
        if pin not in regs:
            expected = enables.get(pin, full if pin in truth else 0)
            require(row(first) == expected, f"output enable mismatch on {pin}")
            first += 1
        result = 0
        for index in range(first, group * 8 + 8):
            result |= row(index)
        require((result ^ full) == truth.get(pin, full), f"logic mismatch on {pin}")


def build(args):
    part = args.device.upper()
    layout = Layout(part)
    pads = gal.read_pins(args.pcf.read_text(encoding="utf-8-sig"))
    pins = layout.normalize(pads)
    enables = {}
    data = gal.mapped(gal.synthesize(args), pins, layout, enables)
    bits = fit(layout, *data, enables)
    raw = gal.jedec(layout, part, bits)
    decoded = gal.decode(raw, layout)
    require(bits == decoded, "fuse round trip failed")
    verify(layout, decoded, *data, enables)
    import open_spld_timing
    fanin, enable_fanin = {}, {}
    for group, pin in enumerate(layout.outputs):
        if pin not in data[0]:
            continue
        fanin[pin] = set()
        for row_idx in range(group * 8, group * 8 + 8):
            deps = fanin[pin]
            if pin not in data[1] and row_idx == group * 8:
                deps = enable_fanin[pin] = set()
            start = row_idx * layout.width
            row = decoded[start:start + layout.width]
            if not any(row):
                continue
            for i, cpin in enumerate(layout.columns):
                if row[2 * i] != row[2 * i + 1]:
                    deps.add(cpin)
    est_mhz, timing = open_spld_timing.estimate_timing(
        part, fanin, data[1], set(data[0]), enable_fanin=enable_fanin,
        pad_feedback={pin for pin, deps in enable_fanin.items() if deps})
    report = dict(part=part, layout=layout.name, package=layout.package, pins=pads, logical_pins=pins,
                  fuses=len(bits), combinations=data[3].bit_length(), registers=len(data[1]),
                  global_oe_n=layout.physical[layout.oe-1] if data[1] else None,
                  sha256=hashlib.sha256(raw).hexdigest(), timing=timing, status="unverified")
    if est_mhz is not None:
        report["estimated_mhz"] = est_mhz
    (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    (args.out / "design.jed").write_bytes(raw)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--device", required=True)
    p.add_argument("--source", type=Path, action="append", required=True)
    p.add_argument("--top", required=True)
    p.add_argument("--pcf", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--yosys", required=True)
    try:
        print(json.dumps(build(p.parse_args())))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        sys.exit(f"PAL: {e}")
