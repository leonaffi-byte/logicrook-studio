#!/usr/bin/env python3
"""Simulate inferred xc7 products against RTL, including ineligible mappings."""
import argparse
import csv
import json
import os
from pathlib import Path
import subprocess

EXE = ".exe" if os.name == "nt" else ""
CASES = [(w, e, "pair") for w, e in [(9, 0), (12, 1), (16, 4), (18, 12)]]
CASES += [(16, 4, k) for k in ("chain", "tap", "init", "keep", "reset", "enable", "signed", "wrap", "truncated")]


def example(width=16, extra=4, kind="pair"):
    pw = 2 * width - int(kind == "truncated")
    bits = pw + extra
    reset_b = "other" if kind == "reset" else "rst"
    enable_b = "other" if kind == "enable" else "ce"
    expose = "p[0]" if kind == "tap" else "1'b0"
    keep = "(* keep *)" if kind == "keep" else ""
    init = "= 1" if kind == "init" else ""
    cast = "$signed" if kind == "signed" else "$unsigned"
    wrap = f"wire [{pw-1}:0] low = p + bias[{pw-1}:0];" if kind == "wrap" else ""
    first = "low" if kind == "wrap" else f"{cast}(p)"
    base = "bias + " if kind == "chain" else ""
    return f"""module dot(input clk, rst, ce, other,
    input signed [{width-1}:0] a,b,c,d, input [{bits-1}:0] bias,
    output [{bits-1}:0] sum, output tap);
    {keep} reg [{pw-1}:0] p {init};
    reg [{pw-1}:0] q;
    always @(posedge clk) begin
        if (rst) p <= 0;
        else if (ce) p <= a*b;
        if ({reset_b}) q <= 0;
        else if ({enable_b}) q <= c*d;
    end
    {wrap}
    assign sum = {base}{first} + {cast}(q);
    assign tap = {expose};
endmodule
"""


def bench(width, extra, kind):
    bits = 2 * width - int(kind == "truncated") + extra
    return f"""`timescale 1ns/1ps
module tb;
    reg clk=0, rst=1, ce=1, other=1;
    reg signed [{width-1}:0] a=0,b=0,c=0,d=0;
    reg [{bits-1}:0] bias=0;
    wire [{bits-1}:0] expected, actual;
    wire t1,t2;
    dot gold(clk,rst,ce,other,a,b,c,d,bias,expected,t1);
    gate mapped(clk,rst,ce,other,a,b,c,d,bias,actual,t2);
    integer n, seed=23;
    function signed [{width-1}:0] bound(input integer sel);
        case(sel)
            0: bound=0;
            1: bound=1;
            2: bound=-1;
            3: bound={width}'h{1 << (width-1):x};
            default: bound={width}'h{(1 << (width-1))-1:x};
        endcase
    endfunction
    initial begin
        // Exercise the input buffers before reset so the behavioral DSP model
        // evaluates even when all four operands are zero in cycle zero.
        #1 a=1; b=3; c=-5; d=2;
        #10 clk=1; #5 clk=0;
        for(n=0; n<2048; n=n+1) begin
            rst = n%163 == 126;
            ce = n%5 != 3 || n<625;
            other = n%7 == 5;
            bias = {{$random(seed), $random(seed)}};
            if(n < 625) begin
                a=bound(n%5); b=bound(n/5%5); c=bound(n/25%5); d=bound(n/125%5);
            end else begin
                a=$random(seed); b=$random(seed); c=$random(seed); d=$random(seed);
            end
            #10 clk=1; #5;
            if ((^expected === 1'bx) || (expected !== actual) || (t1 !== t2))
                $fatal(1,"cycle %d expected %h got %h", n,expected,actual);
            clk=0;
        end
        $display("PASSED 2048");
        $finish;
    end
endmodule
"""


def run(cmd, work, log, env):
    result = subprocess.run(cmd, cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=90, text=True, encoding="utf8", errors="replace")
    (work / log).write_text(result.stdout, encoding="utf8")
    if result.returncode:
        raise ValueError(f"{work} {log}\n{result.stdout[-550:]}")
    return result.stdout


def check(tc, root, width, extra, kind):
    folder = root / f"{kind}_{width}_{extra}"
    folder.mkdir()
    (folder / "dot.v").write_text(example(width, extra, kind), encoding="utf8")
    (folder / "tb.v").write_text(bench(width, extra, kind), encoding="utf8")
    tools = tc / "bin"
    env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ["PATH"],
               YOSYS_DATDIR=str(tc / "share/yosys"))
    # Use an intermediate netlist for the disabled control. Both versions
    # must agree after DSP inference when the rewrite was declined.
    start = ("read_verilog dot.v; hierarchy -top dot; scratchpad -set xilinx_dsp.multonly 1; "
             "synth_xilinx -family xc7 -top dot -run :coarse; select dot; ")
    finish = ("select -clear; scratchpad -unset xilinx_dsp.multonly; xilinx_dsp -family xc7 * t:$add %d; "
              "synth_xilinx -family xc7 -top dot -run coarse:; flatten -noscopeinfo; check -assert; "
              "rename dot gate; write_verilog -noattr gate.v")
    flags = "scratchpad -set fpgaflow.xc7.product_pairs 1; "
    synth = tools / ("fpgaflow-synth" + EXE)
    run([synth, "-p", start + "write_json -selected original.json"], folder, "control.log", env)
    log = run([synth, "-p", flags + start + "write_json -selected paired.json; " + finish], folder, "map.log", env)
    def module(name):
        return json.loads((folder / name).read_bytes())["modules"]["dot"]
    before, after = module("original.json"), module("paired.json")
    paired = kind in ("chain", "pair")
    if ("combined 1 registered product pairs" in log) != paired or (before != after) != paired:
        raise ValueError(f"Unexpected transformation in {folder}")
    dsps = [c for c in after["cells"].values() if c["type"] == "DSP48E1"]
    if len(dsps) != 2:
        raise ValueError(f"Expected two DSPs in {folder}")
    if paired:
        source, sink = sorted(dsps, key=lambda c: int(c["parameters"]["PREG"], 2))
        cascade = source["connections"]["PCOUT"]
        if (len(set(cascade)) != 48 or cascade != sink["connections"]["PCIN"]
                or int(sink["parameters"]["PREG"], 2) != 1):
            raise ValueError(f"Incorrect cascade in {folder}")
    run([tools / ("iverilog" + EXE), "-g2012", "-s", "tb", "-o", "test.vvp",
         "dot.v", "gate.v", "tb.v", tc / "share/yosys/xilinx/cells_sim.v"], folder, "compile.log", env)
    if "PASSED 2048" not in run([tools / ("vvp" + EXE), "test.vvp"], folder, "test.log", env):
        raise ValueError(f"Simulation did not finish in {folder}")
    return dict(kind=kind, width=width, extra=extra, paired=paired, dsp=len(dsps), cycles=2048, mismatches=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True)
    with (work / "cases.csv").open("x", newline="", encoding="utf8") as out:
        for i, case in enumerate(CASES):
            row = check(args.toolchain.resolve(), work, *case)
            if not i:
                writer = csv.DictWriter(out, fieldnames=list(row), lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            out.flush()
            print(row, flush=True)


if __name__ == "__main__":
    main()
