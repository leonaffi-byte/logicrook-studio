"""Compare exported HDL to a counter model and build a complete Basys 3 example."""
import argparse
import json
from pathlib import Path
import subprocess

PORTS = Path(__file__).resolve().parents[2] / "lib/ip/ports.json"

BENCH = """module tb;
    reg clk=0, rst=1;
    wire tick;
    wire [7:0] gray;
    wire [6:0] segments;
    graph_top dut(.clk(clk),.rst(rst),.b1_tick(tick),.b2_gray(gray),.b3_segments(segments));
    // Independent lookup indexed from the least significant character.
    localparam [111:0] FONT = {7'h0e,7'h06,7'h21,7'h46,7'h03,7'h08,7'h10,7'h00,
                              7'h78,7'h02,7'h12,7'h19,7'h30,7'h24,7'h79,7'h40};
    integer i, elapsed;
    reg [7:0] count,code;
    initial begin
        elapsed=0;
        for (i=0; i<4096; i=i+1) begin
            rst=(i<3 || i==2005);
            #5 clk=1;
            #5 clk=0;
            if(rst) elapsed=0;
            else elapsed=elapsed+1;
            count=elapsed/4;
            code=count^(count>>1);
            if(gray !== code || segments !== FONT[code[3:0]*7 +: 7] ||
               tick !== (!rst && elapsed%4==3)) $fatal(1,"Mismatch at %d",i);
        end
        $display("PASS");
        $finish;
    end
endmodule
"""

TOP = """module demo(input wire clk,output wire [15:0] led);
    reg [3:0] por=0;
    wire rst=~&por;
    always @(posedge clk) if (rst) por<=por+1'b1;
    graph_top blocks(.clk(clk),.rst(rst),.b1_tick(led[15]),.b2_gray(led[14:7]),.b3_segments(led[6:0]));
endmodule
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True)

    def run(*cmd, timeout=45):
        return subprocess.run(cmd, cwd=work, check=True, timeout=timeout)

    cli = args.cli.resolve()
    run(cli, "graph", "--example", "example.json")
    run(cli, "graph", "--check", "example.json")
    run(cli, "graph", "--export", "example.json", "graph_top.v")
    run(cli, "graph", "--export", "example.json", "repeat.v")
    assert (work / "graph_top.v").read_bytes() == (work / "repeat.v").read_bytes()
    example = json.loads((work / "example.json").read_text())
    example["blocks"][0]["divide"] = 4
    (work / "fast.json").write_text(json.dumps(example))
    run(cli, "graph", "--export", "fast.json", "fast.v")
    (work / "tb.v").write_text(BENCH)
    run(args.iverilog, "-g2012", "-s", "tb", "-o", "test.vvp", "fast.v", "tb.v")
    run(args.vvp, "test.vvp")

    # One instance of every default IP checks port names, widths and signedness.
    cores = json.loads(PORTS.read_text())
    blocks = [dict(id=i, core=name, domain="clk", divide=4 if name == "clock_enable" else None)
              for i, name in enumerate(cores, 1)]
    (work / "catalog.json").write_text(json.dumps(dict(version=1, blocks=blocks, links=[])))
    run(cli, "graph", "--export", "catalog.json", "all.v")
    compile_all = subprocess.run([args.iverilog, "-g2012", "-s", "graph_top", "-tnull", "all.v"],
                                 cwd=work, check=True, capture_output=True, text=True, timeout=45)
    if "expects" in compile_all.stderr:
        raise ValueError(compile_all.stderr)

    run(cli, "boards", "--create", "basys3", "board")
    proj = work / "board"
    (proj / "demo.v").write_text(TOP)
    (proj / "tb_demo.v").unlink()
    (proj / "graph_top.v").write_bytes((work / "graph_top.v").read_bytes())
    run(cli, "build", proj, "--rebuild", "--seeds", "1", "-o", proj / "out", timeout=240)
    result = json.loads((proj / "out/flow.json").read_bytes())
    assert result["verdict"] == "Verified" and result["timing"]["state"] == "met"
    print(f"Checked {len(cores)} blocks, 4096 cycles, stable export and Basys 3 route")


if __name__ == "__main__":
    main()
