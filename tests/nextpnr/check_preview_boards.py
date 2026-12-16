"""Build and audit the three-seed GateMate and Cyclone V preview projects."""
import argparse
import csv
import hashlib
import json
import re
import shutil
from pathlib import Path
import subprocess
import tempfile


def compare_pwm(project, result, board, args):
    # Default duty does not change in the first 2,000 clocks. Check four
    # changes at the actual divider and require visible on/off transitions.
    out = project / "out"
    netlist = out / "post_pnr.v"
    if not args.audit:
        src = Path(result["bitstream"]).parent
        assert (src / "post_pnr.json").read_bytes() == (out / "post_pnr.json").read_bytes()
        shutil.copyfile(src / netlist.name, netlist)
    rtl = (project / "demo.v").read_text()
    step = int(re.search(r"STEP_BITS\s*=\s*(\d+)", rtl)[1])
    n = int(re.search(r"LEDS\s*=\s*(\d+)", rtl)[1])
    assert (step, n) == ((14, 8) if board == "gatemate-evb" else (16, 10))
    assert rtl.count("module demo ") == 1
    clocks = 4 * (1 << step) + 512
    bench = f"""
module compare;
    reg clk = 0;
    wire [{n-1}:0] expected, observed;
    demo routed(.clk(clk), .led(observed));
    original rtl(.clk(clk), .led(expected));
    integer i, changes = 0;
    reg prior;
    initial begin
        for (i = 0; i < {clocks}; i = i+1) begin
            #5 clk = 1; #4;
            if ((^observed === 1'bx) || (observed !== expected))
                $fatal(1, "mismatch at clock %d", i);
            if (i > 0 && prior != observed[0]) changes = changes + 1;
            prior = observed[0];
            #1 clk = 0;
        end
        if (changes < 8) $fatal(1, "no PWM transitions");
        $display("changes=%0d", changes);
        $finish;
    end
endmodule
"""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "reference.v").write_text(rtl.replace("module demo ", "module original ") + bench)
        subprocess.run([args.iverilog, "-g2012", "-s", "compare", "-o", "compare.vvp",
                        netlist, "reference.v"], check=True, cwd=tmp, timeout=30)
        test = subprocess.run([args.vvp, "compare.vvp"], cwd=tmp, text=True, check=True,
                              stdout=subprocess.PIPE, timeout=180)
        changes = int(re.search(r"changes=(\d+)", test.stdout)[1])
    info = dict(board=board, clocks=clocks, observed_transitions=changes,
                comparison="pass", image_sha256=result["sha256"],
                model_sha256=hashlib.sha256(netlist.read_bytes()).hexdigest())
    path = project.parent / "pwm.json"
    if args.audit:
        assert json.loads(path.read_bytes()) == info
    else:
        with path.open("x", encoding="utf-8", newline="") as f:
            f.write(json.dumps(info, indent=2) + "\n")
    print(f"{board} routed PWM checked for {clocks} cycles and {changes} transitions")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", required=True, choices=("gatemate", "cyclonev"))
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--audit", action="store_true")
    args = parser.parse_args()
    work = args.work.resolve()
    cli = args.cli.resolve()
    rows = []
    if not args.audit:
        work.mkdir(parents=True)
    gm = args.family == "gatemate"
    boards = {"gatemate-evb": ("CCGM1A1", "FBGA324")} if gm else {
        "de10nano": ("5CSEBA6U23I7", "U23"), "de1soc": ("5CSEMA5F31C6", "F31"), "de0cv": ("5CEBA4F23C7", "F23"),
        "de0nanosoc": ("5CSEMA4U23C6", "U23"), "de10standard": ("5CSXFC6D6F31C6", "F31")}
    clock = 10 if gm else 50
    for board, template in ((board, name) for board in boards for name in ("blinky", "counter", "pwm")):
        part, package = boards[board]
        case = template if gm else f"{board}-{template}"
        project = work / case
        out = project / "out"
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src" if args.audit else project
            subprocess.run([cli, "boards", "--create", board, src, template], check=True)
            for p in src.iterdir():
                assert p.read_bytes() == (project / p.name).read_bytes()
            sim = Path(tmp) / "test.vvp"
            subprocess.run([args.iverilog, "-g2012", "-s", "tb_demo", "-o", sim, src / "demo.v",
                            src / "tb_demo.v"], check=True, timeout=30)
            rtl = subprocess.run([args.vvp, sim], stdout=subprocess.PIPE, check=True, timeout=30)
            assert b"PASS" in rtl.stdout
        if not args.audit:
            with (work / f"{case}.log").open("xb") as log:
                impl = subprocess.run([cli, "build", project, "--rebuild", "--seeds", "3", "-o", out],
                                      stdout=log, stderr=subprocess.STDOUT, timeout=240)
                assert impl.returncode == 0, work / f"{case}.log"
        result = json.loads((out / "flow.json").read_bytes())
        assert result["verdict"] == "Verified"
        assert result["check"]["state"] == result["formal"]["state"] == "pass"
        assert "2000 cycles, 0 mismatches" in result["check"]["line"]
        assert "unknown=0 mismatches=0" in (out / "check.log").read_text()
        assert (out / "formal.log").is_file()
        assert not result["reused"] and not result["implementation_reused"]
        assert result["device"] == result["part"] == part and result["package"] == package
        assert result["timing"]["state"] == "met" and result["timing"]["targets"]["clock"] == clock
        seeds = sorted(result["seeds"], key=lambda item: item["seed"])
        assert [s["seed"] for s in seeds] == [1, 2, 3]
        assert all(s["rc"] == "0" and s["mhz"] >= clock for s in seeds)
        assert result["timing"]["fmax"] == max(s["mhz"] for s in seeds)
        raw = json.loads((out / "route.report.json").read_bytes())
        [domain] = raw["fmax"].values()
        assert domain["constraint"] == clock and abs(domain["achieved"] - result["timing"]["fmax"]) < 0.011
        for row in result["utilization"]:
            assert 0 < row["used"] <= row["total"]
            assert row["used"] == raw["utilization"][row["name"]]["used"]
        if gm:
            model = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]
            locations = {cell["connections"]["O"][0]: cell["attributes"]["NEXTPNR_BEL"]
                         for cell in model["cells"].values() if cell["type"] == "CPE_OBUF"}
            assert [locations[b] for b in model["ports"]["led"]["bits"]] == [
                f"X{109+4*i}Y133/GPIO" for i in range(8)]
            [clock_buffer] = [cell for cell in model["cells"].values() if cell["type"] == "CPE_IBUF"]
            assert clock_buffer["connections"]["I"] == model["ports"]["clk"]["bits"]
            assert clock_buffer["attributes"]["NEXTPNR_BEL"] == "X0Y103/GPIO"
        else:
            assert any("pad assignments match" in note for note in result["notes"])
            qsf = (project / "demo.qsf").read_bytes()
            assert qsf.strip() == (out / "pins.qsf").read_bytes().strip()
            model = next(iter(json.loads((out / "post_pnr.json").read_bytes())["modules"].values()))
            for cell in model["cells"].values():
                for pin, direction in cell["port_directions"].items():
                    if direction != "input":
                        continue
                    state = cell["attributes"][f"FPGAFLOW_PIN_{pin}"]
                    connected = bool(cell["connections"][pin])
                    if pin == "SDATA" and not connected and state == "signal":
                        assert cell["type"] == "MISTRAL_FF"
                        assert cell["attributes"]["FPGAFLOW_PIN_SLOAD"] == "zero"
                    else:
                        assert state in (("signal", "inverted") if connected else ("zero", "one"))
            locations = {cell["connections"]["PAD"][0]: cell["attributes"]["LOC"]
                         for cell in model["cells"].values() if cell["type"] in ("MISTRAL_IB", "MISTRAL_OB")}
            for assignment in qsf.decode().splitlines():
                _, pin, _, wire = assignment.split()
                name, _, bit = wire.partition("[")
                index = int(bit[:-1]) if bit else 0
                assert locations[model["ports"][name]["bits"][index]] == pin
        bit = (out / ("design.bit" if gm else "design.rbf")).read_bytes()
        assert bit and hashlib.sha256(bit).hexdigest() == result["sha256"]
        if template == "pwm" and board in ("gatemate-evb", "de10standard"):
            compare_pwm(project, result, board, args)
        rows.append(dict(template=template, part=result["part"], package=result["package"],
                         rtl="pass", post_route=result["check"]["state"],
                         formal=result["formal"]["state"], target_mhz=clock,
                         **{f"seed{s['seed']}_mhz": s["mhz"] for s in seeds},
                         ff=raw["utilization"]["CPE_FF" if gm else "MISTRAL_FF"]["used"], bytes=len(bit),
                         sha256=result["sha256"]))
    table = work / "builds.csv"
    if args.audit:
        assert list(csv.DictReader(table.read_text().splitlines())) == [
            {k: str(v) for k, v in row.items()} for row in rows]
    else:
        with table.open("x", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(f"{len(rows)} RTL simulations, {len(rows)} routed comparisons and formal proofs, {len(rows)*3} routes, {len(rows)} bitstreams")


if __name__ == "__main__":
    main()
