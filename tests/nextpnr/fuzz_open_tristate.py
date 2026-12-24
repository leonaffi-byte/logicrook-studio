#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Randomized equivalence fuzzer for scripts/open_tristate.py.

Generates synthesizable Verilog designs across 18 tri-state feature families, runs each through:
  1. open_tristate.resolve(..., verilog=True) -> compare gold vs resolved.v in Icarus with === (z included)
  2. open_tristate.resolve(..., verilog=False) -> downstream driver pipeline
     (hierarchy -check -top top; proc; flatten; tribuf [-logic]; opt_clean; check -assert;
      synth -flatten -noabc -top top) -> compare gold vs synth.v in Icarus with === (z included)

Exclusion of undefined inputs (contention and reading floating nets into logic):
  - Multi-driver outputs/inouts are generated with mutually exclusive enables.
  - Internal buses (inside=True) are generated with mutually exclusive, exhaustive enables (exactly one driver on).
  - Sequential designs never latch an inout port directly, so a probe instance without external drivers stays
    cycle-accurate with gold.
  - For every test vector, the testbench runs two phases:
      Phase 1 (ext_en = 0, external bus floating): checks all inout pins with === (catching spurious drives
        where gold floats) and checks outputs whenever no inout bit read by logic is floating.
      Phase 2a/2b (ext_en[k] = (io_probe[k] === 1'bz), ext_val = pat and ~pat): externally drives every inout
        bit left floating by gold with both 0 and 1, never driving any bit gold drives (zero contention, zero
        floating nets read by logic), and checks all inout and output pins with ===.
  - Any individual gold bit that is 1'bx is skipped and counted.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
import inspect
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_tristate as T


def find_tool(name, *fallback):
    for base in (os.environ.get("FPGAFLOW_TOOLCHAIN"), ROOT / "toolchain", ROOT.parents[1] / "toolchain"):
        if base:
            for suffix in (".exe", ""):
                path = Path(base, "bin", name + suffix)
                if path.is_file():
                    return str(path)
    return next((found for n in (name, *fallback) if (found := shutil.which(n))), name)


def find_simcells(yosys_exe):
    candidates = []
    yp = Path(yosys_exe)
    if yp.is_file():
        candidates.append(yp.resolve().parent.parent / "share" / "yosys" / "simcells.v")
    for base in (os.environ.get("FPGAFLOW_TOOLCHAIN"), ROOT / "toolchain", ROOT.parents[1] / "toolchain"):
        if base:
            candidates.append(Path(base) / "share" / "yosys" / "simcells.v")
    candidates.extend([Path("/usr/share/yosys/simcells.v"), Path("/usr/local/share/yosys/simcells.v")])
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


@dataclass
class Port:
    name: str
    direction: str  # "input", "output", "inout"
    width: int
    hi: int
    lo: int
    signed: bool = False
    is_reg: bool = False
    is_clk: bool = False
    read_by_dut: bool = False
    unused: bool = False

    def decl(self):
        kind = ""
        if self.direction == "output" and self.is_reg:
            kind = " reg"
        sgn = " signed" if self.signed else ""
        if self.width == 1 and self.hi == 0 and self.lo == 0:
            rng = ""
        else:
            rng = f" [{self.hi}:{self.lo}]"
        return f"{self.direction}{kind}{sgn}{rng} {self.name}"

    def bit(self, logical_idx):
        """Return Verilog bit expression for logical LSB-based index 0..width-1."""
        if self.width == 1 and self.hi == 0 and self.lo == 0:
            return self.name
        if self.hi >= self.lo:
            return f"{self.name}[{self.lo + logical_idx}]"
        return f"{self.name}[{self.lo - logical_idx}]"

    def slc(self, hi_log, lo_log):
        """Return Verilog slice expression for logical indices hi_log down to lo_log."""
        if hi_log == lo_log:
            return self.bit(lo_log)
        if self.hi >= self.lo:
            return f"{self.name}[{self.lo + hi_log}:{self.lo + lo_log}]"
        return f"{self.name}[{self.lo - hi_log}:{self.lo - lo_log}]"


@dataclass
class Design:
    seed: int
    kind: str
    verilog: str
    ports: list
    inside: bool = False
    bidirectional: bool = False
    sequential: bool = False


def make_port(rng, name, direction, width, signed=False, is_reg=False, read_by_dut=False, unused=False, allow_offset=True):
    if width == 1:
        if allow_offset and rng.random() < 0.2:
            off = rng.randint(1, 4)
            return Port(name, direction, 1, off, off, signed, is_reg, False, read_by_dut, unused)
        return Port(name, direction, 1, 0, 0, signed, is_reg, False, read_by_dut, unused)
    mode = rng.choice(("desc0", "desc_off", "asc0", "asc_off")) if allow_offset else "desc0"
    if mode == "desc0":
        hi, lo = width - 1, 0
    elif mode == "desc_off":
        lo = rng.randint(1, 4)
        hi = lo + width - 1
    elif mode == "asc0":
        hi, lo = 0, width - 1
    else:
        hi = rng.randint(1, 4)
        lo = hi + width - 1
    return Port(name, direction, width, hi, lo, signed, is_reg, False, read_by_dut, unused)


def z_lit(rng_or_width, width=None, signed=False):
    if isinstance(rng_or_width, int):
        w = rng_or_width
        if width is not None:
            signed = bool(width)
        rng = None
    else:
        rng, w = rng_or_width, width
    s = "s" if signed else ""
    if rng is not None:
        choice = rng.random()
        if choice < 0.12:
            return f"{w}'{s}b" + "Z" * w
        if choice < 0.22 and not signed:
            return f"{w}'b" + "?" * w
        if choice < 0.30 and w == 4 and not signed:
            return "4'hz"
        if choice < 0.36 and w >= 2:
            return f"{w}'{s}b" + "z" * (w // 2) + "_" + "z" * (w - w // 2)
    return f"{w}'{s}b" + "z" * w


def const_lit(rng, width, signed=False):
    val = rng.randrange(1 << width)
    s = "s" if signed else ""
    return f"{width}'{s}b{val:0{width}b}"


def partial_z_expr(rng, width, src_exprs, signed=False):
    """Build a width-bit expression with at least one z bit and at least one non-z bit (if width > 1)."""
    if width == 1:
        return z_lit(1, signed)
    # Decide per-bit whether z, constant, or from src
    z_positions = set(rng.sample(range(width), rng.randint(1, width - 1)))
    parts = []
    # Build MSB to LSB
    i = width - 1
    while i >= 0:
        if i in z_positions and rng.random() < 0.5:
            # Group consecutive literals (possibly mixed 0/1/z!)
            bits = []
            while i >= 0 and (i in z_positions or rng.random() < 0.35):
                if i in z_positions:
                    bits.append("z")
                else:
                    bits.append(rng.choice(("0", "1")))
                i -= 1
            parts.append(f"{len(bits)}'b{''.join(bits)}")
        elif i in z_positions:
            parts.append("1'bz")
            i -= 1
        else:
            src = rng.choice(src_exprs)
            if isinstance(src, Port):
                parts.append(src.bit(i % src.width))
            else:
                parts.append(f"({src})")
            i -= 1
    expr = parts[0] if len(parts) == 1 else "{" + ", ".join(parts) + "}"
    return f"$signed({expr})" if signed else expr


def fit_expr(expr, from_w, to_w, signed=False):
    """Resize/adapt an expression of width from_w to to_w."""
    if from_w == to_w:
        return f"$signed({expr})" if signed else expr
    if from_w > to_w:
        # Take low to_w bits via wire/mask
        res = f"({expr} & {to_w}'h{(1 << to_w) - 1:x})"
    else:
        pad = to_w - from_w
        res = f"{{{pad}'b0, {expr}}}"
    return f"$signed({res})" if signed else res


def data_expr(rng, width, a: Port, b: Port = None, extra=None, signed=False):
    """Generate a simple combinational expression of width `width` using ports a (and optional b/extra)."""
    pool = [a.name if a.width == width else fit_expr(a.name, a.width, width)]
    pool.append(f"(~{pool[0]})")
    if width > 1:
        if a.width == width:
            pool.append("{" + f"{a.bit(0)}, {a.slc(width - 1, 1)}" + "}")
            pool.append("{" + f"{a.slc(width - 2, 0)}, {a.bit(width - 1)}" + "}")
        pool.append(f"({pool[0]} + {width}'d{rng.randint(1, 3)})")
    if b is not None:
        be = b.name if b.width == width else fit_expr(b.name, b.width, width)
        pool.append(f"({pool[0]} ^ {be})")
        pool.append(f"({pool[0]} & {be})")
        pool.append(f"({pool[0]} | {be})")
    if extra:
        pool.extend(extra)
    pool.append(const_lit(rng, width))
    chosen = rng.choice(pool)
    return f"$signed({chosen})" if signed else chosen


def cond_expr(rng, s: Port, a: Port = None):
    """Generate a 1-bit boolean condition from s (and occasionally a)."""
    opts = [s.bit(rng.randrange(s.width)), f"(~{s.bit(rng.randrange(s.width))})"]
    if s.width >= 2:
        val = rng.randrange(1 << s.width)
        opts.append(f"({s.name} == {s.width}'d{val})")
        opts.append(f"({s.name} != {s.width}'d{val})")
        opts.append(f"({s.bit(0)} & {s.bit(1)})")
        opts.append(f"({s.bit(0)} | {s.bit(1)})")
        opts.append(f"({s.bit(0)} ^ {s.bit(1)})")
    if a is not None and rng.random() < 0.3:
        opts.append(f"({s.bit(0)} ^ {a.bit(rng.randrange(a.width))})")
    return rng.choice(opts)


def maybe_add_unused(rng, ports, body_lines, prefix="u"):
    if rng.random() < 0.3:
        ports.append(make_port(rng, f"{prefix}_in", "input", rng.randint(1, 3), unused=True))
    if rng.random() < 0.25:
        p = make_port(rng, f"{prefix}_io", "inout", rng.randint(1, 2), unused=True)
        ports.append(p)
        if rng.random() < 0.6:
            body_lines.append(f"  assign {p.name} = {z_lit(p.width)};")


def wrap_module(ports, body_lines, extra_modules=()):
    header = ", ".join(p.decl() for p in ports)
    lines = list(extra_modules)
    lines.append(f"module top({header});")
    lines.extend(body_lines)
    lines.append("endmodule")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 18 Generator kinds
# ---------------------------------------------------------------------------

def gen_case_chain(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    iow = rng.randint(1, 3)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    b = make_port(rng, "b", "input", w)
    y = make_port(rng, "y", "output", w, is_reg=True)
    use_io = rng.random() < 0.55
    io = make_port(rng, "io", "inout", iow, is_reg=False, read_by_dut=use_io)
    ports = [s, a, b, y, io]
    body = []
    if use_io:
        body.append(f"  reg [{iow-1}:0] io_drv;")
        body.append(f"  always @* case ({s.name})")
        body.append(f"    {sw}'d0: io_drv = {fit_expr(a.name, w, iow)};")
        body.append(f"    default: io_drv = {z_lit(iow)};")
        body.append("  endcase")
        body.append("  assign io = io_drv;")
        extra = [fit_expr("io", iow, w)]
    else:
        body.append(f"  assign io = {z_lit(iow)};")
        extra = []

    style = rng.choice(("case_def", "case_nodef_pre", "casez", "casez_noz", "if_chain", "if_partial", "for_always"))
    if style == "case_def":
        body.append("  always @* case (s)")
        n_items = rng.randint(2, (1 << sw) - 1)
        vals = rng.sample(range(1 << sw), n_items)
        for v in vals:
            rhs = partial_z_expr(rng, w, [a, b]) if rng.random() < 0.35 else data_expr(rng, w, a, b, extra)
            body.append(f"    {sw}'d{v}: y = {rhs};")
        def_rhs = z_lit(rng, w) if rng.random() < 0.75 else partial_z_expr(rng, w, [a, b])
        body.append(f"    default: y = {def_rhs};")
        body.append("  endcase")
    elif style == "case_nodef_pre":
        # No default in case: either pre-assign z or cover all 2^sw entries
        if rng.random() < 0.5:
            body.append("  always @* begin")
            body.append(f"    y = {z_lit(rng, w)};")
            body.append("    case (s)")
            for v in rng.sample(range(1 << sw), rng.randint(1, (1 << sw) - 1)):
                rhs = partial_z_expr(rng, w, [a, b]) if rng.random() < 0.3 else data_expr(rng, w, a, b, extra)
                body.append(f"      {sw}'d{v}: y = {rhs};")
            body.append("    endcase")
            body.append("  end")
        else:
            body.append("  always @* case (s)")
            z_at = set(rng.sample(range(1 << sw), rng.randint(1, (1 << sw) - 1)))
            for v in range(1 << sw):
                if v in z_at:
                    rhs = z_lit(rng, w) if rng.random() < 0.6 else partial_z_expr(rng, w, [a, b])
                else:
                    rhs = data_expr(rng, w, a, b, extra)
                body.append(f"    {sw}'d{v}: y = {rhs};")
            body.append("  endcase")
    elif style == "casez":
        body.append("  always @* casez (s)")
        if sw == 2:
            pats = ["2'b1?", "2'b01"] if rng.random() < 0.5 else ["2'b?1", "2'b10"]
        else:
            pats = ["3'b1??", "3'b01?", "3'b001"]
        for p in pats:
            rhs = z_lit(rng, w) if rng.random() < 0.25 else (partial_z_expr(rng, w, [a, b]) if rng.random() < 0.3 else data_expr(rng, w, a, b, extra))
            body.append(f"    {p}: y = {rhs};")
        body.append(f"    default: y = {z_lit(rng, w)};")
        body.append("  endcase")
    elif style == "casez_noz":
        # casez with ? patterns but no floating y (still exercises FLOAT match + io)
        body.append("  always @* casez (s)")
        pats = ["2'b1?", "2'b01"] if sw == 2 else ["3'b1??", "3'b01?"]
        for p in pats:
            body.append(f"    {p}: y = {data_expr(rng, w, a, b, extra)};")
        body.append(f"    default: y = {data_expr(rng, w, a, b, extra)};")
        body.append("  endcase")
    elif style == "if_chain":
        has_else = rng.random() < 0.6
        body.append("  always @* begin")
        if not has_else:
            body.append(f"    y = {z_lit(rng, w)};")
        body.append(f"    if ({cond_expr(rng, s, a)}) y = {data_expr(rng, w, a, b, extra)};")
        for _ in range(rng.randint(1, 3)):
            rhs = z_lit(rng, w) if rng.random() < 0.35 else (partial_z_expr(rng, w, [a, b]) if rng.random() < 0.3 else data_expr(rng, w, a, b, extra))
            body.append(f"    else if ({cond_expr(rng, s, a)}) y = {rhs};")
        if has_else:
            body.append(f"    else y = {z_lit(rng, w) if rng.random() < 0.7 else partial_z_expr(rng, w, [a, b])};")
        body.append("  end")
    elif style == "for_always":
        body.append("  integer fi;")
        body.append("  always @* begin")
        body.append(f"    y = {z_lit(rng, w)};")
        body.append(f"    for (fi = 0; fi < {w}; fi = fi + 1) begin")
        y_i = f"{y.lo} + fi" if y.hi >= y.lo else f"{y.lo} - fi"
        a_i = f"{a.lo} + fi" if a.hi >= a.lo else f"{a.lo} - fi"
        y_el = f"y[{y_i}]" if not (y.width == 1 and y.hi == 0 and y.lo == 0) else "y"
        a_el = f"a[{a_i}]" if not (a.width == 1 and a.hi == 0 and a.lo == 0) else "a"
        body.append(f"      if ({s.bit(0)} ^ (fi[0] & {s.bit(1)})) {y_el} = {a_el};")
        body.append("    end")
        body.append("  end")
    else:  # if_partial: partial bit-slice updates on possibly offset/ascending y
        body.append("  always @* begin")
        body.append(f"    y = {z_lit(rng, w)};")
        for _ in range(rng.randint(2, 4)):
            lo = rng.randrange(w)
            hi = rng.randint(lo, w - 1)
            sw_p = hi - lo + 1
            rhs = z_lit(rng, sw_p) if rng.random() < 0.25 else data_expr(rng, sw_p, a, b)
            body.append(f"    if ({cond_expr(rng, s)}) {y.slc(hi, lo)} = {rhs};")
        body.append("  end")

    maybe_add_unused(rng, ports, body)
    return Design(seed, "case_chain", wrap_module(ports, body), ports)


def gen_nested_ternary(rng, seed):
    sw = rng.randint(2, 4)
    w = rng.randint(1, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    b = make_port(rng, "b", "input", w)
    y = make_port(rng, "y", "output", w)
    ports = [s, a, b, y]
    body = []

    def build(depth, force_z=False):
        if depth == 0:
            if force_z or rng.random() < 0.35:
                return z_lit(w) if rng.random() < 0.65 else partial_z_expr(rng, w, [a, b])
            return data_expr(rng, w, a, b)
        c = cond_expr(rng, s, a)
        left_z = force_z and rng.random() < 0.5
        right_z = force_z and not left_z
        t_br = build(depth - 1, left_z)
        f_br = build(depth - 1, right_z)
        return f"({c} ? {t_br} : {f_br})"

    # Optionally route through an intermediate tri-state wire (feeds only y!)
    if rng.random() < 0.45:
        body.append(f"  wire [{w-1}:0] mid1 = {build(rng.randint(1, 2), force_z=True)};")
        body.append(f"  wire [{w-1}:0] mid2 = {build(rng.randint(1, 2), force_z=False)};")
        body.append(f"  assign y = {cond_expr(rng, s)} ? mid1 : ({cond_expr(rng, s)} ? mid2 : {z_lit(w)});")
    else:
        body.append(f"  assign y = {build(rng.randint(2, 4), force_z=True)};")

    return Design(seed, "nested_ternary", wrap_module(ports, body), ports)


def gen_partial_concat(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(2, 5)
    w2 = rng.randint(1, 3)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w)
    y2 = make_port(rng, "y2", "output", w2)
    ports = [s, a, y, y2]
    body = []
    style = rng.choice(("mixed_concat", "lhs_concat", "rep_z", "bit_slices", "dyn_index"))
    if style == "dyn_index" and w not in (2, 4):
        style = "mixed_concat"
    if style == "mixed_concat":
        e1 = partial_z_expr(rng, w, [a])
        e2 = partial_z_expr(rng, w, [a]) if rng.random() < 0.5 else data_expr(rng, w, a)
        e3 = z_lit(w) if rng.random() < 0.5 else partial_z_expr(rng, w, [a])
        body.append(f"  assign y = {cond_expr(rng, s)} ? {e1} : ({cond_expr(rng, s)} ? {e2} : {e3});")
        body.append(f"  assign y2 = {partial_z_expr(rng, w2, [a])};")
    elif style == "lhs_concat":
        tot = w + w2
        body.append(f"  wire [{tot-1}:0] comb = {cond_expr(rng, s)} ? {{{a.name}, {z_lit(w2)}}} : ({cond_expr(rng, s)} ? {{{z_lit(w)}, {fit_expr(a.name, w, w2)}}} : {{{w}'b{'1'*w}, {w2}'b{'z'*w2}}});")
        body.append("  assign {y, y2} = comb;")
    elif style == "rep_z":
        k = rng.randint(1, w - 1)
        rem = w - k
        body.append(f"  assign y = {s.bit(0)} ? {{{{{k}{{1'bz}}}}, {a.slc(rem - 1, 0)}}} : ({s.bit(1)} ? {{{a.slc(w - 1, k)}, {{{k}{{1'bz}}}}}} : {a.name});")
        body.append(f"  assign y2 = {{{w2}{{1'bz}}}};")
    elif style == "dyn_index":
        idx_expr = s.bit(0) if w == 2 else s.slc(1, 0)
        attr = "(* nowrshmsk *) " if rng.random() < 0.5 else ""
        body.append(f"  {attr}reg [{w-1}:0] dy;")
        body.append("  always @* begin")
        body.append(f"    dy = {z_lit(rng, w)};")
        body.append(f"    dy[{idx_expr}] = {a.bit(0)};")
        body.append("  end")
        body.append("  assign y = dy;")
        body.append(f"  assign y2 = {s.bit(0)} ? {fit_expr(a.name, w, w2)} : {z_lit(rng, w2)};")
    else:
        # Drive each bit or slice of y independently with different z/mux expressions
        for i in range(w):
            ch = rng.choice(("constz", "muxz", "nestedz", "driven"))
            if ch == "constz":
                body.append(f"  assign {y.bit(i)} = 1'bz;")
            elif ch == "muxz":
                body.append(f"  assign {y.bit(i)} = {cond_expr(rng, s)} ? {a.bit(i)} : 1'bz;")
            elif ch == "nestedz":
                body.append(f"  assign {y.bit(i)} = {s.bit(0)} ? ({s.bit(1)} ? {a.bit(i)} : 1'bz) : (~{a.bit(i)});")
            else:
                body.append(f"  assign {y.bit(i)} = {a.bit(i)} ^ {s.bit(0)};")
        body.append(f"  assign y2 = {cond_expr(rng, s)} ? {fit_expr(a.name, w, w2)} : {z_lit(w2)};")
    return Design(seed, "partial_concat", wrap_module(ports, body), ports)


def gen_submodules(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    iow = rng.randint(1, 3)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w)
    io = make_port(rng, "io", "inout", iow, read_by_dut=True)
    ports = [s, a, y, io]

    inv = rng.randint(0, 1)
    mode = rng.randint(0, 2)
    extra = []
    # Parameterized leaf submodule driving an output with tri-state
    extra.append("""module sub_drv #(parameter W = 4, parameter INV = 0) (
  input [1:0] sel, input [W-1:0] d, output reg [W-1:0] q
);
  generate
    if (W > 1) begin : wide
      always @* case (sel)
        2'd0: q = INV ? ~d : d;
        2'd1: q = INV ? d : ~d;
        2'd2: q = {W{1'bz}};
        default: q = {d[W-1:1], 1'bz};
      endcase
    end else begin : one
      always @* case (sel)
        2'd0: q = INV ? ~d : d;
        2'd1: q = INV ? d : ~d;
        default: q = 1'bz;
      endcase
    end
  endgenerate
endmodule""")

    # Submodule with inout port (either drives conditionally, or constant z + reads it)
    if mode == 0:
        extra.append("""module sub_io #(parameter W = 2) (
  input en, input [W-1:0] d, inout [W-1:0] pad, output [W-1:0] obs
);
  assign pad = en ? d : {W{1'bz}};
  assign obs = pad ^ d;
endmodule""")
    elif mode == 1:
        extra.append("""module sub_io #(parameter W = 2) (
  input en, input [W-1:0] d, inout [W-1:0] pad, output [W-1:0] obs
);
  assign pad = {W{1'bz}};
  assign obs = pad ^ {W{en}};
endmodule""")
    else:
        extra.append("""module sub_io #(parameter W = 2) (
  input en, input [W-1:0] d, inout [W-1:0] pad, output [W-1:0] obs
);
  reg [W-1:0] drv;
  always @* case ({en, d[0]})
    2'b10: drv = d;
    2'b11: drv = ~d;
    default: drv = {W{1'bz}};
  endcase
  assign pad = drv;
  assign obs = pad;
endmodule""")

    body = []
    body.append(f"  wire [{iow-1}:0] obs;")
    body.append(f"  sub_io #(.W({iow})) u_io(.en({s.bit(0)}), .d({fit_expr(a.name, w, iow)}), .pad(io), .obs(obs));")
    if rng.random() < 0.5:
        body.append(f"  wire [{w-1}:0] sub_q;")
        body.append(f"  sub_drv #(.W({w}), .INV({inv})) u_drv(.sel({s.slc(1, 0)}), .d({a.name} ^ {fit_expr('obs', iow, w)}), .q(sub_q));")
        if rng.random() < 0.5:
            body.append("  assign y = sub_q;")
        else:
            body.append(f"  assign y = {s.bit(sw - 1)} ? sub_q : {z_lit(w)};")
    else:
        # Two exclusive submodule instances driving the same output y!
        body.append(f"  wire [1:0] sel1 = ({s.name} == {sw}'d0) ? 2'd0 : 2'd2;")
        body.append(f"  wire [1:0] sel2 = ({s.name} == {sw}'d1) ? 2'd1 : 2'd2;")
        body.append(f"  sub_drv #(.W({w}), .INV({inv})) u1(.sel(sel1), .d({a.name}), .q(y));")
        body.append(f"  sub_drv #(.W({w}), .INV({1 - inv})) u2(.sel(sel2), .d({a.name} ^ {fit_expr('obs', iow, w)}), .q(y));")

    return Design(seed, "submodules", wrap_module(ports, body, extra), ports)


def gen_generate_loop(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(2, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w)
    ports = [s, a, y]
    body = []
    body.append("  genvar gi;")
    body.append("  generate")
    lo = min(y.hi, y.lo)
    hi = max(y.hi, y.lo)
    # Use logical index 0..w-1 mapped to y's range
    mode = rng.choice(("mux", "bufif", "case_gen", "if_gen"))
    body.append(f"    for (gi = 0; gi < {w}; gi = gi + 1) begin : gen_b")
    y_idx = f"{y.lo} + gi" if y.hi >= y.lo else f"{y.lo} - gi"
    a_idx = f"{a.lo} + gi" if a.hi >= a.lo else f"{a.lo} - gi"
    y_ref = f"y[{y_idx}]" if not (y.width == 1 and y.hi == 0 and y.lo == 0) else "y"
    a_ref = f"a[{a_idx}]" if not (a.width == 1 and a.hi == 0 and a.lo == 0) else "a"
    if mode == "mux":
        body.append(f"      assign {y_ref} = (gi % 2 == 0) ? ({s.bit(0)} ? {a_ref} : ({s.bit(1)} ? ~{a_ref} : 1'bz)) : ({s.bit(1)} ? {a_ref} : 1'bz);")
    elif mode == "bufif":
        g_even = rng.choice(("bufif0", "bufif1", "notif0", "notif1"))
        g_odd = rng.choice(("bufif0", "bufif1", "notif0", "notif1"))
        body.append(f"      if (gi % 2 == 0) begin : even")
        body.append(f"        {g_even} u_b({y_ref}, {a_ref}, {s.bit(0)});")
        body.append("      end else begin : odd")
        body.append(f"        {g_odd} u_n({y_ref}, {a_ref}, {s.bit(1)});")
        body.append("      end")
    elif mode == "case_gen":
        body.append("      reg bit_q;")
        body.append(f"      always @* case ({s.slc(1, 0)})")
        body.append(f"        2'd0: bit_q = {a_ref};")
        body.append(f"        2'd1: bit_q = (gi == 0) ? 1'bz : ~{a_ref};")
        body.append("        default: bit_q = 1'bz;")
        body.append("      endcase")
        body.append(f"      assign {y_ref} = bit_q;")
    else:
        body.append(f"      if (gi == 0) begin : first")
        body.append(f"        assign {y_ref} = 1'bz;")
        body.append("      end else begin : rest")
        body.append(f"        assign {y_ref} = {s.bit(0)} ? ({s.bit(1)} ? {a_ref} : 1'bz) : ~{a_ref};")
        body.append("      end")
    body.append("    end")
    body.append("  endgenerate")
    return Design(seed, "generate_loop", wrap_module(ports, body), ports)


def gen_tri_gates(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    iow = rng.randint(1, 2)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    b = make_port(rng, "b", "input", w)
    y = make_port(rng, "y", "output", w)
    io = make_port(rng, "io", "inout", iow, read_by_dut=False)
    ports = [s, a, b, y, io]
    body = []
    gates = ("bufif0", "bufif1", "notif0", "notif1")

    for i in range(w):
        pattern = rng.choice(("single", "two_excl", "gate_and_mux", "const_en"))
        if pattern == "single":
            g = rng.choice(gates)
            body.append(f"  {g} g_{i}({y.bit(i)}, {a.bit(i)}, {cond_expr(rng, s)});")
        elif pattern == "two_excl":
            # Two gates with mutually exclusive enables on the same pin bit
            en1 = f"({s.slc(1, 0)} == 2'd0)"
            en2 = f"({s.slc(1, 0)} == 2'd1)"
            g1 = rng.choice(gates)
            g2 = rng.choice(gates)
            c1 = f"~{en1}" if g1.endswith("0") else en1
            c2 = f"~{en2}" if g2.endswith("0") else en2
            body.append(f"  {g1} g1_{i}({y.bit(i)}, {a.bit(i)}, {c1});")
            body.append(f"  {g2} g2_{i}({y.bit(i)}, {b.bit(i)}, {c2});")
        elif pattern == "gate_and_mux":
            en1 = f"({s.slc(1, 0)} == 2'd0)"
            en2 = f"({s.slc(1, 0)} == 2'd2)"
            g1 = rng.choice(gates)
            c1 = f"~{en1}" if g1.endswith("0") else en1
            body.append(f"  {g1} gm_{i}({y.bit(i)}, {a.bit(i)}, {c1});")
            body.append(f"  assign {y.bit(i)} = {en2} ? {b.bit(i)} : 1'bz;")
        else:
            g = rng.choice(gates)
            en_c = rng.choice(("1'b0", "1'b1"))
            body.append(f"  {g} gc_{i}({y.bit(i)}, {a.bit(i)}, {en_c});")

    for i in range(iow):
        g = rng.choice(gates)
        body.append(f"  {g} gio_{i}({io.bit(i)}, {a.bit(i % w)}, {cond_expr(rng, s)});")

    return Design(seed, "tri_gates", wrap_module(ports, body), ports)


def gen_registered(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    iow = rng.randint(1, 2)
    clk = Port("clk", "input", 1, 0, 0, is_clk=True)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w, is_reg=True)
    io = make_port(rng, "io", "inout", iow, read_by_dut=True)
    ports = [clk, s, a, y, io]
    init_d = rng.randrange(1 << w)
    init_e = rng.randrange(1 << sw)
    body = [
        f"  reg [{w-1}:0] r_data = {w}'d{init_d};",
        f"  reg [{sw-1}:0] r_sel = {sw}'d{init_e};",
        "  always @(posedge clk) begin",
        f"    r_data <= r_data + {a.name};",
        f"    r_sel <= {s.name} ^ r_sel;",
        "  end",
        f"  assign io = r_sel[0] ? {fit_expr('r_data', w, iow)} : {z_lit(iow)};",
        "  always @* case (r_sel[1:0])",
        f"    2'd0: y = r_data ^ {fit_expr('io', iow, w)};",
        f"    2'd1: y = {a.name};",
        f"    2'd2: y = {partial_z_expr(rng, w, [a])};",
        f"    default: y = {z_lit(w)};",
        "  endcase",
    ]
    return Design(seed, "registered", wrap_module(ports, body), ports, sequential=True)


def gen_memory(rng, seed):
    w = rng.randint(1, 5)
    depth = rng.choice((4, 8))
    aw = 2 if depth == 4 else 3
    clk = Port("clk", "input", 1, 0, 0, is_clk=True)
    s = make_port(rng, "s", "input", 2)
    addr = make_port(rng, "addr", "input", aw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w, is_reg=True)
    ports = [clk, s, addr, a, y]
    inits = [rng.randrange(1 << w) for _ in range(depth)]
    body = [f"  reg [{w-1}:0] mem [0:{depth-1}];"]
    body.append("  initial begin")
    for idx, val in enumerate(inits):
        body.append(f"    mem[{idx}] = {w}'d{val};")
    body.append("  end")
    body.append(f"  always @(posedge clk) if ({s.bit(1)}) mem[{addr.name}] <= {a.name};")
    body.append(f"  wire [{w-1}:0] mval = mem[{addr.name}];")
    body.append("  always @* case (s)")
    body.append("    2'd0: y = mval;")
    body.append(f"    2'd1: y = mval[0] ? {a.name} : {z_lit(w)};")
    body.append(f"    2'd2: y = {partial_z_expr(rng, w, [a])};")
    body.append(f"    default: y = {z_lit(w)};")
    body.append("  endcase")
    return Design(seed, "memory", wrap_module(ports, body), ports, sequential=True)


def gen_functions(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    b = make_port(rng, "b", "input", w)
    y = make_port(rng, "y", "output", w)
    ports = [s, a, b, y]
    body = []
    if rng.random() < 0.6:
        # Function returning tri-state values directly
        body.append(f"  function [{w-1}:0] f_tri(input [{sw-1}:0] sel, input [{w-1}:0] x, input [{w-1}:0] z_in);")
        body.append("    case (sel)")
        body.append("      0: f_tri = x ^ z_in;")
        body.append("      1: f_tri = ~x;")
        if w > 1:
            body.append(f"      2: f_tri = {{x[{w-1}:1], 1'bz}};")
        body.append(f"      default: f_tri = {z_lit(w)};")
        body.append("    endcase")
        body.append("  endfunction")
        body.append(f"  assign y = f_tri({s.name}, {a.name}, {b.name});")
    else:
        # Function computing data + enable, caller muxes with z
        body.append(f"  function [{w-1}:0] f_mix(input [{w-1}:0] x, input [{w-1}:0] z_in);")
        body.append(f"    f_mix = (x + z_in) ^ {const_lit(rng, w)};")
        body.append("  endfunction")
        body.append(f"  function f_en(input [{sw-1}:0] sel);")
        body.append(f"    f_en = (sel == 0) || (sel == 2);")
        body.append("  endfunction")
        body.append(f"  assign y = f_en({s.name}) ? ({s.bit(0)} ? f_mix({a.name}, {b.name}) : {z_lit(w)}) : ({s.bit(1)} ? f_mix({b.name}, {a.name}) : {z_lit(w)});")
    return Design(seed, "functions", wrap_module(ports, body), ports)


def gen_signed_vals(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(2, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w, signed=True)
    b = make_port(rng, "b", "input", w, signed=True)
    y = make_port(rng, "y", "output", w, signed=True, is_reg=(rng.random() < 0.6))
    ports = [s, a, b, y]
    body = []
    if y.is_reg:
        body.append("  always @* case (s)")
        body.append(f"    {sw}'d0: y = {a.name} >>> 1;")
        body.append(f"    {sw}'d1: y = ({a.name} < {b.name}) ? {a.name} : {z_lit(w, signed=True)};")
        body.append(f"    {sw}'d2: y = {a.name} - {b.name};")
        body.append(f"    default: y = {z_lit(w, signed=True)};")
        body.append("  endcase")
    else:
        body.append(f"  assign y = ({a.name} < 0) ? ({s.bit(0)} ? ({a.name} >>> 1) : {z_lit(w, signed=True)}) : ({s.bit(1)} ? {b.name} : {z_lit(w, signed=True)});")
    return Design(seed, "signed_vals", wrap_module(ports, body), ports)


def gen_const_enable(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    iow = rng.randint(1, 2)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w)
    io = make_port(rng, "io", "inout", iow, read_by_dut=False)
    ports = [s, a, y, io]
    body = []
    style = rng.choice(("always_off", "always_on", "tautology_off", "tautology_on", "partial_const_z", "wire_const_z", "localparam_z"))
    if style == "always_off":
        body.append(f"  assign y = 1'b0 ? {a.name} : {z_lit(w)};")
        body.append(f"  assign io = {z_lit(iow)};")
    elif style == "always_on":
        body.append(f"  assign y = 1'b1 ? {a.name} : {z_lit(w)};")
        body.append(f"  assign io = {s.bit(0)} ? {fit_expr(a.name, w, iow)} : {z_lit(iow)};")
    elif style == "tautology_off":
        body.append(f"  assign y = ({s.bit(0)} & ~{s.bit(0)}) ? {a.name} : {z_lit(w)};")
        body.append(f"  assign io = ({s.bit(1)} ^ {s.bit(1)}) ? {fit_expr(a.name, w, iow)} : {z_lit(iow)};")
    elif style == "tautology_on":
        body.append(f"  assign y = ({s.bit(0)} | ~{s.bit(0)}) ? {a.name} : {z_lit(w)};")
        body.append(f"  assign io = {z_lit(iow)};")
    elif style == "partial_const_z":
        body.append(f"  assign y = {partial_z_expr(rng, w, [a])};")
        body.append(f"  assign io = {partial_z_expr(rng, iow, [a])};")
    elif style == "wire_const_z":
        body.append(f"  wire [{w-1}:0] wz = {z_lit(w)};")
        body.append(f"  assign y = {cond_expr(rng, s)} ? {a.name} : wz;")
        body.append(f"  assign io = {z_lit(iow)};")
    else:
        body.append(f"  localparam [{w-1}:0] OFF = {z_lit(w)};")
        body.append(f"  assign y = {s.bit(0)} ? ({s.bit(1)} ? {a.name} : OFF) : ~{a.name};")
        body.append(f"  assign io = {z_lit(iow)};")
    return Design(seed, "const_enable", wrap_module(ports, body), ports)


def gen_multi_driver(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    b = make_port(rng, "b", "input", w)
    target_io = rng.random() < 0.4
    y = make_port(rng, "y", "inout" if target_io else "output", w, read_by_dut=False)
    ports = [s, a, b, y]
    body = []

    n_drv = rng.choice((2, 3))
    # Partition s values into n_drv disjoint subsets, leaving at least one value floating!
    all_vals = list(range(1 << sw))
    rng.shuffle(all_vals)
    # Keep at least 1 value floating
    active_vals = all_vals[:-1]
    groups = [[] for _ in range(n_drv)]
    for idx, v in enumerate(active_vals):
        groups[idx % n_drv].append(v)

    for d_idx, gvals in enumerate(groups):
        if not gvals:
            continue
        style = rng.choice(("assign_tern", "always_case", "const_z_plus"))
        if style == "assign_tern":
            cond = " || ".join(f"({s.name} == {sw}'d{v})" for v in gvals)
            rhs = partial_z_expr(rng, w, [a, b]) if rng.random() < 0.25 else data_expr(rng, w, a, b)
            body.append(f"  assign y = ({cond}) ? {rhs} : {z_lit(w)};")
        elif style == "always_case":
            body.append(f"  reg [{w-1}:0] drv_{d_idx};")
            body.append(f"  always @* case ({s.name})")
            for v in gvals:
                rhs = data_expr(rng, w, a, b)
                body.append(f"    {sw}'d{v}: drv_{d_idx} = {rhs};")
            body.append(f"    default: drv_{d_idx} = {z_lit(w)};")
            body.append("  endcase")
            body.append(f"  assign y = drv_{d_idx};")
        else:
            cond = " || ".join(f"({s.name} == {sw}'d{v})" for v in gvals)
            body.append(f"  assign y = {z_lit(w)};")
            body.append(f"  assign y = ({cond}) ? {data_expr(rng, w, a, b)} : {z_lit(w)};")

    return Design(seed, "multi_driver", wrap_module(ports, body), ports)


def gen_inout_logic(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    iow = rng.randint(1, 4)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    io = make_port(rng, "io", "inout", iow, read_by_dut=True)
    y = make_port(rng, "y", "output", w, is_reg=(rng.random() < 0.5))
    ports = [s, a, io, y] if rng.random() < 0.5 else [s, a, y, io]
    body = []

    drv_style = rng.choice(("const_z", "partial_z", "case", "multi"))
    if drv_style == "const_z":
        body.append(f"  assign io = {z_lit(iow)};")
    elif drv_style == "partial_z":
        body.append(f"  assign io = {s.bit(0)} ? {partial_z_expr(rng, iow, [a])} : {z_lit(iow)};")
    elif drv_style == "case":
        body.append(f"  reg [{iow-1}:0] io_r;")
        body.append("  always @* case (s)")
        body.append(f"    {sw}'d0: io_r = {fit_expr(a.name, w, iow)};")
        body.append(f"    {sw}'d1: io_r = ~{fit_expr(a.name, w, iow)};")
        body.append(f"    default: io_r = {z_lit(iow)};")
        body.append("  endcase")
        body.append("  assign io = io_r;")
    else:
        body.append(f"  assign io = ({s.name} == {sw}'d0) ? {fit_expr(a.name, w, iow)} : {z_lit(iow)};")
        body.append(f"  assign io = ({s.name} == {sw}'d1) ? ~{fit_expr(a.name, w, iow)} : {z_lit(iow)};")

    io_fit = fit_expr("io", iow, w)
    if y.is_reg:
        body.append("  always @* case (s)")
        body.append(f"    {sw}'d0: y = {io_fit} ^ {a.name};")
        body.append(f"    {sw}'d1: y = {io_fit} + {a.name};")
        body.append(f"    {sw}'d2: y = {io.bit(0)} ? {a.name} : {z_lit(w)};")
        body.append(f"    default: y = {z_lit(w)};")
        body.append("  endcase")
    else:
        # Use io both in data and in output enable!
        body.append(f"  assign y = ({s.bit(0)} ^ {io.bit(0)}) ? ({io_fit} ^ {a.name}) : {z_lit(w)};")

    return Design(seed, "inout_logic", wrap_module(ports, body), ports)


def gen_inout_direct(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    io = make_port(rng, "io", "inout", w, read_by_dut=True)
    y = make_port(rng, "y", "output", w)
    # Explicitly vary port declaration order (io before y vs y before io)!
    ports = [s, a, io, y] if rng.random() < 0.5 else [s, a, y, io]
    body = []

    drv = rng.choice(("const_z", "simple_mux", "case", "partial_const_z", "multi", "bufif"))
    if drv == "const_z":
        body.append(f"  assign io = {z_lit(w)};")
    elif drv == "simple_mux":
        body.append(f"  assign io = {s.bit(0)} ? {a.name} : {z_lit(w)};")
    elif drv == "case":
        body.append(f"  reg [{w-1}:0] io_r;")
        body.append("  always @* case (s)")
        body.append(f"    {sw}'d0: io_r = {a.name};")
        body.append(f"    {sw}'d1: io_r = ~{a.name};")
        body.append(f"    default: io_r = {z_lit(w)};")
        body.append("  endcase")
        body.append("  assign io = io_r;")
    elif drv == "partial_const_z":
        body.append(f"  assign io = {partial_z_expr(rng, w, [a])};")
    elif drv == "multi":
        body.append(f"  assign io = ({s.name} == {sw}'d0) ? {a.name} : {z_lit(w)};")
        body.append(f"  assign io = ({s.name} == {sw}'d1) ? ~{a.name} : {z_lit(w)};")
    else:
        for i in range(w):
            body.append(f"  bufif1 bio_{i}({io.bit(i)}, {a.bit(i)}, {s.bit(0)});")

    # Direct copy from inout to output (whole word or partial slice)
    if w > 1 and rng.random() < 0.4:
        k = rng.randint(1, w - 1)
        body.append(f"  assign {y.slc(k - 1, 0)} = {io.slc(k - 1, 0)};")
        body.append(f"  assign {y.slc(w - 1, k)} = {s.bit(1)} ? {a.slc(w - 1, k)} : {z_lit(w - k)};")
    else:
        body.append("  assign y = io;")

    return Design(seed, "inout_direct", wrap_module(ports, body), ports)


def gen_unused_ports(rng, seed):
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    u_in = make_port(rng, "u_in", "input", rng.randint(1, 4), unused=True)
    y = make_port(rng, "y", "output", w)
    u_out_z = make_port(rng, "u_out_z", "output", rng.randint(1, 3), unused=True)
    u_io = make_port(rng, "u_io", "inout", rng.randint(1, 3), unused=True)
    ports = [s, a, u_in, y, u_out_z, u_io]
    rng.shuffle(ports)
    body = []
    # Drive y with tri-state, u_out_z with constant z or 0, u_io with constant z
    body.append(f"  assign y = {s.bit(0)} ? ({s.bit(1)} ? {a.name} : {z_lit(w)}) : ~{a.name};")
    body.append(f"  assign u_out_z = {z_lit(u_out_z.width) if rng.random() < 0.7 else const_lit(rng, u_out_z.width)};")
    body.append(f"  assign u_io = {z_lit(u_io.width)};")
    return Design(seed, "unused_ports", wrap_module(ports, body), ports)


def gen_inside_bus(rng, seed):
    """Internal tri-state bus (inside=True) with EXACTLY ONE driver active for every input."""
    sw = rng.randint(2, 3)
    w = rng.randint(1, 5)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    b = make_port(rng, "b", "input", w)
    y = make_port(rng, "y", "output", w)
    ports = [s, a, b, y]
    body = [f"  wire [{w-1}:0] bus;"]
    style = rng.choice(("simple_2", "case_2", "case_3", "bufif_2", "mixed_out"))
    if style == "simple_2":
        body.append(f"  assign bus = {s.bit(0)} ? {a.name} : {z_lit(w)};")
        body.append(f"  assign bus = {s.bit(0)} ? {z_lit(w)} : {b.name};")
        body.append(f"  assign y = bus + {w}'d1;")
    elif style == "case_2":
        body.append(f"  reg [{w-1}:0] d0, d1;")
        body.append(f"  always @* case ({s.slc(1, 0)})")
        body.append(f"    2'd0: d0 = {a.name};")
        body.append(f"    2'd1: d0 = ~{a.name};")
        body.append(f"    default: d0 = {z_lit(w)};")
        body.append("  endcase")
        body.append(f"  always @* case ({s.slc(1, 0)})")
        body.append(f"    2'd2: d1 = {b.name};")
        body.append(f"    2'd3: d1 = {a.name} ^ {b.name};")
        body.append(f"    default: d1 = {z_lit(w)};")
        body.append("  endcase")
        body.append("  assign bus = d0;")
        body.append("  assign bus = d1;")
        body.append(f"  assign y = {s.bit(sw - 1)} ? (bus ^ {a.name}) : {z_lit(w)};")
    elif style == "case_3":
        # 3 drivers partitioning 2-bit s[1:0]: {0}, {1}, {2,3}
        body.append(f"  assign bus = ({s.slc(1, 0)} == 2'd0) ? {a.name} : {z_lit(w)};")
        body.append(f"  assign bus = ({s.slc(1, 0)} == 2'd1) ? {b.name} : {z_lit(w)};")
        body.append(f"  reg [{w-1}:0] d2;")
        body.append(f"  always @* case ({s.slc(1, 0)})")
        body.append(f"    2'd2: d2 = ~{a.name};")
        body.append(f"    2'd3: d2 = ~{b.name};")
        body.append(f"    default: d2 = {z_lit(w)};")
        body.append("  endcase")
        body.append("  assign bus = d2;")
        body.append(f"  assign y = bus + {a.name};")
    elif style == "bufif_2":
        for i in range(w):
            body.append(f"  bufif1 gb1_{i}(bus[{i}], {a.bit(i)}, {s.bit(0)});")
            body.append(f"  bufif0 gb0_{i}(bus[{i}], {b.bit(i)}, {s.bit(0)});")
        body.append(f"  assign y = {s.bit(1)} ? (bus ^ {const_lit(rng, w)}) : {z_lit(w)};")
    else:
        # Internal bus ALSO feeds a nested tri-state output
        body.append(f"  wire [{w-1}:0] d0 = ({s.slc(1, 0)} == 2'd0) ? {a.name} : (({s.slc(1, 0)} == 2'd1) ? ~{a.name} : {z_lit(w)});")
        body.append(f"  wire [{w-1}:0] d1 = ({s.bit(1)}) ? {b.name} : {z_lit(w)};")
        body.append("  assign bus = d0;")
        body.append("  assign bus = d1;")
        body.append(f"  assign y = ({s.slc(1, 0)} == 2'd0) ? bus : (({s.slc(1, 0)} == 2'd2) ? ~bus : {z_lit(w)});")

    return Design(seed, "inside_bus", wrap_module(ports, body), ports, inside=True)


def gen_output_alias(rng, seed):
    """Aliased outputs (same tri-state net driving two output pins, or output read back when driven)."""
    sw = rng.randint(2, 3)
    w = rng.randint(1, 4)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y1 = make_port(rng, "y1", "output", w)
    y2 = make_port(rng, "y2", "output", w)
    ports = [s, a, y1, y2]
    body = []
    style = rng.choice(("same_net", "rep_bit", "read_when_driven", "shared_pin_expr"))
    if style == "same_net":
        body.append(f"  assign y1 = {s.bit(0)} ? ({s.bit(1)} ? {a.name} : {z_lit(w)}) : ~{a.name};")
        body.append("  assign y2 = y1;")
    elif style == "rep_bit":
        body.append(f"  wire t = {s.bit(0)} ? ({s.bit(1)} ? {a.bit(0)} : 1'bz) : ~{a.bit(0)};")
        body.append(f"  assign y1 = {{{w}{{t}}}};")
        body.append(f"  assign y2 = {s.bit(1)} ? {a.name} : {z_lit(w)};")
    elif style == "read_when_driven":
        # y1 is ALWAYS driven when s[0]==1; y2 only reads y1 when s[0]==1!
        body.append(f"  assign y1 = {s.bit(0)} ? {a.name} : {z_lit(w)};")
        body.append(f"  assign y2 = {s.bit(0)} ? ({s.bit(1)} ? (y1 ^ {const_lit(rng, w)}) : {z_lit(w)}) : {z_lit(w)};")
    else:
        # y1 driven by case, y2 driven by y1 directly or z
        body.append(f"  reg [{w-1}:0] r;")
        body.append(f"  always @* case ({s.slc(1, 0)}) 0: r = {a.name}; 1: r = ~{a.name}; default: r = {z_lit(w)}; endcase")
        body.append("  assign y1 = r;")
        body.append(f"  assign y2 = ({s.slc(1, 0)} == 2'd0) ? y1 : {z_lit(w)};")
    return Design(seed, "output_alias", wrap_module(ports, body), ports)


def gen_bidirectional_opt(rng, seed):
    """Tests resolve(..., bidirectional=True) on outputs that float (const z, simple mux, case, partial)."""
    sw = rng.randint(2, 3)
    w = rng.randint(1, 4)
    s = make_port(rng, "s", "input", sw)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w)
    y_plain = make_port(rng, "y_plain", "output", w)
    ports = [s, a, y, y_plain]
    body = [f"  assign y_plain = ~{a.name};"]
    style = rng.choice(("always_z", "simple", "case", "partial"))
    if style == "always_z":
        body.append(f"  assign y = {z_lit(w)};")
    elif style == "simple":
        body.append(f"  assign y = {s.bit(0)} ? {a.name} : {z_lit(w)};")
    elif style == "case":
        body.append(f"  reg [{w-1}:0] r;")
        body.append(f"  always @* case ({s.slc(1, 0)}) 0: r = {a.name}; 1: r = ~{a.name}; default: r = {z_lit(w)}; endcase")
        body.append("  assign y = r;")
    else:
        body.append(f"  assign y = {s.bit(0)} ? {partial_z_expr(rng, w, [a])} : {a.name};")
    return Design(seed, "bidirectional_opt", wrap_module(ports, body), ports, bidirectional=True)


def gen_mixed_stress(rng, seed):
    """Combines multiple features: submodule + registered + offset ranges + casez + bufif + inout + unused."""
    w = rng.randint(2, 5)
    iow = rng.randint(1, 3)
    clk = Port("clk", "input", 1, 0, 0, is_clk=True)
    s = make_port(rng, "s", "input", 3)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w)
    y_dir = make_port(rng, "y_dir", "output", iow)
    io = make_port(rng, "io", "inout", iow, read_by_dut=True)
    u_in = make_port(rng, "u_in", "input", 2, unused=True)
    ports = [clk, s, a, y, y_dir, io, u_in]

    extra = ["""module leaf_mix #(parameter W = 3) (
  input [1:0] sel, input [W-1:0] d, output reg [W-1:0] q
);
  always @* casez (sel)
    2'b1?: q = d;
    2'b01: q = ~d;
    default: q = {W{1'bz}};
  endcase
endmodule"""]

    leaf_in = "acc" if rng.random() < 0.35 else f"(acc ^ {a.name})"
    body = [
        f"  reg [{w-1}:0] acc = {w}'d{rng.randrange(1 << w)};",
        f"  always @(posedge clk) acc <= acc + {a.name};",
        f"  wire [{w-1}:0] lq;",
        f"  leaf_mix #(.W({w})) u_leaf(.sel({s.slc(1, 0)}), .d({leaf_in}), .q(lq));",
        f"  assign {y.slc(w - 1, 1)} = {s.bit(2)} ? lq[{w-1}:1] : {z_lit(w - 1)};",
        f"  bufif1 b0({y.bit(0)}, {a.bit(0)} ^ {io.bit(0)}, {s.bit(0)});",
        f"  assign io = ({s.slc(1, 0)} == 2'd0) ? {fit_expr('acc', w, iow)} : {z_lit(iow)};",
        "  assign y_dir = io;",
    ]
    return Design(seed, "mixed_stress", wrap_module(ports, body, extra), ports, sequential=True)


def gen_held_z(rng, seed):
    """Registered and latched tri-state values (DFF, DFFE, ADFF, SDFF, initial z, DLATCH)."""
    w = rng.randint(1, 5)
    clk = Port("clk", "input", 1, 0, 0, is_clk=True)
    s = make_port(rng, "s", "input", 2)
    a = make_port(rng, "a", "input", w)
    y = make_port(rng, "y", "output", w, is_reg=True)
    ports = [clk, s, a, y]
    body = []
    style = rng.choice(("dff_init", "dffe_keep", "adff_z", "sdff_z", "dlatch_z", "reg_into_mux", "two_reg_drivers"))
    if style == "dff_init":
        # initial must be literal only
        if w > 1 and rng.random() < 0.5:
            bits = "".join(rng.choice(("0", "1", "z")) for _ in range(w - 1)) + "z"
            init_lit = f"{w}'b{bits}"
        else:
            init_lit = z_lit(w)
        body.append(f"  initial y = {init_lit};")
        body.append("  always @(posedge clk)")
        body.append(f"    if ({s.bit(0)}) y <= {a.name};")
        body.append(f"    else if ({s.bit(1)}) y <= {partial_z_expr(rng, w, [a])};")
        body.append(f"    else y <= {z_lit(w)};")
    elif style == "dffe_keep":
        body.append(f"  initial y = {z_lit(w)};")
        body.append("  always @(posedge clk)")
        body.append(f"    if ({s.name} == 2'd1) y <= {a.name};")
        body.append(f"    else if ({s.name} == 2'd2) y <= {z_lit(w)};")
    elif style == "adff_z":
        # Async reset on s[1] (initialized via initial so t=0 matches)
        body.append(f"  initial y = {z_lit(w)};")
        body.append(f"  always @(posedge clk or posedge {s.bit(1)})")
        body.append(f"    if ({s.bit(1)}) y <= {z_lit(w)};")
        body.append(f"    else if ({s.bit(0)}) y <= {a.name};")
        body.append(f"    else y <= {partial_z_expr(rng, w, [a])};")
    elif style == "sdff_z":
        body.append(f"  initial y = {const_lit(rng, w)};")
        body.append("  always @(posedge clk)")
        body.append(f"    if ({s.bit(1)}) y <= {z_lit(w)};")
        body.append(f"    else y <= {s.bit(0)} ? {a.name} : {z_lit(w)};")
    elif style == "dlatch_z":
        # Transparent latch initialized to z (no clock needed, driven by s[0])
        ports = [s, a, y]
        body.append(f"  initial y = {z_lit(w)};")
        body.append(f"  always @* if ({s.bit(0)}) y = {s.bit(1)} ? {a.name} : {z_lit(w)};")
        return Design(seed, "held_z", wrap_module(ports, body), ports, sequential=False)
    elif style == "two_reg_drivers":
        # Two mutually exclusive registered tri-state drivers on the same output pin
        y = make_port(rng, "y", "output", w, is_reg=False)
        b = make_port(rng, "b", "input", w)
        ports = [clk, s, a, b, y]
        body.append(f"  reg [{w-1}:0] r1 = {z_lit(w)};")
        body.append(f"  reg [{w-1}:0] r2 = {z_lit(w)};")
        body.append("  always @(posedge clk) begin")
        body.append(f"    r1 <= ({s.name} == 2'd0) ? {a.name} : {z_lit(w)};")
        body.append(f"    r2 <= ({s.name} == 2'd1) ? {b.name} : {z_lit(w)};")
        body.append("  end")
        body.append("  assign y = r1;")
        body.append("  assign y = r2;")
    else:
        # Register holding z feeds combinational case to y
        body.append(f"  reg [{w-1}:0] t = {z_lit(w)};")
        body.append(f"  always @(posedge clk) t <= {s.bit(0)} ? {a.name} : {z_lit(w)};")
        body.append(f"  always @* case ({s.name})")
        body.append("    2'd0, 2'd1: y = t;")
        body.append(f"    2'd2: y = ~{a.name};")
        body.append(f"    default: y = {z_lit(w)};")
        body.append("  endcase")
    return Design(seed, "held_z", wrap_module(ports, body), ports, sequential=True)


KINDS = [
    ("case_chain", gen_case_chain),
    ("nested_ternary", gen_nested_ternary),
    ("partial_concat", gen_partial_concat),
    ("submodules", gen_submodules),
    ("generate_loop", gen_generate_loop),
    ("tri_gates", gen_tri_gates),
    ("registered", gen_registered),
    ("held_z", gen_held_z),
    ("memory", gen_memory),
    ("functions", gen_functions),
    ("signed_vals", gen_signed_vals),
    ("const_enable", gen_const_enable),
    ("multi_driver", gen_multi_driver),
    ("inout_logic", gen_inout_logic),
    ("inout_direct", gen_inout_direct),
    ("unused_ports", gen_unused_ports),
    ("inside_bus", gen_inside_bus),
    ("output_alias", gen_output_alias),
    ("bidirectional_opt", gen_bidirectional_opt),
    ("mixed_stress", gen_mixed_stress),
]


def generate_design(seed, kind_filter=None):
    rng = random.Random(seed * 0x9E3779B1 + 0x517CC1B7)
    if kind_filter:
        fn = dict(KINDS)[kind_filter]
        return fn(rng, seed)
    _, fn = KINDS[seed % len(KINDS)]
    return fn(rng, seed)


# ---------------------------------------------------------------------------
# Testbench generation
# ---------------------------------------------------------------------------

def build_testbench(design: Design, has_res: bool, has_syn: bool):
    """Build an Icarus testbench comparing gold against resolved (if rewritten) and synth."""
    in_ports = [p for p in design.ports if p.direction == "input" and not p.is_clk]
    out_ports = [p for p in design.ports if p.direction == "output"]
    io_ports = [p for p in design.ports if p.direction == "inout"]
    has_clk = any(p.is_clk for p in design.ports)
    any_io_read = any(p.read_by_dut for p in io_ports)

    tot_in_bits = sum(p.width for p in in_ports)
    tot_io_bits = sum(p.width for p in io_ports)

    lines = ["module bench;"]
    if has_clk:
        lines.append("  reg clk = 0;")
    for p in in_ports:
        lines.append(f"  reg [{p.width - 1}:0] in_{p.name};")

    # Outputs and inouts for probe, gold, res, syn
    insts = [("probe", "top"), ("gold", "top")]
    if has_res:
        insts.append(("res", "dut_res"))
    if has_syn:
        insts.append(("syn", "dut_syn"))

    for tag, _ in insts:
        for p in out_ports:
            lines.append(f"  wire [{p.width - 1}:0] {tag}_o_{p.name};")
        for p in io_ports:
            lines.append(f"  wire [{p.width - 1}:0] {tag}_io_{p.name};")

    if tot_io_bits > 0:
        for p in io_ports:
            lines.append(f"  reg [{p.width - 1}:0] ext_en_{p.name} = 0;")
            lines.append(f"  reg [{p.width - 1}:0] ext_val_{p.name} = 0;")
            for tag, _ in insts:
                if tag == "probe":
                    continue
                for b in range(p.width):
                    lines.append(
                        f"  assign {tag}_io_{p.name}[{b}] = ext_en_{p.name}[{b}] ? ext_val_{p.name}[{b}] : 1'bz;"
                    )

    # Instantiate modules by positional order matching design.ports
    for tag, mod in insts:
        conns = []
        for p in design.ports:
            if p.is_clk:
                conns.append("clk")
            elif p.direction == "input":
                conns.append(f"in_{p.name}")
            elif p.direction == "output":
                conns.append(f"{tag}_o_{p.name}")
            else:
                conns.append(f"{tag}_io_{p.name}")
        lines.append(f"  {mod} u_{tag}({', '.join(conns)});")

    lines.append("  integer vec, bi, checked = 0, skipped_x = 0;")
    lines.append("  reg [31:0] prng = 32'h" + f"{(design.seed * 2654435761 + 1234567) & 0xFFFFFFFF:08x};")
    lines.append("  reg any_io_float;")

    def emit_checks(phase_label, check_outputs_cond):
        out = []
        # Check inouts
        for p in io_ports:
            for tag, err in (("res", "MISMATCH_RES"), ("syn", "MISMATCH_SYN")):
                if (tag == "res" and not has_res) or (tag == "syn" and not has_syn):
                    continue
                out.append(f"      for (bi = 0; bi < {p.width}; bi = bi + 1) begin")
                out.append(f"        if (gold_io_{p.name}[bi] === 1'bx) skipped_x = skipped_x + 1;")
                out.append(f"        else if (gold_io_{p.name}[bi] !== {tag}_io_{p.name}[bi]) begin")
                out.append(
                    f'          $display("{err} phase={phase_label} vec=%0d port={p.name}[%0d] gold=%b dut=%b", '
                    f"vec, bi, gold_io_{p.name}[bi], {tag}_io_{p.name}[bi]);"
                )
                out.append("          $finish;")
                out.append("        end else checked = checked + 1;")
                out.append("      end")
        # Check outputs
        if out_ports:
            if check_outputs_cond is not None:
                out.append(f"      if ({check_outputs_cond}) begin")
            for p in out_ports:
                for tag, err in (("res", "MISMATCH_RES"), ("syn", "MISMATCH_SYN")):
                    if (tag == "res" and not has_res) or (tag == "syn" and not has_syn):
                        continue
                    out.append(f"        for (bi = 0; bi < {p.width}; bi = bi + 1) begin")
                    out.append(f"          if (gold_o_{p.name}[bi] === 1'bx) skipped_x = skipped_x + 1;")
                    out.append(f"          else if (gold_o_{p.name}[bi] !== {tag}_o_{p.name}[bi]) begin")
                    out.append(
                        f'            $display("{err} phase={phase_label} vec=%0d port={p.name}[%0d] gold=%b dut=%b", '
                        f"vec, bi, gold_o_{p.name}[bi], {tag}_o_{p.name}[bi]);"
                    )
                    out.append("            $finish;")
                    out.append("          end else checked = checked + 1;")
                    out.append("        end")
            if check_outputs_cond is not None:
                out.append("      end")
        return out

    # Number of vectors
    if design.sequential:
        n_vecs = 96
        exhaustive = False
    elif tot_in_bits <= 8:
        n_vecs = 1 << tot_in_bits
        exhaustive = True
    else:
        n_vecs = 256
        exhaustive = False

    lines.append("  initial begin")
    lines.append(f"    for (vec = 0; vec < {n_vecs}; vec = vec + 1) begin")
    if in_ports:
        lhs = "{" + ", ".join(f"in_{p.name}" for p in in_ports) + "}"
        if exhaustive:
            lines.append(f"      {lhs} = vec;")
        else:
            lines.append("      prng = prng * 32'd1664525 + 32'd1013904223;")
            lines.append(f"      {lhs} = (vec < 64) ? vec : prng[31:16] ^ prng[15:0];")

    # Phase 1: ext_en = 0
    for p in io_ports:
        lines.append(f"      ext_en_{p.name} = 0;")
    lines.append("      #1;")

    if any_io_read:
        float_terms = []
        for p in io_ports:
            if p.read_by_dut:
                for b in range(p.width):
                    float_terms.append(f"(probe_io_{p.name}[{b}] === 1'bz)")
        lines.append("      any_io_float = " + (" || ".join(float_terms) if float_terms else "1'b0") + ";")
        lines.extend(emit_checks("P1", "!any_io_float"))
    else:
        lines.extend(emit_checks("P1", None))

    # Phase 2a / 2b: externally drive every io bit left floating by gold_probe with pat and ~pat
    if io_ports:
        lines.append("      prng = prng * 32'd1664525 + 32'd1013904223;")
        for p in io_ports:
            for b in range(p.width):
                lines.append(f"      ext_en_{p.name}[{b}] = (probe_io_{p.name}[{b}] === 1'bz);")
            lines.append(f"      ext_val_{p.name} = prng[{p.width - 1}:0];")
        lines.append("      #1;")
        lines.extend(emit_checks("P2A", None))
        for p in io_ports:
            lines.append(f"      ext_val_{p.name} = ~ext_val_{p.name};")
        lines.append("      #1;")
        lines.extend(emit_checks("P2B", None))

    if has_clk:
        lines.append("      clk = 1; #1; clk = 0; #1;")

    lines.append("    end")
    lines.append('    $display("OK checked=%0d skipped_x=%0d", checked, skipped_x);')
    lines.append("    $finish;")
    lines.append("  end")
    lines.append("endmodule")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Runner for a single seed
# ---------------------------------------------------------------------------

def rename_top(text, new_name):
    return re.sub(r"\bmodule\s+top\b", f"module {new_name}", text, count=1)


HAS_INSIDE_ARG = "inside" in inspect.signature(T.resolve).parameters


def call_resolve(yosys, folder, reads, top, verilog, design):
    kw = dict(verilog=verilog, bidirectional=design.bidirectional)
    if HAS_INSIDE_ARG:
        kw["inside"] = design.inside
    return T.resolve(yosys, folder, reads, top, **kw)


def run_seed(seed, yosys, iverilog, vvp, simcells, base_tmp, kind_filter=None, run_synth=True, keep_dir=None):
    design = generate_design(seed, kind_filter)
    folder = Path(tempfile.mkdtemp(prefix=f"s{seed}_", dir=base_tmp))
    try:
        (folder / "s0.v").write_text(design.verilog, encoding="utf-8")
        orig_reads = ["read_verilog -sv s0.v"]

        # Step 1: resolve(..., verilog=True)
        d_res = folder / "res"
        d_res.mkdir()
        (d_res / "s0.v").write_text(design.verilog, encoding="utf-8")
        try:
            reads_v = call_resolve(yosys, d_res, orig_reads, "top", True, design)
        except Exception as exc:
            msg = str(exc)
            if "notif0" in design.verilog and "notif0" in msg:
                return dict(seed=seed, kind=design.kind, status="EXPECTED_REFUSAL", rewritten=False, detail=msg)
            if "dy[" in design.verilog and "nowrshmsk" not in design.verilog and "nowrshmsk" in msg:
                return dict(seed=seed, kind=design.kind, status="EXPECTED_REFUSAL", rewritten=False, detail=msg)
            return save_failure(seed, design, "RESOLVE_ERROR", msg, folder, keep_dir)

        rewritten = reads_v != orig_reads
        res_text = rename_top((d_res / "resolved.v").read_text(encoding="utf-8"), "dut_res") if rewritten else None

        # Step 2: resolve(..., verilog=False) + downstream driver pipeline
        syn_text = None
        if run_synth:
            d_syn = folder / "syn"
            d_syn.mkdir()
            (d_syn / "s0.v").write_text(design.verilog, encoding="utf-8")
            try:
                reads_j = call_resolve(yosys, d_syn, orig_reads, "top", False, design)
            except Exception as exc:
                return save_failure(seed, design, "RESOLVE_JSON_ERROR", str(exc), folder, keep_dir)

            if (reads_j != orig_reads) != rewritten:
                return save_failure(
                    seed, design, "RESOLVE_MODE_DIFF",
                    f"verilog=True returned {reads_v}, verilog=False returned {reads_j}", folder, keep_dir,
                )

            # Check bidirectional=True invariant on resolved.json
            if design.bidirectional and (d_syn / "resolved.json").exists():
                mod = json.loads((d_syn / "resolved.json").read_bytes())["modules"]["top"]
                tbuf_nets = {b for c in mod["cells"].values() if c["type"] == "$tribuf" for b in c["connections"].get("Y", [])}
                bad_ports = [n for n, p in mod["ports"].items() if p["direction"] == "output" and (tbuf_nets & set(p["bits"]))]
                if bad_ports:
                    return save_failure(
                        seed, design, "BIDIR_STILL_OUTPUT",
                        f"bidirectional=True left tri-state output(s) as output: {bad_ports}", folder, keep_dir,
                    )

            tribuf_cmd = "tribuf -logic" if (HAS_INSIDE_ARG and design.inside) else "tribuf"
            pipe = "; ".join([
                *reads_j,
                "hierarchy -check -top top",
                "proc",
                "flatten",
                tribuf_cmd,
                "opt_clean",
                "check -assert",
                "synth -flatten -noabc -top top",
                "write_verilog -noattr synth.v",
            ])
            done = subprocess.run(
                [yosys, "-Q", "-T", "-q", "-p", pipe],
                cwd=d_syn, capture_output=True, text=True, errors="replace", timeout=120,
                stdin=subprocess.DEVNULL,
                env=dict(os.environ, TEMP=str(d_syn), TMP=str(d_syn)),
            )
            if done.returncode:
                msg = (done.stdout + done.stderr).strip()[-600:]
                return save_failure(seed, design, "SYNTH_ERROR", msg, folder, keep_dir)
            syn_text = rename_top((d_syn / "synth.v").read_text(encoding="utf-8"), "dut_syn")

        # Step 3: Co-simulate gold, resolved.v, and synth.v in Icarus
        if not rewritten and not run_synth:
            return dict(seed=seed, kind=design.kind, status="PASS", rewritten=False, detail="")

        tb = build_testbench(design, has_res=rewritten, has_syn=(syn_text is not None))
        parts = ["`timescale 1ns/1ns\n", design.verilog]
        if res_text is not None:
            parts.append(res_text)
        if syn_text is not None:
            parts.append(syn_text)
        parts.append(tb)
        (folder / "all.v").write_text("\n".join(parts), encoding="utf-8")

        cmd_iv = [iverilog, "-g2012", "-s", "bench", "-o", "sim.vvp"]
        if simcells:
            cmd_iv += ["-l", simcells]
        cmd_iv.append("all.v")
        comp = subprocess.run(cmd_iv, cwd=folder, capture_output=True, text=True, errors="replace", timeout=60)
        if comp.returncode:
            msg = (comp.stdout + comp.stderr).strip()[-600:]
            return save_failure(seed, design, "COMPILE_ERROR", msg, folder, keep_dir)

        sim = subprocess.run([vvp, "sim.vvp"], cwd=folder, capture_output=True, text=True, errors="replace", timeout=60)
        out = (sim.stdout + sim.stderr).strip()
        if sim.returncode or not out.startswith("OK "):
            status = "MISMATCH_RES" if "MISMATCH_RES" in out else ("MISMATCH_SYN" if "MISMATCH_SYN" in out else "SIM_ERROR")
            return save_failure(seed, design, status, out[:600], folder, keep_dir)

        return dict(seed=seed, kind=design.kind, status="PASS", rewritten=rewritten, detail=out)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def save_failure(seed, design, status, detail, folder, keep_dir):
    if keep_dir:
        dst = Path(keep_dir) / f"seed_{seed}_{design.kind}_{status}"
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(folder, dst, dirs_exist_ok=True)
        (dst / "info.txt").write_text(
            f"seed={seed}\nkind={design.kind}\ninside={design.inside}\nbidirectional={design.bidirectional}\n"
            f"status={status}\ndetail={detail}\n",
            encoding="utf-8",
        )
    return dict(seed=seed, kind=design.kind, status=status, rewritten=None, detail=detail)


def parse_seeds(spec):
    if "-" in spec:
        a, b = spec.split("-", 1)
        return range(int(a), int(b) + 1)
    n = int(spec)
    return range(n, n + 1)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Fuzz scripts/open_tristate.py with Icarus + Yosys synth verification.")
    ap.add_argument("--seeds", default="0-199", help="inclusive seed range A-B or single seed N (default: 0-199)")
    ap.add_argument("--jobs", type=int, default=4, help="parallel worker threads (default: 4, max recommended: 4)")
    ap.add_argument("--yosys", default=None, help="path to yosys / fpgaflow-synth executable")
    ap.add_argument("--iverilog", default=None, help="path to iverilog executable")
    ap.add_argument("--vvp", default=None, help="path to vvp executable")
    ap.add_argument("--simcells", default=None, help="path to yosys simcells.v")
    ap.add_argument("--kind", choices=[k for k, _ in KINDS], default=None, help="run only one generator kind")
    ap.add_argument("--no-synth", action="store_true", help="skip downstream Yosys synth pipeline (Task 2)")
    ap.add_argument("--tmp", default=None, help="base temp directory")
    ap.add_argument("--keep-failures", default=None, help="directory to copy failing seed workdirs into")
    args = ap.parse_args(argv)

    yosys = args.yosys or find_tool("fpgaflow-synth", "yosys")
    iverilog = args.iverilog or find_tool("iverilog")
    vvp = args.vvp or find_tool("vvp")
    simcells = args.simcells or find_simcells(yosys)

    seeds = list(parse_seeds(args.seeds))
    jobs = max(1, min(args.jobs, 4))
    if args.keep_failures:
        Path(args.keep_failures).mkdir(parents=True, exist_ok=True)

    base_tmp = Path(args.tmp) if args.tmp else Path(tempfile.mkdtemp(prefix="fuzz_open_tristate_"))
    base_tmp.mkdir(parents=True, exist_ok=True)
    own_tmp = args.tmp is None

    t0 = time.monotonic()
    by_kind = Counter()
    rewritten_by_kind = Counter()
    failures = []
    passed = 0
    refused_expected = 0
    rewritten_total = 0

    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [
                pool.submit(
                    run_seed, s, yosys, iverilog, vvp, simcells, base_tmp,
                    args.kind, not args.no_synth, args.keep_failures,
                )
                for s in seeds
            ]
            for fut in as_completed(futs):
                res = fut.result()
                by_kind[res["kind"]] += 1
                if res["status"] == "PASS":
                    passed += 1
                    if res["rewritten"]:
                        rewritten_total += 1
                        rewritten_by_kind[res["kind"]] += 1
                elif res["status"] == "EXPECTED_REFUSAL":
                    refused_expected += 1
                else:
                    failures.append(res)
    finally:
        if own_tmp:
            shutil.rmtree(base_tmp, ignore_errors=True)

    elapsed = time.monotonic() - t0
    failures.sort(key=lambda r: r["seed"])
    print(
        f"Ran {len(seeds)} designs in {elapsed:.1f}s ({jobs} workers): "
        f"{passed} passed ({rewritten_total} rewritten), {refused_expected} expected refusals, {len(failures)} failed"
    )
    print("By kind:")
    for k, _ in KINDS:
        if by_kind[k]:
            k_fail = sum(1 for f in failures if f["kind"] == k)
            print(f"  {k:20s} total={by_kind[k]:4d} rewritten={rewritten_by_kind[k]:4d} failed={k_fail:4d}")
    if failures:
        status_counts = Counter(f["status"] for f in failures)
        print("Failure breakdown:", dict(status_counts))
        print("Sample failures (first 30):")
        for f in failures[:30]:
            first_line = f["detail"].splitlines()[0] if f["detail"] else ""
            print(f"  seed={f['seed']:4d} kind={f['kind']:18s} status={f['status']:18s} {first_line}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
