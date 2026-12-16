"""Compare the patched Yosys JSON writer with an unmodified writer from the same build."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

DESIGN = r"""
(* note = "text  with \"quotes\" and a \\ path" *)
module stage #(parameter MASK = 4'b10xz, parameter LABEL = "01xz  ")
  (input clk, input signed [3:6] addr, input [7:0] data, output [7:0] q);
  (* keep, label = "a  b", amount = -3 *) reg [7:0] words [2:9];
  always @(posedge clk) words[addr] <= data;
  assign q = words[addr] ^ {MASK, 2'bz1, 2'b0x};
endmodule
module top(input clk, input signed [6:3] a, output [7:0] q, output result);
  wire [7:0] \with.a$symbol ;
  assign \with.a$symbol = {a, 4'bxx10};
  stage u(clk, a, \with.a$symbol , q);
  assign result = a[3] && a[4];
endmodule
"""

COMMAND = """
read_verilog sample.v
proc
write_json modules.json
write_json -compat-int ints.json
write_json -noscopeinfo scopes.json
select stage
write_json -selected selected.json
json -o pass.json top
select -clear
hierarchy -top top
flatten
memory
opt
techmap
opt
write_json -aig aig.json
"""


def unique_pairs(items):
    if len(dict(items)) != len(items):
        raise ValueError("duplicate JSON key")
    return dict(items)


def compare(original, candidate, root):
    def generate(exe, subdir, mode):
        work = root / subdir
        work.mkdir()
        (work / "sample.v").write_text(DESIGN, encoding="ascii")
        (work / "commands.ys").write_text(COMMAND, encoding="ascii")
        env = os.environ.copy()
        env.pop("FPGAFLOW_COMPACT_JSON", None)
        if mode is not None:
            env["FPGAFLOW_COMPACT_JSON"] = mode
        subprocess.run([str(exe), "-Q", "-q", "-s", "commands.ys"], cwd=work, env=env, check=True)
        return {p.name: p.read_bytes() for p in work.glob("*.json")}

    baseline = generate(original, "baseline", None)
    assert set(baseline) == {"modules.json", "ints.json", "scopes.json", "selected.json", "pass.json", "aig.json"}
    for disabled in (None, "0", "10"):
        assert baseline == generate(candidate, f"normal-{disabled}", disabled)
    compact = generate(candidate, "compact", "1")
    assert baseline.keys() == compact.keys()
    for name, before in baseline.items():
        after = compact[name]
        if name == "aig.json":
            assert before == after
            continue
        data = json.loads(before, object_pairs_hook=unique_pairs)
        # These fixtures contain only ASCII. Match token order and values too.
        expected = json.dumps(data, separators=(",", ":")).encode("ascii")
        assert expected == after.rstrip(b"\r\n"), name
        assert len(after) < len(before)
    modules = json.loads(compact["modules.json"])["modules"]
    assert modules["stage"]["memories"]["words"]["start_offset"] == 2
    assert modules["stage"]["ports"]["addr"]["upto"] == 1
    assert modules["stage"]["ports"]["addr"]["signed"] == 1
    assert modules["stage"]["parameter_default_values"]["LABEL"].endswith("   ")
    assert set(json.loads(compact["selected.json"])["modules"]) == {"stage"}
    print("JSON netlists matched with default, compact and AIG output")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        compare(args.original.resolve(), args.candidate.resolve(), Path(tmp))


if __name__ == "__main__":
    main()
