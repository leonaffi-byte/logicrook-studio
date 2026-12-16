#!/usr/bin/env python3
"""Export and test every library module with Icarus and generic Yosys synthesis."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def literal(value, width):
    return f"{abs(width)}'h{value & ((1 << abs(width))-1):x}"


def make_test(module, spec):
    ins, outs = spec["inputs"], spec["outputs"]
    clocked = "clk" in ins
    code = ["module tb;"]
    for kind, ports in [("reg", ins), ("wire", outs)]:
        for port, width in ports.items():
            code.append(f"{kind} [{abs(width)-1}:0] {port};")
    code.append(f"{module} dut(.*);")
    code.append("initial begin")
    if clocked:
        code.append("clk=0; rst=1; #5 clk=1; #5 clk=0; rst=0;")
    data = [(k, n) for k, n in ins.items() if k not in ("clk", "rst")]
    for i, case in enumerate(spec["cases"]):
        if len(case) != len(data)+len(outs):
            raise ValueError(f"Wrong vector length for {module}, row {i}")
        for (name, n), value in zip(data, case):
            code.append(f"{name}={literal(value,n)};")
        code.append("#5 clk=1; #5 clk=0;" if clocked else "#1;")
        for (name, n), expected in zip(outs.items(), case[len(data):]):
            code.append(f'if ({name} !== {literal(expected,n)}) '
                        f'$fatal(1,"{module} vector {i} {name} expected {expected}, got %h", {name});')
    code.extend(['$display("PASS"); $finish;', "end", "endmodule"])
    return "\n".join(code)


# Exercise the generated interfaces as well as the original 7-series templates.
# Short timing parameters keep the simulation small. Synthesis always uses defaults.
EXAMPLES = {
    "clock_enable": ("wire tick;", "#(.DIVIDE(3))", ".*",
                     "step; check(!tick); step; check(tick); step; check(!tick);"),
    "signed_product": ("reg signed [15:0] a=-3, b=7; wire signed [31:0] product;", "", ".*",
                       "step; step; check(product == -21);"),
    "sync_level": ("reg level_in=0; wire level_out;", "", ".*",
                   "level_in=1; step; check(!level_out); step; check(level_out);"),
    "dp_ram": ("reg we=1; reg [8:0] waddr=4, raddr=4; reg [7:0] wdata=91; wire [7:0] rdata;", "", ".*",
               "step; we=0; step; check(rdata==91);"),
    "sync_fifo": ("reg wr_en=0,rd_en=0; reg [7:0] wr_data=42; wire [7:0] rd_data; wire full,empty; wire [9:0] count;", "", ".*",
                  "check(empty); wr_en=1; step; check(count==1 && !empty); wr_en=0; rd_en=1; step; check(empty && rd_data==42);"),
    "debouncer": ("reg btn_in=0; wire btn_clean,btn_rise,btn_fall;", "#(.DEBOUNCE_TICKS(3))", ".*",
                  "btn_in=1; step; btn_in=0; repeat(5) step; check(!btn_clean); btn_in=1; repeat(6) step; check(btn_clean);"),
    "pwm": ("reg [7:0] duty=7; wire pwm; integer high_count=0;", "", ".*",
            "repeat(255) begin step; if(pwm) high_count=high_count+1; end check(high_count==7);"),
    "reset_sync": ("reg arst_in=1; wire srst_out;", "", ".*",
                   "check(srst_out); arst_in=0; step; check(srst_out); step; check(!srst_out);"),
    "spi_master": ("reg start=0; reg [7:0] tx_data=8'ha3; wire [7:0] rx_data; wire busy,done,sclk,cs_n,mosi;",
                   "#(.HALF_DIV(2))", ".miso(mosi),.*",
                   "start=1; step; start=0; repeat(60) begin if(!done) step; end check(done && rx_data==tx_data);"),
    "uart": ("reg tx_start=0; reg [7:0] tx_data=8'h96; wire tx_busy,tx,rx_valid,rx_error; wire [7:0] rx_data;",
             "#(.CLK_DIV(16))", ".rx(tx),.*",
             "tx_start=1; step; tx_start=0; repeat(220) begin if(!rx_valid) step; end check(rx_valid && !rx_error && rx_data==tx_data);"),
    "i2c_master": ("reg start=0,rw=0,sda_in=0; reg [6:0] addr=7'h31; reg [7:0] wdata=22; wire [7:0] rdata; wire busy,done,ack_err,scl_oe,sda_oe;",
                   "#(.QUARTER(2))", ".*",
                   "start=1; step; start=0; repeat(300) begin if(!done) step; end check(done && !ack_err); "
                   "sda_in=1; start=1; step; start=0; repeat(300) begin if(!done) step; end check(done && ack_err);"),
}


def example(name):
    decl, params, connections, body = EXAMPLES[name]
    return f"""module tb;
    reg clk=0, rst=1;
    {decl}
    {name} {params} dut({connections});
    task step; begin #5 clk=1; #5 clk=0; end endtask
    task check(input ok); if(ok !== 1'b1) $fatal(1,"{name} at %t",$time); endtask
    initial begin
        step; rst=0;
        {body}
        $display("PASS");
        $finish;
    end
endmodule
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    vectors = json.loads((HERE / "vectors.json").read_bytes())
    with tempfile.TemporaryDirectory(prefix="fpga-ip-") as folder:
        source = Path(folder) / "rtl"
        subprocess.run([args.cli, "ip", "--export-all", source], check=True, stdout=subprocess.DEVNULL)
        modules = sorted(p.stem for p in source.glob("*.v"))
        if set(modules) != set(EXAMPLES) | set(vectors) or len(modules) != 100:
            raise ValueError("Catalog and tests disagree")

        def check(name):
            def run(*command):
                result = subprocess.run(command, cwd=source, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        timeout=90, text=True, errors="replace")
                if result.returncode:
                    raise ValueError(f"{name} {command[0]}\n{result.stdout[-2000:]}")
                return result.stdout

            rtl = name + ".v"
            payload = (source / rtl).read_bytes()
            template = ROOT / "lib/ip" / rtl
            if template.exists() and payload != template.read_bytes():
                raise ValueError(f"Rebuild the CLI after editing {rtl}")
            bench = name + ".sv"
            code = example(name) if name in EXAMPLES else make_test(name, vectors[name])
            (source / bench).write_text(code, encoding="utf-8")
            run(args.iverilog, "-g2012", "-s", "tb", "-o", name + ".vvp", rtl, bench)
            if "PASS" not in run(args.vvp, name + ".vvp"):
                raise ValueError(f"{name} produced no verdict")
            run(args.yosys, "-q", "-p", f"read_verilog {rtl}; synth -noabc -top {name}; check -assert; write_json {name}.json")
            module = json.loads((source / (name + ".json")).read_bytes())["modules"][name]
            return f"{name},pass,pass,{len(module['cells'])},{hashlib.sha256(payload).hexdigest()}"

        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            records = list(pool.map(check, modules))
    if args.report:
        args.report.write_bytes(("module,simulation,generic_synthesis,generic_cells,sha256\n" + "\n".join(records) + "\n").encode())
    print(len(records), "IP modules passed simulation and generic synthesis")


if __name__ == "__main__":
    main()
