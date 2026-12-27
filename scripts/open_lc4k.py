#!/usr/bin/env python3
"""Verilog/SystemVerilog to ispMACH 4000 JEDEC using the native Zig-LC4k kit."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_cpld_timing
import open_gal as gal
from open_gal import require

CATALOG = Path(__file__).resolve().parents[1] / "lib/open_lc4k.tsv"


def parts():
    with CATALOG.open() as f:
        return {r["part"]: r["layout"] for r in csv.DictReader(f, delimiter="\t")}


class Layout:
    ra = v8 = False
    pad_feedback = True

    def __init__(self, table):
        self.labels = dict(enumerate(table["pads"], 1))
        self.indices = {p: i for i, p in self.labels.items()}
        self.inputs = set(self.labels)
        self.outputs = {i for i, p in self.labels.items() if table["pads"][p] in ("io", "oe")}
        self.clocks = {i for i, p in self.labels.items() if table["pads"][p] == "clk"}
        self.hidden = set()
        self.count = table["fuses"]

    def assign_clocks(self, assignments):
        require(all(not falling for _, falling in assignments.values()), "use rising-edge clocks")
        self.clock_by_pin = {p: c for p, (c, _) in assignments.items()}

    def clock_name(self, pin):
        return self.labels[getattr(self, "clock_by_pin", {}).get(pin, self.clock)]

    def reserve_register(self, used):
        free = self.outputs - used
        require(free, "no free macrocell for buried register")
        pin = min(free)
        self.hidden.add(pin)
        return pin

    def pins(self, lines):
        result = {}
        for i, line in enumerate(lines.splitlines(), 1):
            text = line.partition("#")[0].strip()
            if not text:
                continue
            m = re.fullmatch(rf"set_io\s+({gal.ID}(?:\[\d+\])?)\s+([A-Za-z]?[1-9]\d{{0,2}})", text)
            require(m, f"line {i}: expected set_io PORT PAD")
            label = m[2].upper()
            require(label in self.indices, f"reserved or unavailable user pad {label}")
            pin = self.indices[label]
            require(m[1] not in result and pin not in result.values(), f"duplicate pad or port on line {i}")
            result[m[1]] = pin
        return result


def netlist(key, layout, truth, regs, signals, full, enables):
    def term(lits):
        return [str(len(lits))] + [
            ("+" if v > 0 else "-") + ("q" if abs(v) in regs else "p") + layout.labels[abs(v)]
            for v in lits
        ]

    lines = [key]
    for pin, value in sorted(truth.items()):
        inverted, terms = gal.cover(value, list(signals), full)
        row = [layout.labels[pin], layout.clock_name(pin) if pin in regs else "-"]
        if pin in layout.hidden:
            row.append("0")
        elif enables.get(pin, full) == full:
            row.append("1")
        else:
            oe = gal.enable_term(enables[pin], signals, full)
            require(oe, "permanently disabled output")
            row.extend(["2", *term(oe)])
        row.extend([str(int(inverted)), str(len(terms))])
        for literals in terms:
            row.extend(term(literals))
        lines.append(" ".join(row))
    return "\n".join(lines) + "\n"


def verify(decoded, layout, truth, regs, signals, full, enables):
    """Evaluate the disassembled JEDEC, including its feedback and OE paths."""
    sources = {("q" if p in regs else "p") + layout.labels[p]: mask for p, mask in signals.items()}

    def product(words):
        require(words and words.pop(0) == "[", "missing product")
        value = full
        while words and words[0] != "]":
            word = words.pop(0)
            if word == "0":
                value = 0
                continue
            require(word[0] in "+-" and word[1:] in sources, f"unrouted literal {word}")
            mask = sources[word[1:]]
            value &= mask if word[0] == "+" else mask ^ full
        require(words and words.pop(0) == "]", "truncated product")
        return value

    seen = set()
    for line in decoded.splitlines():
        words = line.split()
        require(len(words) >= 5 and words[0] == "pad", f"unexpected readback: {line[:180]}")
        _, label, clock, mode, *words = words
        pin = layout.indices.get(label)
        require(pin in truth and pin not in seen, f"unexpected active pad {label}")
        seen.add(pin)
        require(clock == (layout.clock_name(pin) if pin in regs else "-"), f"clock mismatch on {label}")
        if pin in layout.hidden:
            require(mode == "input_only", f"buried register drives {label}")
        else:
            require(mode in ("output_only", "from_orm_active_high"), f"invalid output mode on {label}")
            oe = full if mode == "output_only" else product(words)
            require(oe == enables.get(pin, full), f"enable mismatch on {label}")
        require(words and words[0] in ("positive", "negative"), "missing polarity")
        invert = words.pop(0) == "negative"
        value = 0
        while words:
            value |= product(words)
        require(value ^ (full if invert else 0) == truth[pin], f"logic mismatch on {label}")
    require(seen == set(truth), "missing active macrocell")


def verify_groups(decoded, layout, groups):
    # Partition the independent disassembly by physical macrocell. Each group
    # still checks its full set of pins and rejects missing or duplicate rows.
    owner = {pin: i for i, group in enumerate(groups) for pin in group[0]}
    rows = [[] for _ in groups]
    for line in decoded.splitlines():
        words = line.split()
        require(len(words) >= 2 and layout.indices.get(words[1]) in owner, f"unexpected readback: {line[:180]}")
        rows[owner[layout.indices[words[1]]]].append(line)
    for subset, group in zip(rows, groups):
        verify("\n".join(subset), layout, *group)


def check_jed(image, key, count):
    """Check physical dimensions and both JEDEC checksums independently."""
    require(image.startswith(b"\x02" + key.encode() + b" "), "JEDEC device mismatch")
    body, end, code = image.partition(b"\x03")
    require(end and re.fullmatch(rb"[0-9A-Fa-f]{4}\s*", code) and
            (sum(body) + 3) & 65535 == int(code, 16), "JEDEC transmission checksum")
    fields = [v.strip() for v in body.split(b"*")[1:] if v.strip()]
    qty = re.search(r"(\d+)$", key)[1]
    expected = [b"QP" + qty.encode(), f"QF{count}".encode(), b"G0", b"F0"]
    require(len(fields) == 6 and fields[:4] == expected and fields[4].startswith(b"L0\n"),
            "wrong JEDEC geometry, security or fuse range")
    bits = b"".join(fields[4][2:].split())
    require(len(bits) == count and set(bits) <= {48, 49}, "truncated JEDEC")
    checksum = sum(int(bits[i:i+8][::-1], 2) for i in range(0, count, 8)) & 65535
    require(fields[5] == f"C{checksum:04X}".encode(), "JEDEC fuse checksum")


def timing(part, raw, layout, pins, target=None):
    """Static timing of the disassembled image. The order code always holds the speed grade."""
    device, speed = re.match(r"(LC4\d{3}[A-Z]+)-(\d+)", part).groups()
    # Lattice writes 7.5 ns as 75, and as 7 in the ZE series.
    delays, info, note = open_cpld_timing.grade(device, speed)
    ports = {layout.labels[pin]: port for port, pin in pins.items()}
    hidden = {layout.labels[pin] for pin in layout.hidden}
    active = {line.split()[1] for line in raw.splitlines()}
    names = {label: ports.get(label, f"buried register {label}") for label in active | set(ports)}
    outputs = {label: ports[label] for label in active - hidden}
    blocks = int(device[3:6]) // 16  # LC4128 has 128 macrocells, 16 to a logic block
    return open_cpld_timing.analyse(
        open_cpld_timing.lc4k(raw, names, outputs, delays, blocks), info, note,
        ["3.3 V LVCMOS pads and slow output slew, as the image sets them"], target)


def build(args):
    part = args.device.upper()
    key = parts().get(part)
    require(key, "choose an exact ispMACH 4000 part")
    kit = args.toolchain.resolve()
    exe = kit / ("lr-lc4k.exe" if sys.platform == "win32" else "lr-lc4k")
    table = json.loads((kit / "pads.json").read_bytes())[key]
    layout = Layout(table)
    pins = layout.pins(args.pcf.read_text(encoding="utf-8-sig"))
    groups = gal.mapped(gal.synthesize(args), pins, layout, {}, grouped=True)
    text = key + "\n" + "".join(netlist(key, layout, *group).partition("\n")[2] for group in groups)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "netlist").write_bytes(text.encode())
        result = subprocess.run([exe], cwd=root, capture_output=True, timeout=90)
        raw = result.stderr.decode("utf8", errors="replace")
        (args.out / "readback.txt").write_bytes(raw.encode())
        require(result.returncode == 0, f"ispMACH fit or readback failed: {raw[:350]}")
        image = (root / "image.jed").read_bytes()
    check_jed(image, key, layout.count)
    verify_groups(raw, layout, groups)
    speed, analysis = timing(part, raw, layout, pins, getattr(args, "mhz", None))
    report = dict(part=part, layout=key, fuses=layout.count, status="unverified",
                  registers=len(layout.clock_by_pin), buried_registers=len(layout.hidden),
                  clocks=sorted({layout.labels[c] for c in layout.clock_by_pin.values()}),
                  truth_tables=len(groups),
                  combinations=sum(group[3].bit_length() for group in groups), pins={k: layout.labels[v] for k, v in pins.items()},
                  sha256=hashlib.sha256(image).hexdigest(), estimated_mhz=speed, timing=analysis)
    if speed is None:
        del report["estimated_mhz"]
    (args.out / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="ascii")
    with (args.out / "design.jed").open("xb") as out:
        out.write(image)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True)
    parser.add_argument("--top", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--pcf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--mhz", type=open_cpld_timing.target_mhz,
                        help="refuse to write an image that is estimated to be slower")
    try:
        print(json.dumps(build(parser.parse_args())))
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as e:
        sys.exit(f"ispMACH: {e}")
