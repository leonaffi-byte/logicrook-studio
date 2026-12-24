"""Build, decode and simulate EOS S3 images, and check that bad input is refused.

Needs x86-64 Linux or WSL, Icarus Verilog and a scripts/setup_quicklogic.py
install:  python3 tests/nextpnr/test_quicklogic.py --toolchain DIR --work NEWDIR
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import quicklogic_build as ql  # noqa: E402

EXAMPLES = ROOT / "results/quicklogic/examples"
# name: part, clock (None for --no-clock), inputs driven at random, outputs, cycles, extra
DESIGNS = {
    "counter": ("EOS3FF512-PDN64", "clk=20", "en", "[3:0] q", 2000, ()),
    "crc": ("EOS3FF512-WRN42", "clk=20", "d", "[7:0] c; wire odd", 2000, ()),
    # A partly used input vector and a constant output.
    "partial": ("EOS-S3-PD64", "clk=20", "a", "[1:0] y; wire one", 2000, ()),
    "quickfeather": ("EOS-S3-PU64", "clk=12", "", "red, green, blue", 70000, ()),
    # Hard block RAM (PB-RAM) on WR42 with a different orderable part spelling.
    "bram": ("EOS3CLF512-WRN42", "clk=20", "en", "[3:0] q", 2000, ()),
    # Hard 16x16 multiplier (PB-MULT) on PU64 with external clock and IO_n aliases.
    "mult": ("EOS-S3-PU64", "clk=20", "en", "[3:0] q", 2000, ()),
    # Combinational (--no-clock) 16x4 LUT ROM loaded via --extra $readmemh on PD64.
    "lutrom": ("EOS3CF512-PDN64", None, "addr", "[3:0] data", 64, ("lutrom.hex",)),
    # Register initial values (both 0 and 1 via NOT-gate push-back) + sync reset.
    "reginit": ("EOS3FF512-PDN64", "clk=20", "en", "[3:0] q", 2000, ()),
    # Bidirectional inout on BIDIR and SDIOMUX plus SDIOMUX input and output.
    "sdiobidir": ("EOS3FF512-PDN64", "clk=20", "oe", "s_out, b_io, s_io; wire [1:0] q", 2000, ()),
    # Negative-edge clocked block RAM inverted in fabric before ram_map.v.
    "negbram": ("EOS3CLF512-WRN42", "clk=20", "en", "[3:0] q", 2000, ()),
    # Initialized block RAM exporting initbram_ram.mem for M4 loading + decoded sim.
    "initbram": ("EOS3CLF512-WRN42", "clk=20", "en", "[3:0] q", 2000, ()),
}
# Stands in for the Cortex-M4 side of the chip. The source and the decoder use
# different names for the same clock and reset.
SOC = """
module qlal4s3b_cell_macro(output Sys_Clk0, Sys_Clk0_Rst, Clk_C16, Clk_C16_Rst, input [15:0] Device_ID,
  input [3:0] SDMA_Req, SDMA_Sreq, input SPIm_PEnable, input [31:0] SPIm_PWdata,
  input SPIm_PWrite, input [15:0] SPIm_Paddr, input Sys_PKfb_Clk, Sys_PSel, WB_CLK, WBs_ACK,
  input [31:0] WBs_RD_DAT, input [13:0] FBIO_In_En, FBIO_Out, FBIO_Out_En, input FB_Busy,
  input [7:0] FB_Int_Clr, input [31:0] FB_PKfbData, input FB_PKfbEOF, FB_PKfbSOF,
  input [3:0] FB_PKfbPush, FB_msg_out);
  assign Sys_Clk0 = tb.clk; assign Sys_Clk0_Rst = tb.rst;
  assign Clk_C16 = tb.clk; assign Clk_C16_Rst = tb.rst;
endmodule
"""
# Behavioral wrapper for qlal4s3_mult_16x16_cell matching cells_map.v (upstream
# mult_sim.v declares qlal4s3_mult_16x16_cell as an empty blackbox).
MULT_RTL_WRAP = """
module qlal4s3_mult_16x16_cell(input [15:0] Amult, input [15:0] Bmult,
  input Valid_mult, output [31:0] Cmult);
  wire [63:0] full;
  qlal4s3_mult_cell_macro u(
    .Amult({16'b0, Amult}), .Bmult({16'b0, Bmult}),
    .Valid_mult({1'b0, Valid_mult}), .sel_mul_32x32(1'b0), .Cmult(full));
  assign Cmult = full[31:0];
endmodule
"""


def bench(name):
    _, clock, data, outputs, cycles, _ = DESIGNS[name]
    names = [w for w in outputs.replace(",", " ").replace(";", " ").split()
             if w[0] != "[" and w != "wire"]
    if clock is None:
        return f"""
`timescale 1ns/10ps
module tb;
  reg [3:0] {data} = 0; integer i;
  wire {outputs};
  {name} dut(.{data}({data}), {', '.join(f'.{p}({p})' for p in names)});
  initial begin
    for (i = 0; i < {cycles}; i = i + 1) begin
      {data} = i[3:0]; #10 $display("%b", {{{', '.join(names)}}});
    end
    $finish(0);
  end
endmodule
"""
    if name == "reginit":
        return f"""
`timescale 1ns/10ps
module tb;
  reg clk = 0, rst = 0, en = 1; integer seed = 7, i;
  wire [3:0] q;
  reginit dut(.clk(clk), .rst(rst), .en(en), .q(q));
  initial begin
    #5 $display("%b", q);
    for (i = 0; i < {cycles - 1}; i = i + 1) begin
      #5 rst = (i == 10 || i == {cycles // 2}); en = $random(seed);
      #5 clk = 1; #5 $display("%b", q); #5 clk = 0;
    end
    $finish(0);
  end
endmodule
"""
    if name == "sdiobidir":
        return f"""
`timescale 1ns/10ps
module tb;
  reg clk = 0, rst = 1, oe = 0, s_in = 0, ext_b = 0, ext_s = 0; integer seed = 11, i;
  wire s_out; wire [1:0] q;
  wire b_io = oe ? 1'bz : ext_b;
  wire s_io = oe ? 1'bz : ext_s;
  sdiobidir dut(.clk(clk), .rst(rst), .oe(oe), .s_in(s_in), .s_out(s_out), .b_io(b_io), .s_io(s_io), .q(q));
  initial begin
    #20;
    for (i = 0; i < {cycles}; i = i + 1) begin
      #5 rst = i < 3 || i == {cycles // 2}; oe = (i % 4 < 2);
      s_in = $random(seed); ext_b = $random(seed); ext_s = $random(seed);
      #5 clk = 1; #5 $display("%b", {{s_out, b_io, s_io, q}}); #5 clk = 0;
    end
    $finish(0);
  end
endmodule
"""
    if name == "negbram":
        return f"""
`timescale 1ns/10ps
module tb;
  reg clk = 0, rst = 1, en = 0; integer seed = 7, i;
  wire [3:0] q;
  negbram dut(.clk(clk), .rst(rst), .en(en), .q(q));
  initial begin
    #20;
    for (i = 0; i < {cycles}; i = i + 1) begin
      #5 rst = i < 3 || i == {cycles // 2}; en = $random(seed);
      #5 clk = 1; #5 clk = 0; #5 $display("%b", q);
    end
    $finish(0);
  end
endmodule
"""
    ports = names + ([data] if data else []) + (["clk", "rst"] if data else [])
    drive = f"{data} = $random(seed);" if data else ""
    reg_decl = (f"reg [2:0] {data} = 0;" if name == "partial"
                else f"reg {data} = 0;" if data else "")
    return f"""
`timescale 1ns/10ps
module tb;
  reg clk = 0, rst = 1; integer seed = 7, i;
  {reg_decl}
  wire {outputs};
  {name} dut({', '.join(f'.{p}({p})' for p in ports)});
  initial begin
    #20;
    for (i = 0; i < {cycles}; i = i + 1) begin
      #5 rst = i < 3 || i == {cycles // 2}; {drive}
      #5 clk = 1; #5 $display("%b", {{{', '.join(names)}}}); #5 clk = 0;
    end
    $finish(0);
  end
endmodule
"""


def simulate(name, folder, dut, models, pp3_dir, extra_files=(), is_rtl=False):
    """Return the sampled output trace. An unknown value never matches the RTL."""
    folder.mkdir(parents=True, exist_ok=True)
    for extra in extra_files:
        shutil.copyfile(EXAMPLES / extra, folder / extra)
    tb_extra = SOC if name == "quickfeather" else ""
    sim_models = list(models)
    if is_rtl and name == "mult":
        tb_extra += MULT_RTL_WRAP
    (folder / "tb.v").write_text(bench(name) + tb_extra)
    cmd = ["iverilog", "-g2012", "-I", str(pp3_dir), "-DYOSYS", "-s", "tb",
           "-o", str(folder / "sim"), str(folder / "tb.v"), str(dut), *map(str, sim_models)]
    subprocess.run(cmd, cwd=folder, check=True, capture_output=True, text=True)
    return subprocess.run(["vvp", "-n", str(folder / "sim")], cwd=folder, check=True,
                          capture_output=True, text=True, timeout=120).stdout.split()


def call(args, *options):
    run = subprocess.run([sys.executable, ROOT / "scripts/quicklogic_build.py", "--toolchain",
                          args.toolchain, *map(str, options)], capture_output=True, text=True)
    return run.returncode, run.stdout + run.stderr


def good(args, name, models, mult_rtl_model, pp3_dir):
    part, clock, _, _, cycles, extras = DESIGNS[name]
    out = args.work / name
    opts = ["--part", part, "--top", name, "--pcf", EXAMPLES / f"{name}.pcf", "--out", out]
    opts += ["--clock", clock] if clock else ["--no-clock"]
    for extra in extras:
        opts += ["--extra", EXAMPLES / extra]
    opts.append(EXAMPLES / f"{name}.v")
    began = time.monotonic()
    code, text = call(args, *opts)
    seconds = time.monotonic() - began
    assert code == 0, f"{name}: {text}"
    result = json.loads((out / "result.json").read_text())
    assert result["exported"] and not result["undecoded_blocks"]
    if clock:
        assert result["timing_met"] and (result["worst_hold_slack_ns"] is None or result["worst_hold_slack_ns"] >= 0)
    else:
        assert result["timing_met"] is None and result["estimated_fmax_mhz"] is None
    if name in ("bram", "negbram", "initbram"):
        assert result["blocks"]["PB-RAM"] >= 1, f"{name}: expected PB-RAM usage"
    if name == "negbram":
        assert result["ram_clocks_inverted_in_fabric"], "negbram: expected fabric clock inversion"
    if name == "initbram":
        assert result["ram_init_file"] == "initbram_ram.mem" and result["ram_init_words"] == 512
        assert (out / "initbram_ram.mem").is_file() and result["ram_init_note"]
    if name == "sdiobidir":
        assert result["blocks"]["PB-SDIOMUX"] == 3, f"sdiobidir: expected 3 SDIOMUX pins, got {result['blocks']}"
    if name == "reginit":
        assert "q" in result["initialized_registers"]
    if name == "mult":
        assert result["blocks"]["PB-MULT"] >= 1, f"{name}: expected PB-MULT usage"
    assert (out / f"{name}.bit").stat().st_size == ql.IMAGE_BYTES
    rtl_models = [mult_rtl_model] if name == "mult" else []
    rtl = simulate(name, args.work / "sim" / f"{name}-rtl", EXAMPLES / f"{name}.v",
                   rtl_models, pp3_dir, extras, is_rtl=True)
    image = simulate(name, args.work / "sim" / f"{name}-image", out / f"{name}.decoded.v",
                     models, pp3_dir)
    assert len(rtl) == cycles and rtl == image, f"{name}: decoded image differs from RTL"
    assert not any("x" in row or "z" in row for row in rtl), f"{name}: unknown value in RTL trace"
    assert len(set(rtl)) >= 4, f"{name}: the test does not exercise the outputs"
    speed = f"{result['estimated_fmax_mhz']:.1f} MHz estimate" if clock else "combinational"
    extra_blk = ""
    if result["blocks"]["PB-RAM"]:
        extra_blk += f", {result['blocks']['PB-RAM']} RAM"
    if result["blocks"]["PB-MULT"]:
        extra_blk += f", {result['blocks']['PB-MULT']} MULT"
    return (f"{name}: {part}, {speed}, "
            f"{result['blocks']['PB-LOGIC']} logic cells{extra_blk}, "
            f"{result['fasm_features_read_back']} features read back, "
            f"{len(rtl)} cycles equal, {seconds:.0f} s"), result


def fault(args, models, pp3_dir, rtl, index, line, text):
    """Drop one routed feature, rebuild the image and decode it. No line is the control."""
    folder = args.work / "faults" / str(index)
    folder.mkdir(parents=True)
    changed = text.replace(line + "\n", "", 1) if line else text
    assert (changed == text) == (line is None)
    (folder / "f.fasm").write_text(changed)
    (folder / "pins.pcf").write_text((EXAMPLES / "counter.pcf").read_text())
    env = ql.toolchain_env(args.toolchain)
    subprocess.run(["qlfasm", "--dev-type", "ql-eos-s3", "f.fasm", "counter.bit"], cwd=folder,
                   env=env, check=True, capture_output=True)
    subprocess.run(["symbiflow_fasm2bels", "-b", "counter.bit", "-d", "ql-eos-s3", "-p",
                    "pins.pcf", "-P", "PD64"], cwd=folder, env=env, check=True,
                   capture_output=True)
    decoded = folder / "decoded.v"
    decoded.write_text(ql.legal_verilog((folder / "counter.bit.v").read_text(), "counter", {
        "clk": ("input", 1, 0), "rst": ("input", 1, 0), "en": ("input", 1, 0),
        "q": ("output", 4, 0)})[0])
    same = simulate("counter", folder / "sim", decoded, models, pp3_dir) == rtl
    return "equal" if same else "caught"


def faults(args, pool, models, pp3_dir):
    text = (args.work / "counter/counter.fasm").read_text()
    lines = [line for line in text.splitlines() if "ROUTING" in line or "LOGIC" in line]
    lines = [line for line in lines if "pwr" not in line and not line.endswith("'b0")]
    rtl = simulate("counter", args.work / "sim/fault-rtl", EXAMPLES / "counter.v", [], pp3_dir)
    chosen = [None, *lines[::max(1, len(lines) // 5)][:5]]
    jobs = [pool.submit(fault, args, models, pp3_dir, rtl, i, line, text)
            for i, line in enumerate(chosen)]
    outcomes = [job.result() for job in jobs]
    for line, outcome in zip(chosen, outcomes):
        print(f"fault: {outcome}: {line or 'control, nothing dropped'}")
    assert outcomes[0] == "equal", "the unmodified image must match"
    # Some routed features, such as ties of unused inputs, do not affect the outputs.
    assert outcomes.count("caught") >= (len(chosen) - 1) // 2, outcomes


def refusals(args):
    """(label, expected exit code, expected text, slow, options)"""
    work = args.work / "bad"
    work.mkdir()
    pcf, rtl = (EXAMPLES / "counter.pcf").read_text(), EXAMPLES / "counter.v"

    def write(name, text):
        (work / name).write_text(text)
        return work / name

    def options(part="EOS-S3-PD64", top="counter", pins=EXAMPLES / "counter.pcf",
                clock=("--clock", "clk=20"), source=rtl):
        return ["--part", part, "--top", top, "--pcf", pins, *clock, source]

    latch = write("latch.v", """module counter(input clk, input rst, input en, output reg [3:0] q);
  always @* if (en) q = {clk, rst, en, 1'b1};
endmodule
""")
    combloop = write("combloop.v", """module counter(input clk, input rst, input en, output [3:0] q);
  wire w; assign w = ~(en & w); assign q = {3'b0, w ^ clk ^ rst};
endmodule
""")
    inv_flush_bram = write("inv_flush_bram.v", """module counter(input clk, input rst, input en, output [3:0] q);
  wire [17:0] rd;
  ram8k_2x1_cell_macro u(
    .A1_0(11'd0), .A1_1(11'd0), .A2_0(11'd0), .A2_1(11'd0),
    .ASYNC_FLUSH_0(rst), .ASYNC_FLUSH_1(1'b0),
    .ASYNC_FLUSH_S0(1'b1), .ASYNC_FLUSH_S1(1'b0),
    .CLK1_0(clk), .CLK1_1(clk), .CLK1S_0(1'b0), .CLK1S_1(1'b0),
    .CLK1EN_0(1'b1), .CLK1EN_1(1'b1),
    .CLK2_0(clk), .CLK2_1(clk), .CLK2S_0(1'b0), .CLK2S_1(1'b0),
    .CLK2EN_0(en), .CLK2EN_1(1'b0),
    .CONCAT_EN_0(1'b0), .CONCAT_EN_1(1'b0),
    .CS1_0(1'b1), .CS1_1(1'b0), .CS2_0(1'b1), .CS2_1(1'b0),
    .DIR_0(1'b0), .DIR_1(1'b0), .FIFO_EN_0(1'b0), .FIFO_EN_1(1'b0),
    .P1_0(1'b0), .P1_1(1'b0), .P2_0(1'b0), .P2_1(1'b0),
    .PIPELINE_RD_0(1'b0), .PIPELINE_RD_1(1'b0),
    .SYNC_FIFO_0(1'b0), .SYNC_FIFO_1(1'b0),
    .WD_0({18{en}}), .WD_1(18'd0),
    .WEN1_0({en, en}), .WEN1_1(2'b00),
    .WIDTH_SELECT1_0(2'b00), .WIDTH_SELECT1_1(2'b00),
    .WIDTH_SELECT2_0(2'b00), .WIDTH_SELECT2_1(2'b00),
    .RD_0(rd));
  assign q = rd[3:0];
endmodule
""")
    broken = write("broken.v", "module counter(input clk;\n")
    missing = write("missing.pcf", pcf.replace("set_io en   A4\n", ""))
    return [
        ("unknown part", 1, "Unknown part", 0, options(part="EOS3FF512")),
        ("missing pin file", 1, "does not exist", 0, options(pins=work / "none.pcf")),
        ("unassigned port", 1, "port en has no pin", 0, options(pins=missing)),
        ("extra assignment", 1, "not a port bit", 0,
         options(pins=write("extra.pcf", pcf + "set_io ghost G8\n"))),
        ("pin of another package", 1, "not a user pin", 0,
         options(pins=write("pin.pcf", pcf.replace(" A4", " 63")))),
        ("pin used twice", 1, "already used", 0,
         options(pins=write("twice.pcf", pcf.replace(" A4", " IO_9")))),
        ("unsupported pin command", 1, "expected 'set_io", 0,
         options(pins=write("command.pcf", pcf + "set_frequency clk 20\n"))),
        ("clock on an ordinary pin", 1, "not a clock pin", 0,
         options(pins=write("clock.pcf", pcf.replace(" A3", " B3")))),
        ("bad frequency", 1, "expected NAME=MHZ", 0, options(clock=("--clock", "clk=nan"))),
        ("bad seeds", 1, "--seeds must be", 0, ["--seeds", "0", *options()]),
        ("inferred latch", 1, "Latches are refused", 0, options(source=latch)),
        ("combinational loop", 1, "combinational feedback loop", 0, options(source=combloop)),
        ("wrong top", 1, "failed", 0, options(top="nothing")),
        ("syntax error", 1, "failed", 0, options(source=broken)),
        ("inverted BRAM flush", 1, "inverted/dynamic polarity", 1, options(source=inv_flush_bram)),
        ("unconstrained clock", 1, "clocks but 0", 1, options(clock=("--no-clock",))),
        ("timing failure", 3, "Timing not met", 1, options(clock=("--clock", "clk=1000"))),
    ]


def refuse(args, case):
    label, code, words, _, options = case
    out = args.work / "refused" / label.replace(" ", "-")
    got, text = call(args, "--out", out, *options)
    assert got == code and words in text, f"{label}: exit {got}: {text}"
    images = [p.name for p in out.iterdir() if p.suffix in (".bit", ".bin", ".jlink", ".openocd")]
    assert not images, f"{label}: exported {images}"
    return f"refused: {label} (exit {code})"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True, help="new directory")
    parser.add_argument("--jobs", type=int, default=min(3, os.cpu_count() or 1),
                        help="parallel builds (each clocked build runs 2 VPR seeds, ~1.1 GB)")
    args = parser.parse_args()
    args.toolchain, args.work = args.toolchain.resolve(), args.work.resolve()
    args.work.mkdir(parents=True)

    sample = args.work / "sample.fasm"
    sample.write_text("A.B\nC=1'b0\nD=1'b1 # x\nE[5:4]=2'b10\nF[3]=1'b1\n")
    assert ql.features(sample) == {"A.B", "D", "E[5]", "F[3]"}

    text, absent = ql.legal_verilog("module top (\n input a[1],\n output y);\nassign y = a[1];\n"
                                    "endmodule", "t", {"a": ("input", 2, 0), "y": ("output", 1, 0)})
    assert absent == ["a[0]"] and "assign y = \\a[1] ;" in text and ".\\a[1] (a[1])" in text

    text, absent = ql.legal_verilog("module top (\n input [1:0] a,\n output y);\nassign y = a[1];\n"
                                    "endmodule", "t", {"a": ("input", 3, 0), "y": ("output", 1, 0)})
    assert absent == ["a[2]"] and "assign y = a[1];" in text and ".a(a[1:0])" in text

    # Upstream's own cell models (logic + gpio_cell_macro + RAM + MULT), without the QLAL4S3B/QLAL3 SoC stubs.
    pp3_dir = args.toolchain / "env/share/yosys/quicklogic/pp3"
    base_cells = (pp3_dir / "cells_sim.v").read_text().split(
        "// Include simulation models of QLAL4S3B")[0]
    qlal_sim = (pp3_dir / "qlal4s3b_sim.v").read_text()
    gpio_start = qlal_sim.index("module gpio_cell_macro")
    gpio_model = qlal_sim[gpio_start:qlal_sim.index("endmodule", gpio_start) + len("endmodule")]
    mult_sim = (pp3_dir / "mult_sim.v").read_text()
    bram_sim = (pp3_dir / "brams_sim.v").read_text()
    # Upstream brams_sim.v passes parameter INIT down to module ram, but module ram's
    # initial block only reads INIT_FILE (skipped under -DYOSYS) and ignores INIT.
    bram_init_marker = "  initial begin\n`ifndef YOSYS\n    $readmemh(INIT_FILE, ram_dum);\n`endif"
    assert bram_init_marker in bram_sim
    s_idx = bram_sim.index(bram_init_marker)
    e_idx = bram_sim.index("\n  end\n", s_idx) + len("\n  end\n")
    bram_sim = (
        bram_sim[:s_idx]
        + "  initial begin\n    if (INIT !== 9216'bx) begin\n"
          "      for (i = 0; i < DEPTH; i = i + 1)\n        ram[i] = INIT[i*18 +: 18];\n"
          "    end\n  end\n"
        + bram_sim[e_idx:]
    )
    models = [args.work / "cells.v"]
    models[0].write_text(base_cells + "\n" + gpio_model + "\n" + mult_sim + "\n" + bram_sim)
    # Behavioral MULT implementation without the empty blackbox declarations (for RTL sim).
    mult_rtl_model = args.work / "mult_rtl.v"
    mult_rtl_model.write_text(mult_sim[mult_sim.index("module signed_mult"):])

    cases = refusals(args)
    with ThreadPoolExecutor(args.jobs) as pool:
        # The full builds take the longest, so they are queued first.
        builds = {name: pool.submit(good, args, name, models, mult_rtl_model, pp3_dir)
                  for name in DESIGNS}
        others = [pool.submit(refuse, args, case) for case in sorted(cases, key=lambda c: -c[3])]
        summary = {}
        for name, job in builds.items():
            text, summary[name] = job.result()
            print(text, flush=True)
        for job in others:
            print(job.result(), flush=True)
        faults(args, pool, models, pp3_dir)
    (args.work / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("PASS")


if __name__ == "__main__":
    raise SystemExit(main())
