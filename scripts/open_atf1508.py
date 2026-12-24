#!/usr/bin/env python3
"""ATF1508AS-series Verilog to JEDEC through a pin-compatible MAX intermediate."""
import argparse
import ast
import csv
from functools import lru_cache
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import open_gal as gal
from open_gal import require

LIB = HERE.parent / "lib"


def parts():
    with (LIB / "open_atf1508.tsv").open() as f:
        return {r["part"]: r for r in csv.DictReader(f, delimiter="\t")}


def resolve_yosys(explicit=None):
    if explicit:
        return explicit
    for candidate in (os.environ.get("YOSYS"), "/opt/fpgaflow/yosys-nexus/bin/yosys"):
        if candidate and Path(candidate).is_file():
            return candidate
    return shutil.which("yosys") or "yosys"


def equation(expr, values, full):
    """Evaluate the supported subset of decoded CUPL as bit-parallel truth tables."""
    def walk(node):
        if isinstance(node, ast.Name):
            if node.id not in values:
                raise ValueError(f"unknown symbol {node.id}")
            return values[node.id]
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.attr == "io":
            key = f"{node.value.id}.io"
            if key not in values:
                raise ValueError(f"unexpected bidirectional reference {key}")
            return values[key]
        if isinstance(node, ast.Constant) and node.value in (0, 1):
            return full if node.value else 0
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            return full ^ walk(node.operand)
        if isinstance(node, ast.BinOp):
            a, b = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.BitAnd):
                return a & b
            if isinstance(node.op, ast.BitOr):
                return a | b
            if isinstance(node.op, ast.BitXor):
                return a ^ b
        raise ValueError("unsupported expression in readback")
    expr = expr.replace("'b'", "").replace("$", "^").replace("!", "~").replace("#", "|")
    return walk(ast.parse(" ".join(expr.split()), mode="eval").body)


def mapped(module, pins):
    """Extract bit-parallel truth tables, registers, enables, clocks, resets and presets."""
    buffers = {}
    inputs, outputs, drivers, regs = {}, {}, {}, {}
    count = 0
    bidirectional = set()
    for name, port in module["ports"].items():
        inout = port["direction"] == "inout"
        require(port["direction"] in ("input", "output") or inout, "unsupported port direction")
        for j, bit in enumerate(port["bits"]):
            index = port.get("offset", 0) + (len(port["bits"]) - 1 - j if port.get("upto") else j)
            key = name if len(port["bits"]) == 1 and "offset" not in port else f"{name}[{index}]"
            require(key in pins, f"missing pin for {key}")
            count += 1
            pin = pins[key]
            if port["direction"] == "output" or inout:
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
    regpins = {}
    buried = []
    next_buried = -1
    for bit in regs:
        matches = [p for p, b in outputs.items() if b == bit and p not in bidirectional]
        if not matches:
            regpins[bit] = next_buried
            buried.append(next_buried)
            outputs[next_buried] = bit
            next_buried -= 1
        else:
            require(len(matches) == 1, "each register must drive at most one top-level pin directly")
            regpins[bit] = matches[0]
    for bit, val in init_bits.items():
        require(bit in regpins, "explicit register startup state is unsupported")
        require(val == 0, "ATF1508 registers power up LOW (0); explicit initial value 1 is unsupported")
    sources = {**inputs, **regpins}
    variables = sorted(set(sources.values()))
    if len(variables) > 22:
        # Per-output cone evaluation when total variables exceed 22 (no buried-state permutation search needed when <=22 per cone).
        require(not buried, "designs with >22 total variables and buried registers are unsupported on ATF1508")
        per_out = {}
        bit_by_pin = {p: b for p, b in outputs.items()}
        direct_clk_pins = set()
        for pin in sorted(outputs):
            bit = bit_by_pin[pin]
            is_reg = regpins.get(bit) == pin
            d_root = regs[bit]["D"] if is_reg else bit
            roots = [d_root]
            if pin in oe_bits:
                roots.append(oe_bits[pin])
            if is_reg:
                info = regs[bit]
                roots.append(info["C"])
                if info["ar"] is not None:
                    roots.append(info["ar"])
                if info["as_"] is not None:
                    roots.append(info["as_"])
                if info["C"] in inputs and not info["falling"]:
                    direct_clk_pins.add(inputs[info["C"]])
                else:
                    direct_clk_pins.add(None)
            leaves = gal._collect_cone_leaves(roots, sources, drivers, pin)
            loc_src = {b: sources[b] for b in leaves}
            ev, loc_sigs, loc_full = gal.gate_evaluator(loc_src, drivers)
            t_val = ev(d_root)
            oe_val = ev(oe_bits[pin]) if pin in oe_bits else loc_full
            ar_val = as_val = ck_val = 0
            if is_reg:
                info = regs[bit]
                ck_val = ev(info["C"]) ^ (loc_full if info["falling"] else 0)
                require(ck_val not in (0, loc_full), "register clock is constant")
                if info["ar"] is not None:
                    ar_val = ev(info["ar"]) ^ (loc_full if info["ar_inv"] else 0)
                    require(ar_val != loc_full, "register is held in asynchronous reset")
                if info["as_"] is not None:
                    as_val = ev(info["as_"]) ^ (loc_full if info["as_inv"] else 0)
                    require(as_val != loc_full, "register is held in asynchronous preset")
            ev.cache_clear()
            per_out[pin] = (t_val, loc_sigs, loc_full, oe_val, ar_val, as_val, ck_val)
        clock = next(iter(direct_clk_pins)) if len(direct_clk_pins) == 1 else None
        return (per_out, set(regpins.values()), None, None, clock,
                None, None, None, None, buried, bidirectional)
    evaluate, signals, full = gal.gate_evaluator(sources, drivers)

    enables = {pin: evaluate(bit) for pin, bit in oe_bits.items()}
    resets, presets, reg_clocks = {}, {}, {}
    direct_clk_pins = set()
    for bit, info in regs.items():
        var = regpins[bit]
        ck_mask = evaluate(info["C"]) ^ (full if info["falling"] else 0)
        require(ck_mask not in (0, full), "register clock is constant")
        reg_clocks[var] = ck_mask
        if info["C"] in inputs and not info["falling"]:
            direct_clk_pins.add(inputs[info["C"]])
        else:
            direct_clk_pins.add(None)
        if info["ar"] is not None:
            mask = evaluate(info["ar"]) ^ (full if info["ar_inv"] else 0)
            require(mask != full, "register is held in asynchronous reset")
            if mask:
                resets[var] = mask
        if info["as_"] is not None:
            mask = evaluate(info["as_"]) ^ (full if info["as_inv"] else 0)
            require(mask != full, "register is held in asynchronous preset")
            if mask:
                presets[var] = mask
    clock = next(iter(direct_clk_pins)) if len(direct_clk_pins) == 1 else None
    truth = {var: evaluate(regs[bit]["D"] if regpins.get(bit) == var else bit)
             for var, bit in outputs.items()}
    return (truth, set(regpins.values()), signals, full, clock,
            enables, resets, presets, reg_clocks, buried, bidirectional)


def canonical(raw, layout, part, package):
    """Check converter records and rewrite the title and transport checksum."""
    body, tail = raw.split(b"\x03")
    require(body.startswith(b"\x02JEDEC file for: ATF1508AS\r\n") and tail.strip() == b"0000",
            "unexpected converter header or trailer")
    bits = [0] * layout.count
    lines = [r.strip() for r in body.decode("ascii").split("*")[1:] if r.strip()]
    require(lines[:3] == ["QF74136", f"QP{package[4:]}", "F0"], "wrong fuse or pin count")
    end = 0
    for line in lines[3:-1]:
        if line.startswith("NOTE"):
            continue
        m = re.fullmatch(r"L(\d+)\s+([01\s]+)", line)
        require(m, "unexpected JEDEC field")
        start = int(m[1])
        data = "".join(m[2].split())
        require(end <= start and start + len(data) <= layout.count, "invalid fuse range")
        end = start + len(data)
        bits[start:end] = map(int, data)
    require(end == layout.count and lines[-1] == f"C{gal.checksum(bits):04X}", "bad fuse checksum")
    require(bits[74082] == 0 and bits[74114:74118] == [1] * 4, "unexpected global or JTAG configuration")
    # max7000dump classifies a .jed containing the source EPM part in
    # its comment as a MAX input. Keep only the actual target in the title.
    header = f"JEDEC file for: ATF1508AS\nLogicRook {part} {package}\n"
    raw = gal.jedec(layout, part, bits, header=header)
    require(gal.decode(raw, layout) == bits, "JEDEC round trip failed")
    return raw


def _eval_helpers(comb_nodes, base_values, full):
    """Evaluate buried combinational macrocell/foldback equations in dependency order."""
    values = dict(base_values)
    pending = dict(comb_nodes)
    while pending:
        progressed = False
        for name, expr in list(pending.items()):
            try:
                values[name] = equation(expr, values, full)
            except ValueError as exc:
                if str(exc).startswith("unknown symbol "):
                    continue
                raise
            del pending[name]
            progressed = True
        if not progressed:
            return None
    return values


def check_equations(report, truth, regs, signals, full, clock,
                    enables=None, resets=None, presets=None, reg_clocks=None,
                    buried=None, bidirectional=None):
    enables = enables or {}
    resets = resets or {}
    presets = presets or {}
    buried = list(buried or ())
    bidirectional = set(bidirectional or ())
    require("decode: DECODED" in report and "pins not covered: none" in report, "incomplete ATF readback")
    _, sep, text = report.partition("equations:")
    require(sep, "missing equations")
    pin_ids = ({p for entry in truth.values() for p in entry[1] if p > 0} | {p for p in truth if p > 0}
               if signals is None else {p for p in signals if p > 0} | {p for p in truth if p > 0})
    pin_regs = {p for p in regs if p > 0}
    pin_truth = {p: t for p, t in truth.items() if p > 0}
    eqs = {}
    nodes = set()
    for stmt in text.split(";"):
        stmt = stmt.strip()
        if not stmt:
            continue
        pin = re.fullmatch(r"PIN (\d+) = p(\d+)", stmt)
        if pin:
            require(pin[1] == pin[2] and int(pin[1]) in pin_ids, "unexpected pad assignment")
            continue
        node = re.fullmatch(r"PINNODE \d+ = ((?:nmc|fmc)\d+)", stmt)
        if node:
            nodes.add(node[1])
            continue
        m = re.fullmatch(r"((?:p|nmc|fmc)\d+(?:\.\w+)?)\s*=\s*(.*)", stmt, re.S)
        require(m and m[1] not in eqs, "unsupported or duplicate equation")
        eqs[m[1]] = m[2]

    # Classify equations by owner name.
    by_owner = {}
    for lhs, rhs in eqs.items():
        owner, _, suffix = lhs.partition(".")
        if owner.startswith(("nmc", "fmc")):
            require(owner in nodes, f"undeclared node {owner}")
        else:
            require(int(owner[1:]) in pin_truth, f"unexpected output {owner}")
        by_owner.setdefault(owner, {})[suffix] = rhs

    comb_nodes = {}
    reg_nodes = {}
    for owner, parts_map in by_owner.items():
        if not owner.startswith(("nmc", "fmc")):
            continue
        if "d" in parts_map or "t" in parts_map:
            require("" not in parts_map and ("d" not in parts_map or "t" not in parts_map),
                    f"malformed buried register {owner}")
            reg_nodes[owner] = parts_map
        else:
            require(set(parts_map) == {""}, f"unexpected suffix on combinational node {owner}")
            comb_nodes[owner] = parts_map[""]

    # A register behind an enable from logic sits in a node of its own, and the pin repeats it.
    moved = {}
    if signals is not None:
        for p in sorted(pin_regs):
            expr = by_owner.get(f"p{p}", {}).get("")
            if expr is None:
                continue
            names = set(re.findall(r"(?:nmc|fmc|p)\d+", expr))
            require(len(names) == 1 and names <= reg_nodes.keys() - moved.keys(), f"unexpected equation for p{p}")
            level = equation(expr, {name: 1 for name in names}, 3)
            require(level in (1, 2), f"unexpected equation for p{p}")
            moved[names.pop()] = p, level == 2
    pin_regs -= {p for p, _ in moved.values()}
    require(len(reg_nodes) == len(buried) + len(moved),
            f"buried register count mismatch: got {len(reg_nodes)}, expected {len(buried) + len(moved)}")
    require(len(buried) <= 6, "too many buried registers for exhaustive state-name matching")

    def clock_expected(var):
        if reg_clocks is not None:
            return reg_clocks[var]
        return signals[clock]

    def verify_binding(binding):
        binding = {**moved, **binding}
        # These pads can float, so no equation may take the register from them.
        hidden = {p for p, _ in moved.values()}
        base = {f"p{p}": t for p, t in signals.items() if p > 0 and p not in hidden}
        for p in bidirectional:
            base[f"p{p}.io"] = signals[p]
        for node_name, (var, inv) in binding.items():
            base[node_name] = signals[var] ^ (full if inv else 0)
        values = _eval_helpers(comb_nodes, base, full)
        if values is None:
            return False
        # Verify every buried register equation.
        for node_name, parts_map in reg_nodes.items():
            var, inv = binding[node_name]
            q_val = base[node_name]
            d_exp = truth[var] ^ (full if inv else 0)
            ar_exp = presets.get(var, 0) if inv else resets.get(var, 0)
            ap_exp = resets.get(var, 0) if inv else presets.get(var, 0)
            if "ck" not in parts_map or equation(parts_map["ck"], values, full) != clock_expected(var):
                return False
            if "d" in parts_map:
                if equation(parts_map["d"], values, full) != d_exp:
                    return False
            else:
                if equation(parts_map["t"], values, full) != (d_exp ^ q_val):
                    return False
            allowed = {"d", "t", "ck", "ar", "ap", "as", "ce"}
            if not set(parts_map) <= allowed:
                return False
            if equation(parts_map.get("ar", "0"), values, full) != ar_exp:
                return False
            preset_expr = parts_map.get("ap", parts_map.get("as", "0"))
            if "ap" in parts_map and "as" in parts_map:
                return False
            if equation(preset_expr, values, full) != ap_exp:
                return False
            if equation(parts_map.get("ce", "1"), values, full) != full:
                return False
        # Verify every pin output equation.
        for p, t in pin_truth.items():
            owner = f"p{p}"
            parts_map = by_owner.get(owner)
            if not parts_map:
                if enables.get(p, full) == 0:
                    continue  # The pin never drives.
                return False
            if p in pin_regs:
                allowed = {"d", "t", "ck", "ar", "ap", "as", "ce", "oe"}
                if not set(parts_map) <= allowed or ("d" in parts_map) == ("t" in parts_map):
                    return False
                if "ck" not in parts_map or equation(parts_map["ck"], values, full) != clock_expected(p):
                    return False
                if "d" in parts_map:
                    if equation(parts_map["d"], values, full) != t:
                        return False
                else:
                    if equation(parts_map["t"], values, full) != (t ^ signals[p]):
                        return False
                if equation(parts_map.get("ar", "0"), values, full) != resets.get(p, 0):
                    return False
                if "ap" in parts_map and "as" in parts_map:
                    return False
                if equation(parts_map.get("ap", parts_map.get("as", "0")), values, full) != presets.get(p, 0):
                    return False
                if equation(parts_map.get("ce", "1"), values, full) != full:
                    return False
            else:
                allowed = {"", "oe"}
                if "" not in parts_map or not set(parts_map) <= allowed:
                    return False
                # For a moved register t is its next value, and its node above has been compared with it.
                if equation(parts_map[""], values, full) != (signals[p] if p in hidden else t):
                    return False
            if equation(parts_map.get("oe", "1"), values, full) != enables.get(p, full):
                return False
        return True

    if signals is None:
        # Per-output cone verification (>22 total variables).
        require(not reg_nodes, "unexpected buried registers")
        for p, (t_val, loc_sigs, loc_full, oe_val, ar_val, as_val, ck_val) in truth.items():
            base = {f"p{k}": v for k, v in loc_sigs.items() if k > 0}
            for bp in bidirectional:
                if bp in loc_sigs:
                    base[f"p{bp}.io"] = loc_sigs[bp]
            values = _eval_helpers(comb_nodes, base, loc_full)
            require(values is not None, "combinational helper cycle")
            parts_map = by_owner.get(f"p{p}")
            require(parts_map is not None, f"missing output p{p}")
            if p in pin_regs:
                require("ck" in parts_map and equation(parts_map["ck"], values, loc_full) == ck_val, "clock mismatch")
                if "d" in parts_map:
                    require(equation(parts_map["d"], values, loc_full) == t_val, "data mismatch")
                else:
                    require(equation(parts_map["t"], values, loc_full) == (t_val ^ loc_sigs[p]), "toggle mismatch")
                require(equation(parts_map.get("ar", "0"), values, loc_full) == ar_val, "ar mismatch")
                require(equation(parts_map.get("ap", parts_map.get("as", "0")), values, loc_full) == as_val, "as mismatch")
                require(equation(parts_map.get("ce", "1"), values, loc_full) == loc_full, "ce mismatch")
            else:
                require("" in parts_map and equation(parts_map[""], values, loc_full) == t_val, "comb mismatch")
            require(equation(parts_map.get("oe", "1"), values, loc_full) == oe_val, "oe mismatch")
        return
    node_names = sorted(reg_nodes.keys() - moved.keys())
    if not node_names:
        require(verify_binding({}), "readback mismatch")
        return
    for perm in itertools.permutations(buried):
        for pols in itertools.product((False, True), repeat=len(node_names)):
            binding = {nm: (var, inv) for nm, var, inv in zip(node_names, perm, pols)}
            if verify_binding(binding):
                return
    raise ValueError("readback mismatch")


# OE2/GCLK2 pads, Microchip DS20006682A and DS20006575A. GCLK1 is in the catalog.
GCLK2 = {"PLCC84": 2, "TQFP100": 90, "PQFP100": 92}


def _timing(code, row, report):
    """Timing bound from the decoded equations. max7000dump copies the fast slew setting of the map."""
    import open_spld_timing
    _, spec = open_spld_timing.lookup_part(code)
    gclk = {f"(p{row['clock']})", f"(p{GCLK2.get(row['package'])})"}
    fanin, extra, controls = {}, {}, {k: {} for k in ("oe", "ck", "rst")}
    registers, pads = set(), set()
    for stmt in report.partition("equations:")[2].split(";"):
        m = re.fullmatch(r"((?:p|nmc|fmc)\d+)(?:\.(\w+))?\s*=\s*(.*)", stmt.strip(), re.S)
        if not m:
            continue
        owner, suffix, rhs = m[1], m[2] or "", " ".join(m[3].split())
        sources = set(re.findall(r"\b(?:p|nmc|fmc)\d+\b", rhs))
        pads |= set(re.findall(r"\b(p\d+)\.io\b", rhs))
        if suffix in ("", "d", "t"):
            fanin.setdefault(owner, set()).update(sources | ({owner} if suffix == "t" else set()))
            if suffix:
                registers.add(owner)
            # A macrocell has five product terms. More come from a chain of parallel expanders.
            terms = rhs.replace("# ('b'0)", "").count("#") + 1
            extra[owner] = -(-max(0, terms - 5) // 5) * (spec["tpexp_ns"] if spec else 0.0)
        elif suffix == "ck":
            # Any clock that is not plainly on a global clock pad has the longer product-term delay.
            if re.sub(r"\(+(p\d+)\)+", r"(\1)", rhs) not in gclk:
                controls["ck"][owner] = sources
        elif suffix in ("ar", "ap", "as"):
            controls["rst"].setdefault(owner, set()).update(sources)
        elif suffix == "oe":
            controls["oe"][owner] = sources
    outputs = {n for n in fanin if n.startswith("p")}
    return open_spld_timing.estimate_timing(
        code, fanin, registers, outputs, extra_delay_by_node=extra, enable_fanin=controls["oe"],
        reset_fanin=controls["rst"], clock_fanin=controls["ck"], pad_feedback=pads)


def build(args):
    code = args.device.upper()
    row = parts().get(code)
    require(row, "choose an exact supported ATF1508AS-series package")
    prefix = args.toolchain.resolve(strict=True)
    repo = prefix / "max7000"
    with (LIB / "open_atf1508_lock.tsv").open() as f:
        revision = next(csv.DictReader(f, delimiter="\t"))["revision"]
    require(subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip() == revision,
            "wrong max7000 revision")
    decoder = repo / "src/max7000dump"
    pins = gal.read_pins(args.pcf.read_text(encoding="utf-8-sig"))
    layout = SimpleNamespace(count=74136, ra=False, v8=False)
    yosys = resolve_yosys(getattr(args, "yosys", None))
    args.yosys = yosys
    (truth, regs, signals, full, clock,
     enables, resets, presets, reg_clocks, buried, bidirectional) = mapped(gal.synthesize(args), pins)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pinfile = work / "pins.tsv"
        pinfile.write_text("".join(f"{k} {v}\n" for k, v in pins.items()))
        pof, jed = work / "map.pof", work / "design.jed"
        subprocess.run([sys.executable, "-I", "-B", HERE / "open_intel_max.py", "build",
                        "--work", prefix, "--device", row["mapping"], "--pins", pinfile,
                        "--top", args.top, "--yosys", yosys, "--out", pof, "--atf1508", *args.source],
                       check=True, timeout=180)
        target = "ATF1508ASV" if "ASV" in row["device"] else "ATF1508AS"
        subprocess.run([decoder, "pof2jed", pof, jed, "--part", target], check=True, timeout=60)
        raw = canonical(jed.read_bytes(), layout, code, row["package"])
        jed.write_bytes(raw)
        report = subprocess.check_output([decoder, "decode", jed, "--package", row["package"]],
                                         text=True, timeout=60)
        check_equations(report, truth, regs, signals, full, clock,
                        enables=enables, resets=resets, presets=presets,
                        reg_clocks=reg_clocks, buried=buried, bidirectional=bidirectional)
    est_mhz, timing = _timing(code, row, report)
    combinations = (sum(entry[2].bit_length() for entry in truth.values())
                    if signals is None else full.bit_length())
    result = dict(part=code, package=row["package"], pins=pins,
                  registers=sorted(p for p in regs if p > 0),
                  buried_registers=len(buried),
                  bidirectional=sorted(bidirectional),
                  clock=clock, combinations=combinations, fuses=layout.count,
                  sha256=hashlib.sha256(raw).hexdigest(), timing=timing, status="unverified")
    if est_mhz is not None:
        result["estimated_mhz"] = est_mhz
    if signals is None:
        result["truth_tables"] = len(truth)
    (args.out / "readback.txt").write_text(report, encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    (args.out / "design.jed").write_bytes(raw)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--toolchain", type=Path, default=Path.home() / ".local/share/logicrook/atf1508")
    p.add_argument("--device", required=True)
    p.add_argument("--source", type=Path, action="append", required=True)
    p.add_argument("--pcf", type=Path, required=True)
    p.add_argument("--top", required=True)
    p.add_argument("--yosys", default=None)
    p.add_argument("--out", type=Path, required=True)
    try:
        print(json.dumps(build(p.parse_args())))
    except (ValueError, KeyError, OSError, SyntaxError, subprocess.SubprocessError) as exc:
        sys.exit(f"ATF1508: {exc}")
