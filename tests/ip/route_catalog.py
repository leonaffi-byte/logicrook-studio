#!/usr/bin/env python3
"""Compare two implementations under identical board constraints, stimulus and seeds."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
IP = ROOT / "lib/ip"
CORES = {"population_count": (5, 0), "fir_smoother": (16, 1), "signed_product": (32, 2)}
BOARDS = {"ice40hx8k": "ICESTORM_LC", "ulx3s": "TRELLIS_COMB", "tang9": "LUT4", "basys3": "LUT_SITES"}
SEEDS = 3
SHAPES = ("default", "pipelined")


def source(core, shape):
    return IP / (shape if shape == "pipelined" else "") / (core + ".v")


def generate(board, core, shape):
    width, stages = CORES[core]
    stages += int(shape == "pipelined")
    n = len(board["leds"].split(","))
    # Observe every result bit. Leave the LED width unchanged across both builds.
    fold = ", ".join("^{" + ",".join(f"result[{bit}]" for bit in range(i, width, n)) + "}"
                     if i < width else "1'b0" for i in reversed(range(n)))
    connections = {
        "population_count": (".clk(clk), " if stages else "") + ".data_in(a), .ones(result)",
        "fir_smoother": ".clk(clk), .rst(rst), .sample(a), .filtered(result)",
        "signed_product": ".clk(clk), .a(a), .b(b), .product(result)",
    }
    top = f"""module demo(input wire clk, output reg [{n-1}:0] led);
    reg [31:0] state = 32'h80007fff;
    reg rst = 1;
    wire signed [15:0] a = state[31:16], b = state[15:0];
    wire [{width-1}:0] result;
    always @(posedge clk) begin
        rst <= 0;
        state <= {{state[30:0],state[31]^state[21]^state[1]^state[0]}};
        led <= {{{fold}}};
    end
    {core} dut({connections[core]});
endmodule
"""
    # The scoreboard deliberately does not use either implementation.
    expression = {
        "population_count": "expected = 0; for (j=0; j<16; j=j+1) expected = expected + a[j];",
        "fir_smoother": "expected = rst ? 0 : (a + 2*previous + older) >>> 2;",
        "signed_product": "expected = a * b;",
    }[core]
    tap = f"delay[{stages-1}]" if stages else "expected"
    sample = "#4 clk=1; #1;" if stages else "#1;"
    finish = "#5 clk=0;" if stages else "#3 clk=1; #5 clk=0;"
    tb = f"""`timescale 1ns/1ps
module tb_demo;
    reg clk = 0, rst = 1;
    wire [{n-1}:0] led;
    demo wrapped(.clk(clk), .led(led));
    reg signed [15:0] a,b;
    wire [{width-1}:0] result;
    {core} reference_inputs({connections[core]});
    integer previous=0, older=0, expected, i, j;
    reg [{width-1}:0] delay [0:2];
    reg [31:0] stimulus = 32'h80007fff;
    initial begin
        for (i=0; i<2048; i=i+1) begin
            case (i)
                0: stimulus = 32'h80007fff;
                1: stimulus = 32'h80008000;
                2: stimulus = 32'h7fffffff;
                3: stimulus = 32'hffff8000;
                default: stimulus = {{stimulus[30:0],stimulus[31]^stimulus[21]^stimulus[1]^stimulus[0]}};
            endcase
            rst = i==0 || i==1024;
            a = stimulus[31:16]; b = stimulus[15:0];
            {expression}
            older = rst ? 0 : previous;
            previous = rst ? 0 : a;
            if (rst && {int(core=='fir_smoother')}) begin
                delay[1]=0; delay[2]=0;
            end else begin
                delay[2]=delay[1]; delay[1]=delay[0];
            end
            delay[0]=expected;
            {sample}
            if (i >= {max(stages-1,0)} && result !== {tap}[{width-1}:0])
                $fatal(1,"Mismatch at sample %d",i);
            {finish}
        end
        $display("PASS 2048 samples");
        $finish;
    end
endmodule
"""
    return top + "\n" + source(core, shape).read_text(encoding="utf-8"), tb


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def score(folder, iverilog, vvp):
    with tempfile.TemporaryDirectory(prefix="ip-score-") as tmp:
        program = Path(tmp) / "bench.vvp"
        subprocess.run([iverilog, "-g2012", "-s", "tb_demo", "-o", program,
                        folder / "demo.v", folder / "tb_demo.v"], check=True, timeout=25)
        result = subprocess.run([vvp, "-n", program], cwd=tmp, check=True, timeout=25,
                                stdout=subprocess.PIPE, text=True)
        if "PASS 2048 samples" not in result.stdout:
            raise ValueError(f"Missing directed test verdict for {folder}")


def verify(folder, board, core, shape):
    top, bench = generate(board, core, shape)
    assert (folder / "demo.v").read_text(encoding="utf-8") == top
    assert (folder / "tb_demo.v").read_text(encoding="utf-8") == bench
    out = folder / "out"
    data = json.loads((out / "flow.json").read_bytes())
    seeds = {r["seed"]: r for r in data["seeds"]}
    if set(seeds) != set(range(1, SEEDS+1)) or any(
            int(s["rc"]) or not 0 < s["mhz"] < 1e5 for s in seeds.values()):
        raise ValueError(f"Missing routed seed in {folder}")
    if data["check"]["state"] != "pass" or data["formal"]["state"] != "pass":
        raise ValueError(f"Failed checks in {folder}")
    if data["reused"] or data["implementation_reused"] or data["verification_reused"]:
        raise ValueError(f"Reused build in {folder}")
    assert board["device"].lower().startswith(data["device"].lower())
    assert board["package"].lower() == data["package"].lower()
    assert float(data["timing"]["targets"]["clock"]) == float(board["mhz"])
    [image] = [p for p in out.glob("design.*") if p.suffix in (".bit", ".bin", ".fs")]
    assert sha(image) == data["sha256"]
    [pins] = [p for p in folder.glob("demo.*") if p.suffix in (".lpf",".pcf",".xdc",".cst")]
    counts = {u["name"]:u["used"] for u in data["utilization"]}
    kind = BOARDS[board["id"]]
    return dict(board=board["id"], module=core, variant=shape,
                stages=CORES[core][1]+int(shape=="pipelined"),
                **{f"seed_{i}_mhz":seeds[i]["mhz"] for i in sorted(seeds)},
                median_mhz=median(s["mhz"] for s in seeds.values()),
                selected=data["selected_seed"], timing=data["timing"]["state"],
                vectors=2048, simulation=data["check"]["state"], formal=data["formal"]["state"],
                area_unit=kind, area=counts[kind],
                utilization=" ".join(f"{k}={counts[k]}" for k in sorted(counts)),
                rtl_sha256=sha(source(core, shape)), harness_sha256=sha(folder/"demo.v"),
                pins_sha256=sha(pins), bitstream_sha256=sha(image))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    cli, work = args.cli.resolve(), args.work.resolve()
    table = (ROOT / "lib/boards.tsv").read_text(encoding="utf-8")
    boards = {row["id"]:row for row in csv.DictReader(table.splitlines(), delimiter="\t")}

    def exercise(case):
        bid, core, shape = case
        board = boards[bid]
        folder = work / bid / core / shape
        if not args.audit:
            folder.parent.mkdir(parents=True, exist_ok=True)
            with folder.with_suffix(".log").open("xb") as log:
                subprocess.run([cli,"boards","--create",bid,folder], check=True, stdout=log)
                top, bench = generate(board,core,shape)
                (folder/"demo.v").write_bytes(top.encode())
                (folder/"tb_demo.v").write_bytes(bench.encode())
                subprocess.run([cli,"build",folder,"--seeds",str(SEEDS),"--rebuild","-o",folder/"out"],
                               stdout=log, stderr=subprocess.STDOUT, timeout=360)
        score(folder, args.iverilog, args.vvp)
        record = verify(folder,board,core,shape)
        print(bid, core, shape, record["median_mhz"], flush=True)
        return record

    cases = [(b,c,v) for b in BOARDS for c in CORES for v in SHAPES]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(exercise,cases))
    for before, after in zip(rows[::2],rows[1::2]):
        assert before["pins_sha256"] == after["pins_sha256"]
    output = work / "routed.csv"
    if args.audit:
        assert list(csv.DictReader(output.read_text().splitlines())) == [
            {k:str(v) for k,v in row.items()} for row in rows]
    else:
        with output.open("x",newline="",encoding="utf-8") as f:
            writer=csv.DictWriter(f,fieldnames=rows[0],lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
