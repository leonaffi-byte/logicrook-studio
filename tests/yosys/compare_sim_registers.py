"""Compare private clock groups and carry primitives against the ordinary Verilog writer."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def fixture():
    ports = {name: dict(direction="input", bits=[bit])
             for bit, name in enumerate(["clk", "rst", "en", "a", "b", "c"], 2)}
    cells = {}
    nets = {}
    outputs = []

    def add(kind, parameters, **connections):
        cells[f"cell{len(cells)}"] = dict(type="$" + kind, parameters=parameters,
                                          connections={p: [bit] for p, bit in connections.items()})

    # Exercise both priorities, both polarities and mixed reset values within a group.
    for kind in ("dff", "dffe", "sdff", "sdffe", "sdffce", "adff"):
        for rising in (0, 1):
            for data in (5, 6):
                out = 100 + len(outputs)
                outputs.append(out)
                args = dict(WIDTH=1, CLK_POLARITY=rising)
                pins = dict(CLK=2, D=data, Q=out)
                if "e" in kind:
                    args["EN_POLARITY"] = rising
                    pins["EN"] = 4
                if kind.startswith("s"):
                    args.update(SRST_POLARITY=1 - rising, SRST_VALUE=str(data - 5))
                    pins["SRST"] = 3
                if kind == "adff":
                    args.update(ARST_POLARITY=rising, ARST_VALUE=str(data - 5))
                    pins["ARST"] = 3
                add(kind, args, **pins)

    def gate(op, a, b):
        y = 200 + len(cells)
        add("logic_" + op, dict(A_SIGNED=0, B_SIGNED=0, A_WIDTH=1, B_WIDTH=1, Y_WIDTH=1), A=a, B=b, Y=y)
        return y

    for case in ("carry", "shared", "public", "different"):
        ab = gate("and", 5, 6)
        either = gate("or", 5, 7 if case == "different" else 6)
        if case == "shared":
            outputs.append(ab)
        if case == "public":
            nets["observe"] = dict(hide_name=0, bits=[either])
        outputs.append(gate("or", ab, gate("and", either, 7)))
    ports["q"] = dict(direction="output", bits=outputs[:24])
    ports["carry"] = dict(direction="output", bits=outputs[24:])
    return {"modules": {"dut": dict(ports=ports, cells=cells, netnames=nets)}}, len(outputs)


BENCH = r"""
module tb;
  reg clk, rst, en, a, b, c;
  reg [3:0] states;
  wire [WIDTH-1:0] ref_q, q, replay_q;
  integer i, j;
  dut ref_model(.q(ref_q[23:0]), .carry(ref_q[WIDTH-1:24]), .*);
  gate first(.q(q[23:0]), .carry(q[WIDTH-1:24]), .*);
  replay second(.q(replay_q[23:0]), .carry(replay_q[WIDTH-1:24]), .*);
  task check;
    begin
      #1;
      if (q !== ref_q || q !== replay_q)
        $fatal(1, "inputs=%b expected=%b actual=%b replay=%b", {clk,rst,en,a,b,c}, ref_q, q, replay_q);
    end
  endtask
  initial begin
    states = 4'bzx10;
    clk = 0;
    for (i = 0; i < 1024; i = i + 1) begin
      a = states[i & 3];
      b = states[(i >> 2) & 3];
      c = states[(i >> 4) & 3];
      en = states[(i >> 6) & 3];
      rst = states[(i >> 8) & 3];
      check;
      for (j = 0; j < 4; j = j + 1) begin
        clk = states[j]; check;
        clk = states[(j+2) & 3]; check;
      end
    end
    $display("Checked 1024 four-state input combinations and 8192 clock updates");
  end
endmodule
"""


def compare(original, candidate, work, iverilog, vvp):
    design, width = fixture()
    (work / "in.json").write_text(json.dumps(design), encoding="utf-8")
    (work / "tb.v").write_text(BENCH.replace("WIDTH", str(width)), encoding="utf-8")
    for exe, name in ((original, "old"), (candidate, "new")):
        script = (
            f"read_json in.json; write_verilog -noattr {name}.v; "
            "scratchpad -set fpgaflow.sim_luts 1; rename dut gate; "
            f"write_verilog -noattr {name}_gate.v; rename gate replay; "
            f"write_verilog -noattr {name}_replay.v; "
            f"scratchpad -unset fpgaflow.sim_luts; rename replay dut; write_verilog -noattr {name}_off.v"
        )
        subprocess.run([exe, "-q", "-p", script], cwd=work, check=True)
    plain = (work / "old.v").read_bytes()
    assert plain == (work / "new.v").read_bytes() == (work / "new_off.v").read_bytes()
    gate = (work / "new_gate.v").read_text(encoding="utf-8")
    assert gate.count("  __fpgaflow_maj3 (") == 1
    assert gate.count("always @") == 14  # ten synchronous groups plus four asynchronous registers
    subprocess.run([iverilog, "-g2012", "-s", "tb", "-o", "check.vvp",
                    "old.v", "new_gate.v", "new_replay.v", "tb.v"], cwd=work, check=True)
    subprocess.run([vvp, "-n", "check.vvp"], cwd=work, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        compare(args.original.resolve(strict=True), args.candidate.resolve(strict=True),
                Path(tmp), args.iverilog, args.vvp)
