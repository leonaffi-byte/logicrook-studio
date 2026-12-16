"""Check private simulation LUTs against Yosys indexed selects and four-state Verilog."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path


def fixture():
    """Exercise dynamic addresses, tied pins, shared tables and ordinary selects."""
    pins = [2, 3, 4, 5]
    cells = {}
    results = []

    def select(table, address, width=1, signed=False):
        out = list(range(10 + len(results), 10 + len(results) + width))
        results.extend(out)
        cells[f"sel{len(cells)}"] = {
            "type": "$shiftx",
            "parameters": dict(A_WIDTH=len(table), B_WIDTH=len(address), Y_WIDTH=width,
                               A_SIGNED=0, B_SIGNED=int(signed)),
            "connections": dict(A=table, B=address, Y=out),
        }

    data = list("1000011011010100")
    for width in range(1, 5):
        bits = data[:1 << width]
        select(bits, pins[:width])
        select(bits, pins[:width][::-1])
        # X or Z in any dynamic position must still produce X.
        select(["1"] * len(bits), pins[:width])
    select(data, [2, "1", 3, "0"])
    select(data, ["1", 4, "0", 5])
    select(data, [2, 2, 3, 3])

    # These cannot be represented by the binary truth table shortcut.
    select(data, [2, 3, "x", 4])
    select(data, [2, 3, "z", 4])
    select(["x", "1", "z", "0"], pins[:2])
    select(data[:-1], pins)
    select(data, pins, signed=True)
    select(data, pins, width=2)
    select(pins, pins[:2])
    ports = dict(addr=dict(direction="input", bits=pins),
                 result=dict(direction="output", bits=results))
    return {"modules": {"dut": dict(ports=ports, cells=cells)}}, len(results)


BENCH = r"""
module tb;
  reg [3:0] addr;
  wire [WIDTH-1:0] plain_out, first_out, second_out;
  integer row, bitpos;
  dut original(addr, plain_out);
  gate first(addr, first_out);
  replay second(addr, second_out);
  initial begin
    for (row = 0; row < 256; row = row + 1) begin
      for (bitpos = 0; bitpos < 4; bitpos = bitpos + 1)
        case ((row >> (2 * bitpos)) & 3)
          0: addr[bitpos] = 1'b0;
          1: addr[bitpos] = 1'b1;
          2: addr[bitpos] = 1'bx;
          3: addr[bitpos] = 1'bz;
        endcase
      #1;
      if (plain_out !== first_out || first_out !== second_out)
        $fatal(1, "addr=%b expected=%b got=%b replay=%b", addr, plain_out, first_out, second_out);
    end
    $display("Checked all 256 four-state addresses");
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
    assert gate.count("  __fpgaflow_lut") == 15
    assert gate.count(" +: ") == 7
    assert 0 < gate.count("primitive __fpgaflow_lut") < 15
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
