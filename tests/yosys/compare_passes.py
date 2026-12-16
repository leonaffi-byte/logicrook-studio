"""Compare matching Yosys 0.70 builds before and after patches 0007 through 0011."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


HDL = r"""
module leaf(input z, input a, input [2:0] s, inout [1:0] io, output [2:0] out);
    reg stored;
    always @(posedge a) stored <= z;
    assign io[0] = z ^ a;
    assign out = {io[1] & stored, z | s[2], z ^ s[1]} ^ {2'b0x, s[0]};
endmodule
module top(input z, input a, input [2:0] sel, input en,
           inout [1:0] pad, output [2:0] q, output [2:0] r);
    wire [2:0] w;
    wire [1:0] local_io;
    assign local_io[1] = a;
    (* src = "first.v:2|second.v:4" *)
    leaf first(z, a, sel, pad, w);
    leaf second(.a(1'b1), .z(w[1]), .io(local_io), .s({sel[0], 2'b11}), .out(r));
    assign q = en ? (w ^ r) : {w[0], r[2], local_io[0]};
endmodule
"""

LOOP = r"""
module feedback(input a, input b, output x, output y);
    assign x = a ^ y;
    assign y = b & x;
endmodule
"""


CLEAN_HDL = r"""
module aliases(input clk, a, b, input [3:0] din, output x, y, output [3:0] out);
    wire port_alias = a;
    wire conflict = a & b;
    wire other = conflict;
    assign other = 1'b1;
    wire keep_conflict = a ^ b;
    (* keep *) wire keep_output = keep_conflict;
    assign keep_output = 1'b0;
    wire unused_conflict = a | b;
    assign unused_conflict = 1'b0;
    (* keep *) wire kept = din[3] ^ b;
    wire alias_of_keep = kept;
    wire unused;
    wire [3:0] folded = {1'b0, port_alias, din[2:1]};
    reg [3:0] q = 4'b01x1;
    always @(posedge clk) q <= folded;
    assign out = q ^ {2'b00, port_alias, b};
    assign x = other;
    assign y = kept & q[0];
endmodule
"""


def run(exe, work, script, *, stdin=None, failure=False):
    env = os.environ.copy()
    env.pop("FPGAFLOW_COMPACT_JSON", None)
    command = [str(exe), "-Q", "-q", "--perffile", "stats.json"]
    if stdin is not None:
        command += ["-f", "json", "-"]
    command += ["-p", script]
    for name in ("stats.json", "netlist.il", "netlist.json"):
        (work / name).unlink(missing_ok=True)
    result = subprocess.run(command, input=stdin, env=env, cwd=work, capture_output=True, timeout=60)
    if failure:
        assert result.returncode != 0 and b"ERROR:" in result.stderr, result
        return result.stderr
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace"))
    return result.stderr, (work / "netlist.il").read_bytes(), (work / "netlist.json").read_bytes()


def compare(original, candidate, work):
    (work / "top.v").write_text(HDL, encoding="ascii")
    (work / "loop.v").write_text(LOOP, encoding="ascii")
    export = "; write_rtlil netlist.il; write_json netlist.json"

    def match(script, **options):
        baseline = run(original, work, script, **options)
        updated = run(candidate, work, script, **options)
        assert baseline == updated, f"Output or diagnostic changed for {script}"
        return updated

    load = "read_verilog top.v; hierarchy -top top; proc"
    _, _, source = match(load + export)
    # Leave processes intact in one run, including the positional connections.
    match("read_verilog top.v; hierarchy -top top; flatten; proc; opt_expr" + export)
    for flags in ("", " -noscopeinfo", " -scopename", " -separator /", " -barriers"):
        match(load + f"; flatten{flags}; opt_expr -full -keepdc; check -assert" + export)
    match("read_verilog loop.v; proc; opt_expr" + export)
    match("read_verilog loop.v; proc; opt_expr; check -assert", failure=True)

    # Output and kept aliases need warnings. The unused conflict stays silent.
    # Check both the public aliases and the private, purged comparator model.
    (work / "aliases.v").write_text(CLEAN_HDL, encoding="ascii")
    for flags in ("", " -purge"):
        warnings, _, result = match("read_verilog aliases.v; proc -noopt; opt_clean" + flags + export)
        assert warnings.count(b"Driver-driver conflict") == 2
        assert b"$and$" in warnings and b"$xor$" in warnings and b"$or$" not in warnings
        names = json.loads(result)["modules"]["aliases"]["netnames"]
        assert {"out", "q", "keep_output", "kept"} <= names.keys()
        assert ("port_alias" in names) == (not flags)

    # Retain source order, including nonalphabetical port numbers. Exercise
    # long and escaped strings, real numbers and signed values at buffer edges.
    design = json.loads(source)
    # Importing an unnamed connection exercises the automatic wire IDs.
    del design["modules"]["top"]["netnames"]["w"]
    attrs = design["modules"]["top"]["attributes"]
    attrs.update(label='a "quote" \\ a path\n\t' + "b" * 33000, signed_value=-13, decimal=1.25)
    encoded = json.dumps(design, separators=(",", ":")).replace('"label":', r'"lab\u0065l":')
    data = b" " * 8191 + encoded.encode("ascii") + b"\r\n"
    (work / "input.json").write_bytes(data)
    _, _, out = match("read_json input.json" + export)
    ports = json.loads(out)["modules"]["top"]["ports"]
    assert list(ports) == ["z", "a", "sel", "en", "pad", "q", "r"]
    _, _, streamed = match("hierarchy -top top" + export, stdin=data)
    assert set(json.loads(streamed)["modules"]) == {"leaf", "top"}
    match("read_json input.json; flatten -noscopeinfo; opt_expr; check -assert" + export)
    stats = json.loads((work / "stats.json").read_bytes())
    passes = stats["passes"]
    assert stats["total_ns"] == sum(v["runtime_ns"] for v in passes.values())
    for name in ("read_json", "flatten", "opt_expr"):
        assert passes[name]["num_calls"] > 0
        if os.name == "nt":
            assert passes[name]["runtime_ns"] > 1, (name, passes[name])

    for bad in (b"", b'{"a": [', b'{"a": -12', b'{"a": 1.5', b'{"a":"\\', b'{"a":"\\u00GG"}',
                b'{"modules": 1}', b'{"a": [1, @]}', b'{"modules": {"top": {"ports": []}}}'):
        (work / "bad.json").write_bytes(bad)
        match("read_json bad.json", failure=True)
    print("Matched JSON input, port order, hierarchy, bidirectional connections, cleanup, conflicts, logic and errors")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        compare(args.original.resolve(strict=True), args.candidate.resolve(strict=True), Path(tmp))
