#!/usr/bin/env python3
"""Replay generated testbench inputs on a decoded, synchronous gate netlist.

Only accept circuits that stay binary by construction. Every storage bit must
have a known initial value and share the testbench's positive clock edge. No
clock-as-data, black boxes, undriven nets, combinational loops, or X/Z inputs.
Any unsupported case or failed cross-check goes back to full Icarus simulation.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


def require(condition, why):
    if not condition:
        raise ValueError(why)


def compile_logic(module, reference, clock, ignore):
    # Only integer indexes and fixed expressions enter the generated program.
    # Never copy a Verilog identifier, literal, or expression into C.
    def index(bit):
        if bit in ("0", "1"):
            return int(bit)
        require(type(bit) is int and 2 <= bit < 1_000_000, "unknown or invalid bit")
        return bit

    def one(bits):
        require(len(bits) == 1, "expected scalar cell pin")
        return index(bits[0])

    ports = module["ports"]
    require(set(ports) == set(reference), "port set changed")
    clk = one(ports[clock]["bits"])
    require(ports[clock]["direction"] == "input" and clk > 1, "invalid clock")
    inputs, outputs = [], []
    for name, src in reference.items():
        port = ports[name]
        require(port["direction"] == src["direction"] and len(port["bits"]) == len(src["bits"]),
                "port direction or width changed")
        if name == clock:
            continue
        bits = [index(b) for b in reversed(port["bits"])]  # $fdisplay %b
        require(clk not in bits, "clock used as data")
        if port["direction"] == "input":
            inputs.extend(bits)
        else:
            require(port["direction"] == "output", "bidirectional port")
            if name not in ignore:
                outputs.append(bits)
    require(inputs and outputs and len(inputs) < 65536, "unsupported I/O size")
    require(len(set(inputs)) == len(inputs) and min(inputs) > 1, "aliased input")
    init = {}
    for wire in module["netnames"].values():
        value = wire.get("attributes", {}).get("init")
        if value is not None:
            bit = one(wire["bits"])
            require(value in ("0", "1") and init.get(bit, value) == value, "invalid initialization")
            init[bit] = value

    driven = {0, 1, clk, *inputs}
    regs, logic = {}, {}
    binary = {"$and": "&", "$or": "|", "$xor": "^", "$logic_and": "&", "$logic_or": "|"}
    require(len(module["cells"]) <= 30000, "large gate network")
    for cell in module["cells"].values():
        kind = cell["type"]
        if kind == "$scopeinfo" and not cell["connections"]:
            continue
        if kind == "$shiftx":
            # Yosys encodes the Nexus LUT read as a variable bit-select.
            # Restrict it to complete constant tables and unsigned indices.
            table, address = cell["connections"]["A"], cell["connections"]["B"]
            require(1 <= len(address) <= 4 and len(table) == 1 << len(address)
                    and all(v in ("0", "1") for v in table)
                    and int(cell["parameters"]["B_SIGNED"], 2) == 0, "unsupported bit-select")
            dst = one(cell["connections"]["Y"])
            bits = [index(b) for b in address]
            require(dst not in driven and clk not in bits, "invalid LUT connection")
            mask = int("".join(reversed(table)), 2)
            shift = " | ".join(f"(v[{b}] << {i})" for i, b in enumerate(bits))
            logic[dst] = (bits, f"({mask}u >> ({shift})) & 1u")
            driven.add(dst)
            continue
        pins = {k: one(v) for k, v in cell["connections"].items()}
        if kind == "$dff":
            require(set(pins) == {"CLK", "Q", "D"} and pins["CLK"] == clk
                    and int(cell["parameters"]["CLK_POLARITY"], 2) == 1, "other clock")
            dst = pins["Q"]
            require(dst in init and pins["D"] != clk, "unknown state or clock as data")
            regs[dst] = pins["D"]
        else:
            require(clk not in pins.values(), "clock used as data")
            dst = pins.pop("Y")
            if kind in ("$mux", "$_MUX_") and set(pins) == {"A", "B", "S"}:
                expression = "v[{S}] ? v[{B}] : v[{A}]"
            elif kind in binary and set(pins) == {"A", "B"}:
                expression = "v[{A}] " + binary[kind] + " v[{B}]"
            elif kind in ("$logic_not", "$not", "$_NOT_") and set(pins) == {"A"}:
                expression = "!v[{A}]"
            else:
                raise ValueError("unsupported cell " + kind)
            logic[dst] = (list(pins.values()), expression.format(**pins))
        require(dst not in driven, "multiple drivers")
        driven.add(dst)
    require(set(init) == set(regs) and regs, "unsupported storage")
    require(all(bit in driven for bus in outputs for bit in bus)
            and all(bit in driven for bit in regs.values()), "undriven net")

    # Topological order, with each DFF output a source until all D pins settle.
    ready = driven.difference(logic)
    pending, dependents, queue = {}, {}, []
    for dst, (args, _) in logic.items():
        pending[dst] = len(args)
        for bit in args:
            if bit in ready:
                pending[dst] -= 1
            else:
                dependents.setdefault(bit, []).append(dst)
        if not pending[dst]:
            queue.append(dst)
    for bit in queue:
        for dst in dependents.get(bit, []):
            pending[dst] -= 1
            if not pending[dst]:
                queue.append(dst)
    require(len(queue) == len(logic), "undriven net or combinational loop")

    lines = ["#include <stdio.h>", "int main(void) {",
             f"static unsigned char v[{max(driven)+1}], next[{len(regs)}];",
             f"char input[{len(inputs)+2}];", "int cycle = 0;", "v[1] = 1;"]
    lines.extend(f"v[{q}] = {int(init[q])};" for q in regs)
    lines.extend(["while (fgets(input, sizeof input, stdin)) {",
                  f"if (input[{len(inputs)}] != '\\n') return 2;",
                  f"for (int i=0; i<{len(inputs)}; ++i) if (input[i]!='0' && input[i]!='1') return 2;"])
    lines.extend(f"v[{b}] = input[{i}] - '0';" for i, b in enumerate(inputs))
    lines.extend(f"v[{b}] = {logic[b][1]};" for b in queue)
    lines.append('printf("%d", cycle++);')
    for bus in outputs:
        lines.append("putchar(' ');")
        lines.extend(f"putchar('0' + v[{b}]);" for b in bus)
    lines.append("putchar('\\n');")
    lines.extend(f"next[{i}] = v[{d}];" for i, d in enumerate(regs.values()))
    lines.extend(f"v[{q}] = next[{i}];" for i, q in enumerate(regs))
    lines.extend(["}", "return ferror(stdin) || fflush(stdout);", "}"])
    return "\n".join(lines) + "\n"


def ice40_model(yosys, top):
    # Only the single-module, flat logic emitted by icebox_vlog. Do not lower
    # other behavioural Verilog (delays, pulls, initial blocks or external IP).
    with open("gate.v") as f:
        for line in f:
            if line.strip() and not line.startswith(("//", "module ", "endmodule", "wire ", "reg ", "assign ", "/* FF ")):
                raise ValueError("non-logic netlist")
            if not line.startswith("//") and any(t in line for t in ("#", "@(", "1'bx", "1'bz")):
                require("always @(posedge " in line and "#" not in line and "1'bx" not in line and "1'bz" not in line,
                        "unsupported edge, delay or undefined value")
    subprocess.run([yosys, "-q", "-p",
                    "read_verilog gate.v; hierarchy -auto-top -check; proc; check -assert; write_json logic.json"],
                   check=True, timeout=20)
    modules = json.loads(Path("logic.json").read_bytes())["modules"]
    require(len(modules) == 1 and top in modules, "not a flat design")
    return modules[top]


def prepare_cells(raw, family):
    """Allow only models whose binary, synchronous behavior is shared with vvp."""
    cells = raw["cells"]
    require(0 < len(cells) <= 5000 and not raw.get("memories"), "unsupported circuit size or RAM")
    for name, cell in list(cells.items()):
        kind, params, pins = cell["type"], cell["parameters"], cell["connections"]
        if family == "machxo2":
            if kind == "MACHXO_DCC" and set(pins) == {"CLKI", "CLKO"} and not params:
                # No enable pin. The simulation model's tri1 keeps the buffer on.
                cell["type"] = "DCCA"
                continue
            if kind == "MACHXO_EBR" and set(pins) <= {"CLKA", "CLKB"} and not params:
                # Unused RAM site reached by clock routing, with no data or outputs.
                del cells[name]
                continue
            require(kind == "MACHXO_SLICE" and params.get("REGMODE", "FF") == "FF",
                    "unsupported MachXO block " + kind)
            # Match the tri0/tri1 inputs in tools/machxo_slice_sim.v.
            for pin in ("A0 B0 C0 D0 A1 B1 C1 D1 M0 M1 FCI FXA FXB CLK LSR CE DI0 DI1 "
                        "WD0 WD1 WAD0 WAD1 WAD2 WAD3 WRE WCK").split():
                pins.setdefault(pin, ["1" if pin == "CE" else "0"])
        elif family == "ecp5":
            require(kind == "ECP5_SLICE", "unsupported ECP5 block " + kind)
            # An open reset is Z. The model's synchronous 'if (muxlsr)'
            # takes its false branch. No substitution on data or clock pins.
            if "LSR" not in pins:
                require(params.get("LSRMUX", "LSR") == "LSR", "inverted floating reset")
                pins["LSR"] = ["0"]
        else:
            require(family == "nexus" and kind in ("NX_FF", "NX_COMB"), "unsupported block " + kind)
        require(params.get("MODE", "LOGIC") in ("LOGIC", "CCU2")
                and params.get("SRMODE", "LSR_OVER_CE") == "LSR_OVER_CE", "RAM or asynchronous mode")


def connect_pads(wrapper, raw):
    # Yosys cannot read Icarus' hierarchical references to escaped net names.
    # Use the raw output port only when it aliases exactly the same signal.
    ports = []

    def connect(match):
        bit, net = match.groups()
        port = raw["ports"][bit + "$I"]
        require(port["direction"] == "output" and port["bits"] == raw["netnames"][net]["bits"],
                "pad signal differs from output port")
        ports.append(f".\\{bit}$I ({bit})")
        return ""

    wrapper = re.sub(r"assign (\S+) = gate_raw_i\.\\(\S+) ;", connect, wrapper)
    require(ports and "gate_raw_i." not in wrapper and wrapper.count("gate_raw_i(") == 1,
            "unsupported pad wiring")
    return wrapper.replace("gate_raw_i(", "gate_raw_i(" + ", ".join(ports) + ", ")


def lattice_model(yosys, top, family, library, work):
    """Flatten the *simulation* netlist without any reference to the gold design."""
    require(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", top), "unsupported top name")
    wrapper = Path("gate.v").read_text()
    require(not any(t in wrapper for t in ("inout", "?", "'", "#", "@")), "non-wiring wrapper")
    root = Path(__file__).resolve().parents[1]
    (work / "gate_raw.v").symlink_to(Path("gate_raw.v").resolve())

    def read(commands):
        subprocess.run([yosys, "-q", "-p", commands + "; write_json model.json"],
                       cwd=work, check=True, timeout=20)
        return json.loads((work / "model.json").read_bytes())["modules"]

    modules = read("read_verilog gate_raw.v")
    raw = modules["gate_raw"]
    prepare_cells(raw, family)
    (work / "raw.json").write_text(json.dumps({"modules": {"gate_raw": raw}}))
    if family == "nexus":
        shutil.copy(root / "tools/nexus_slice_sim.v", work)
        models = "read_verilog nexus_slice_sim.v"
    else:
        cells = Path(library).resolve(strict=True)
        require(re.fullmatch(r"cells_sim(_[a-z0-9]+)?\.v", cells.name), "unknown library")
        (work / "cells").symlink_to(cells.parent)
        shutil.copy(root / "lib/ecp5/formal_cells.v", work)
        models = f"read_verilog -overwrite -D NO_INCLUDES cells/{cells.name}; read_verilog -overwrite formal_cells.v "
        if family == "ecp5":
            wrapper = connect_pads(wrapper, raw)
            shutil.copy(root / "lib/ecp5/trellis_slice_sim.v", work)
            header = Path("gate_raw.v").read_text().split("module gate_raw(", 1)[0]
            (work / "slice.v").write_text(header)
            models += "trellis_slice_sim.v slice.v"
        else:
            shutil.copy(root / "lib/machxo/formal_slice.v", work)
            models += "formal_slice.v"
    (work / "top.v").write_text(wrapper)
    # Preserve don't cares. A remaining X, Z or undriven wire rejects replay.
    return read(models + "; read_json raw.json; read_verilog top.v; hierarchy -check -top " + top
                + "; proc -noopt; flatten -noscopeinfo; opt_expr -keepdc; opt_clean; simplemap t:$mux;"
                " opt_expr -keepdc; clean -purge; check -assert")[top]


def simulate(exe, rtl, gate, cycles):
    with (rtl / "inputs.txt").open("rb") as inputs, (gate / "replay.txt").open("wb") as trace:
        subprocess.run([exe], stdin=inputs, stdout=trace, check=True, timeout=60)
    with (gate / "trace.txt").open("rb") as guard, (gate / "replay.txt").open("rb") as trace, \
            (rtl / "trace.txt").open("rb") as expected:
        for i in range(64):
            line = guard.readline()
            require(line and line == trace.readline(), f"Icarus mismatch at cycle {i}")
            rtl_line = expected.readline()
            require(len(rtl_line) == len(line) and all(a == b or a == ord("x")
                    for a, b in zip(rtl_line, line)), f"RTL mismatch at cycle {i}")
        require(not guard.readline(), "unexpected Icarus guard length")
        for i in range(64, cycles + 1):
            line = trace.readline()
            require(line and line == expected.readline(), f"RTL mismatch at cycle {i}")
        require(not trace.readline() and not expected.readline(), "incorrect trace length")
    print(f"Replayed {cycles + 1} cycles on {gate.name}. First 64 match Icarus.")


def replay(family, yosys, top, clock, cycles, library):
    reference = json.loads(Path("../ports.json").read_bytes())["modules"][top]["ports"]
    pairs = [(Path("../rtl"), Path("../gate"))]
    if family == "machxo2":
        pairs.append((Path("../rtl2"), Path("../gate2")))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        model = (ice40_model(yosys, top) if family == "ice40"
                 else lattice_model(yosys, top, family, library, work))
        source = compile_logic(model, reference, clock, set(os.environ.get("CHECK_IGNORE", "").split()))
        exe = work / "simulate"
        subprocess.run(["cc", "-O0", "-std=c99", "-pipe", "-x", "c", "-", "-o", exe],
                       input=source.encode("ascii"), check=True, timeout=20)
        for rtl, gate in pairs:
            simulate(exe, rtl, gate, cycles)
        for _, gate in pairs:
            os.replace(gate / "replay.txt", gate / "trace.txt")


if __name__ == "__main__":
    try:
        replay(*sys.argv[1:5], int(sys.argv[5]), sys.argv[6])
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        print("Using full Icarus simulation:", exc)
        sys.exit(1)
