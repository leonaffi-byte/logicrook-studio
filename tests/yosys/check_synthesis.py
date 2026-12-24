"""Exercise every extra technology mapper through the native CLI, without a router."""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
COUNTER = """module counter(input clk, input enable, output reg [7:0] q);
    always @(posedge clk) if (enable) q <= q + 1;
endmodule
"""
REGISTERS = {
    "max10": "dffeas", "cycloneiv": "dffeas", "cycloneive": "dffeas", "cyclone10lp": "dffeas",
    "achronix": "DFF", "anlogic": "AL_MAP_SEQ", "t40lp": "FFRE", "t16ffc": "FFRE",
    "efinix": "EFX_FF", "efinix_logic": "EFX_FF", "sf2": "SLE", "polarfire": "SLE",
    "lfd2nx": "FD1P3IX", "lifcl": "FD1P3IX",
    "medium": "NX_DFF", "large": "NX_DFF", "ultra": "NX_DFF", "pp3": "dffepc", "qlf_k6n10f": "sdffsre",
}


def samples():
    targets = {}
    for vendor in ("intel", "xilinx", "other"):
        with (ROOT / "lib" / f"synth_{vendor}.tsv").open(encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                targets.setdefault(row["yfam"], row["device"])
    return targets


def check(cli, work, vhdl=False):
    def run(*args, expected=0):
        proc = subprocess.run([cli, *args], cwd=ROOT, capture_output=True, text=True, timeout=150)
        assert proc.returncode == expected, (args, proc.returncode, proc.stdout, proc.stderr)
        return proc.stdout + proc.stderr

    src = work / "counter.v"
    src.write_text(COUNTER, encoding="ascii")
    records = []
    for key, device in samples().items():
        dest = work / key
        run("synth", src, "--device", device, "--top", "counter", "-o", dest)
        assert {p.name for p in dest.iterdir()} == {"synth.log", "synth.json", "synthesis.json"}
        report = json.loads((dest / "synthesis.json").read_bytes())
        netlist = json.loads((dest / "synth.json").read_bytes())
        assert report["top"] == "counter" and report["device"] == device
        counts = Counter(c["type"] for c in netlist["modules"]["counter"]["cells"].values())
        assert report["top_cells"] == counts
        kind = "FDRE" if key.startswith("xc") else REGISTERS[key]
        assert counts[kind] == 8, (device, counts)
        records.append(dict(device=device, yfam=key, mapper=report["mapper"], register=kind,
                            registers=counts[kind], cells=sum(counts.values())))
        print(device, report["mapper"], kind, flush=True)

    header = work / "width.svh"
    header.write_text("`define WIDTH 8\n", encoding="ascii")
    sv = work / "shift.sv"
    sv.write_text('`include "width.svh"\nmodule shift(input logic clk, d, output logic [`WIDTH-1:0] q);\n'
                  'always_ff @(posedge clk) q <= {q[6:0], d}; endmodule\n', encoding="ascii")
    run("synth", sv, header, "--device", "XCSU45P", "--out", work / "sv")
    assert json.loads((work / "sv/synthesis.json").read_bytes())["top"] == "shift"

    if vhdl:
        entity = work / "tiny.vhd"
        entity.write_text("library ieee; use ieee.std_logic_1164.all;\n"
                          "entity Tiny is port(clk, d: in std_logic; q: out std_logic); end entity;\n"
                          "architecture rtl of Tiny is begin process(clk) begin if rising_edge(clk) then "
                          "q <= d; end if; end process; end architecture;\n", encoding="ascii")
        for target, args in [("XCK24", ["--top", "tiny"]), ("XCK26", [])]:
            run("synth", entity, "--device", target, "--out", work / target, *args)
            report = json.loads((work / target / "synthesis.json").read_bytes())
            assert report["top"] == "Tiny" and report["top_cells"]["FDRE"] == 1

    cfg = work / "design.cfg"
    cfg.write_text("TOP=counter\nDEVICE=10M50DAF484C7G\nSRCS=counter.v\n", encoding="ascii")
    run("synth", work, "--out", work / "project")
    result = json.loads((work / "project" / "synthesis.json").read_bytes())
    assert result["device"] == "10M50DA" and result["target"] == "10M50DAF484C7G"
    assert "empty output directory" in run("synth", work, "--out", work / "project", expected=4)
    assert "bitstream" in run("build", work, expected=2)
    assert "synthesis only" in run("build", work, "--device", "T40LP", expected=2)
    assert "bitstream" in run("build", work, "--device", "LFD2NX-17", expected=2)
    run("synth", src, "--device", "10M50DAF484C7G-bad", expected=2)
    run("synth", src, "--device", "LCMXO256", expected=2)
    run("synth", src, "--device", "XC6SLX9", "--top", "t;bad", expected=2)
    run("synth", src, "--device", "XC6SLX9", "--top", "bogus", expected=4)
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--vhdl", action="store_true", help="also check GHDL case handling and top detection")
    parser.add_argument("--record", type=Path, help="create a CSV with the measured primitive counts")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="synthesis test ") as work:
        records = check(args.cli.resolve(), Path(work), args.vhdl)
    if args.record:
        with args.record.open("x", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(records[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(f"{len(records)} mapper configurations passed")
