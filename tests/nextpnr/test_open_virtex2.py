#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Run small Virtex-II designs, a package sweep, or published image checks."""
import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
from functools import partial
import hashlib
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(Path(__file__).resolve().parent), str(ROOT / "scripts")]
import test_open_virtex as base
import open_virtex_decode
import open_virtex2_sim
import open_virtex2 as v2
from open_virtex2_codec import load, rebuild
from open_virtex2_decode import Image

HERE = ROOT / "results/open-virtex2"
TOP = (HERE / "top.v").read_text()
BLOCKS = (HERE / "blocks.v").read_text()


DUAL = """module top(input clk, input we, input [9:0] wa, input [9:0] ra, input [15:0] data,
                  output reg [15:0] q, output [31:0] m);
(* ram_style = "block" *) reg [15:0] mem [0:1023];
integer i;
initial for (i=0; i<1024; i=i+1) mem[i] = 16'h5678 + i;
always @(posedge clk) begin
  if (we && (wa != ra)) mem[wa] <= data;
  q <= mem[ra];
end
assign m = q * data;
endmodule
"""


def every_pad(part):
    """Four independent clocks. Each remaining bonded I/O is read or driven."""
    dev = v2.Device(part)
    count = sum(p in dev.pads for p in dev.bond.values())
    ins = (count - 4) // 2
    outs = count - 4 - ins
    return f"""module top(input [3:0] ck, input [{ins-1}:0] a, output reg [{outs-1}:0] q);
  reg [{ins-1}:0] r = 0;
  genvar i;
  generate
    for (i=0; i<{ins}; i=i+1) begin: inputs
      always @(posedge ck[i%4]) r[i] <= a[i];
    end
    for (i=0; i<{outs}; i=i+1) begin: outputs
      initial q[i] = i % 3 == 0;
      always @(negedge ck[(i+1)%4]) q[i] <= r[i%{ins}] ^ r[(i+3)%{ins}];
    end
  endgenerate
endmodule
"""


# Six blocks for the four of an XC2V40: the products become logic, the memory stays.
CROWDED = """module top(input clk, input [4:0] a, input [4:0] b, input we, output reg [9:0] y, output reg [7:0] r);
  reg [7:0] m [0:1023]; reg [9:0] p [0:4]; reg [9:0] at = 0; integer i;
  initial for (i = 0; i < 1024; i = i + 1) m[i] = i * 37;
  always @(posedge clk) begin
    at <= at + {a, b[4:1], 1'b1};
    if (we) m[at] <= {a[2:0], b};
    r <= m[at];
    for (i = 0; i < 5; i = i + 1) p[i] <= (a ^ i) * (b + i);
    y <= p[0] ^ p[1] ^ p[2] ^ p[3] ^ p[4];
  end
endmodule
"""


def pins(part, source, clocks):
    dev = v2.Device(part)
    ios = sorted(pin for pin, pad in dev.bond.items() if pad in dev.pads)
    direct = [pin for pin in ios if dev.homes_of(dev.bond[pin])]
    selected = direct[:len(clocks)] if source != base.EDGE else []
    chosen = dict(zip(clocks, selected))
    other = [pin for pin in ios if pin not in selected]
    labels = [x for x in base.labels(base.ports_of(source)) if x not in chosen]
    chosen.update(zip(labels, other, strict=False))
    return "".join(f"set_io {port} {pin}\n" for port, pin in chosen.items())


def simulate(folder, source, raw, report, clocks):
    # Reuse the Virtex testbench generator, replacing its device-specific byte reader.
    g, frames, *_ = load(raw)
    image = Image(g, frames)
    decoder = SimpleNamespace(read_header=open_virtex_decode.read_header, part_of=lambda name: [g.device],
                              read_frames=lambda *args: [frames], read_packets=lambda body: None,
                              Image=lambda *args: image, verilog=open_virtex2_sim.verilog)
    with patch.object(base, "decode", decoder), patch.object(base, "virtex_grid", lambda name: g):
        return base.simulate(folder, source, raw, report["pads"], clocks, 128)


def mutations(original, dev, raw, design, path, top):
    """Forge new CRCs after changing each of several known settings."""
    count = original(dev, raw, design, path, top)
    g, frames, fields, *_ = load(raw)
    candidates = []
    for n, piece in enumerate(design.slices):
        tile, bel = design.tile(n)
        for half, h in zip(piece.halves, "FG"):
            if half.flop:
                candidates.append((tile, bel, "FF" + ("X" if h == "F" else "Y") + "_INIT"))
                break
        if candidates:
            break
    for pad in design.net.drives:
        if not isinstance(pad, v2.blocks.Pin):
            iob, bel, *_ = dev.pads[design.of_bit[pad]]
            candidates += [(iob, bel, "V2_PDRIVE"), (iob, bel, "V2_SLEW")]
            break
    for name, tile in design.blocks.items():
        block = design.net.blocks[name]
        candidates.append((tile, block.bel, "DATA" if block.bel == "BRAM" else "PREG"))
    for tile, bel, key in candidates:
        bit = g.db["tiles"][tile.kind]["bels"][bel]["bits"][key][-1]
        changed = frames.copy()
        g.write(tile, g.read(tile, frames) ^ (1 << max(bit, ~bit)), changed)
        bad = v2.open_virtex.write_bit(top, fields["b"], v2.write_body(g, changed))
        try:
            original(dev, bad, design, path, top)
        except ValueError:
            continue
        raise AssertionError(f"failed to detect a change to {tile}.{bel}.{key}")
    print("detected", [key for _, _, key in candidates])
    return count


def run(job):
    part, standard, source, clocks, tools = job
    base.TOOLS = tools
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        rtl, pcf = folder / "top.v", folder / "top.pcf"
        rtl.write_text(source)
        pcf.write_text(pins(part, source, clocks))
        args = SimpleNamespace(device=part, io_standard=standard, source=[rtl], top="top", yosys=tools.yosys,
                               out=folder / "out", pcf=pcf)
        if not tools.sweep and (part, source) in (("XC2V40-CS144", TOP), ("XC2V250-FG256", BLOCKS)):
            with patch.object(v2, "verify", partial(mutations, v2.verify)):
                report = v2.build(args)
        else:
            report = v2.build(args)
        if source in (BLOCKS, DUAL):
            base.need(report["block_rams"] == report["multipliers"] == 1, "hard blocks not inferred")
        if source == CROWDED:
            base.need((report["block_rams"], report["multipliers"]) == (1, 0), "wrong choice of blocks")
        if source == base.MIXED:  # the same setting in the PCF
            pcf.write_text(pcf.read_text().replace("set_io", f"set_io -io_std {standard.lower()}"))
            again = v2.build(SimpleNamespace(**{**vars(args), "io_standard": "LVCMOS33", "out": folder / "again"}))
            base.need(again["sha256"] == report["sha256"], "-io_std gives another image")
        raw = (args.out / "design.bit").read_bytes()
        seen, moves = simulate(folder, source, raw, report, clocks)
        base.need(hashlib.sha256(raw).hexdigest() == report["sha256"], "incorrect digest")
        result = {k: report[k] for k in ("part", "luts", "registers", "carry_stages", "global_clocks",
                                         "functions_checked", "bytes", "sha256")}
        print(part, round(time.perf_counter() - start, 2), report["seconds"], flush=True)
        return dict(result, standard=standard, comparisons=seen, changes=moves)


def rejection_tests(args):
    part = "XC2V40-CS144"
    good = pins(part, TOP, ["clk"])
    dev = v2.Device(part)
    power = next(p for p, pad in dev.bond.items() if pad == "GND")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        rtl, pcf, out = folder / "top.v", folder / "top.pcf", folder / "out"
        rtl.write_text(TOP)
        cases = [
            ("XC2V40-9CS144", good, "LVCMOS33", "not listed"),
            ("XC2VPX20-FF896", good, "LVCMOS33", "not listed"),
            (part, good, "LVTTL", "must be LVCMOS33 or LVCMOS25"),
            (part, good.replace("set_io", "set_io -io_std LVTTL"), "LVCMOS33", "must be LVCMOS33 or LVCMOS25"),
            (part, good.replace("set_io", "set_io -io_std LVCMOS25", 1), "LVCMOS33", "every pad the same -io_std"),
            (part, "set_vccaux 3.3\n" + good, "LVCMOS33", "fixed VCCAUX"),
            (part, good + "set_io clk A1\n", "LVCMOS33", "not an I/O"),
            (part, f"set_io clk {power}\n", "LVCMOS33", "not an I/O"),
            (part, good + good, "LVCMOS33", "duplicate"),
            (part, "set_io clk ZZ999\n", "LVCMOS33", "has no pin"),
            (part, "set_io -pullup yes clk A3\n", "LVCMOS33", "expected set_io"),
            (part, "", "LVCMOS33", "has no pin"),
        ]
        for code, text, standard, error in cases:
            pcf.write_text(text)
            cmd = [sys.executable, "-I", "-B", str(ROOT / "scripts/open_virtex2.py"), "--device", code, "--top",
                   "top", "--pcf", str(pcf), "--source", str(rtl), "--out", str(out), "--yosys", args.yosys,
                   "--io-standard", standard]
            result = subprocess.run(cmd, text=True, capture_output=True, timeout=120)
            base.need(result.returncode == 1 and error in result.stderr and not out.exists(),
                      f"failed refusal for {code} {error}: {result.stderr}")
    print(len(cases), "refusals passed")


def corruptions():
    # A change to the CRC, data, length, ID, address or startup must be rejected.
    g = v2.virtex2_grid("xc2v40")
    frames = [i << 2 for i in range(g.frames)]
    for debug in (False, True):
        raw = v2.open_virtex.write_bit("top", "2v40cs144", v2.write_body(g, frames, debug))
        base.need(load(raw)[1] == frames, "frame mismatch")
        for pos in range(80, len(raw), len(raw) // 30):
            damaged = bytearray(raw)
            damaged[pos] ^= 1
            try:
                load(bytes(damaged), full=False)
            except ValueError:
                continue
            raise AssertionError(f"undetected corruption at {pos}")
    # A valid CRC cannot hide an unexplained write to a reserved RAM data frame.
    frames = [0] * g.frames
    frames[g.far.index(1 << 25)] = 1
    raw = v2.open_virtex.write_bit("top", "2v40cs144", v2.write_body(g, frames))
    base.need(Image(*load(raw)[:2]).leftovers(), "unexplained change went undetected")
    print("60 bad packets and one unexplained bit detected")
    # Exercise the Pro idle-state guard independently of netlist comparison.
    dev = v2.Device("XC2VP30-FF896")
    g = dev.grid
    for kind in ("INT_PPC", "GIGABIT_N", "GIGABIT_S"):
        tile = next(t for t in g.tiles if t.kind == kind)
        mask = int(g.db["protected"][kind], 16)
        frames = [0] * g.frames
        g.write(tile, mask & -mask, frames)
        raw = v2.open_virtex.write_bit("top", "2vp30ff896", v2.write_body(g, frames))
        try:
            v2.verify(dev, raw, None, None, "top")
        except ValueError as exc:
            base.need("non-idle PowerPC or RocketIO" in str(exc), str(exc))
        else:
            raise AssertionError(f"accepted a change to {kind}")
    print("3 non-idle PowerPC/RocketIO settings detected")


def vendor(folder, tools):
    with (HERE / "vendor_images.tsv").open() as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    with (HERE / "vendor_sources.tsv").open() as f:
        for row in csv.DictReader(f, delimiter="\t"):
            raw = (folder / row["file"]).read_bytes()
            base.need(hashlib.sha256(raw).hexdigest() == row["sha256"], row["file"])
    for row in rows:
        raw = (folder / row["file"]).read_bytes()
        base.need(hashlib.sha256(raw).hexdigest() == row["sha256"], row["file"])
        decoded = load(raw, full=False)
        base.need(rebuild(decoded) == raw, "failed round trip " + row["file"])
        if row["file"].endswith(".debug.bit"):
            base.need(not any(decoded[1]), "nonzero null design")
        if row["file"] == "PS2-keyboard.bit":
            keyboard(folder, tools, raw)
        elif row["file"] == "Text-Display.bit":
            display(folder, tools, raw)
        elif row["file"] in ("tmb.bit", "nf2.bit", "Low-Pass-Filter.bit"):
            g, frames, *_ = load(raw)
            for far, value in g.fixups:
                frames[g.far.index(far)] = value
            image = Image(g, frames)
            if row["file"] == "Low-Pass-Filter.bit":
                # The published 65535-byte MIF occupies four banks of eight 16Kx1 memories.
                # Compare the contents independently of placement and address routing.
                mif = (folder / "filter_ram_image.mif").read_text().split()
                pixels = [int(x, 2) for x in mif] + [0]
                planes = [int("".join(str(x >> bit & 1) for x in reversed(pixels[i:i+16384])), 2)
                          for i in range(0, 65536, 16384) for bit in range(8)]
                blocks = [p["=DATA"] for _, p in image.cells.values() if "=DATA" in p]
                base.need(sorted(planes) == sorted(blocks), "RAM data differs from the published MIF")
                print(len(blocks), "matching 16Kx1 RAM contents")
            print(row["file"], len(image.cells), "decoded cells,",
                  sum(x.bit_count() for _, x in image.leftovers()), "untraced bits")
    print(len(rows), "byte-exact vendor round trips")


def keyboard(folder, tools, raw):
    rtl = folder / "keyb.v"
    base.need(hashlib.sha256(rtl.read_bytes()).hexdigest() ==
              "a79a9c569329c6fa4e44f09e5fe276947e064af9e341aa01b3122d3eb49715c6", "wrong keyboard source")
    g, frames, *_ = load(raw)
    image = Image(g, frames)
    bond = g.db["bonds"][g.db["devices"][g.device]["bonds"]["ff896"]]["pins"]
    # mycons.ucf from the same revision, in the HDL's port order.
    pads = dict(zip(["kb_clock", "data", "led[0]", "led[1]", "led[2]", "led[3]"],
                    [bond[pin] for pin in ("AG2", "AG1", "AC4", "AC3", "AA6", "AA5")]))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "model.v").write_text(open_virtex_decode.verilog(image, pads))
        subprocess.run([tools.iverilog, "-g2005", "-o", "sim", str(HERE / "keyboard_tb.v"), "model.v",
                        str(rtl.resolve())], cwd=work, check=True, timeout=60)
        result = subprocess.run([tools.vvp, "sim"], cwd=work, capture_output=True, text=True, check=True, timeout=60)
        base.need("PASS" in result.stdout, result.stdout)
        print(result.stdout.strip())


def display(folder, tools, raw):
    mif = "font_rom.mif"
    g, frames, *_ = load(raw)
    image = Image(g, frames)
    bond = g.db["bonds"][g.db["devices"][g.device]["bonds"]["ff896"]]["pins"]
    ucf = (folder / "text_lb4ucf.ucf").read_text()
    pads = {a: bond[b] for a, b in re.findall(r'NET "(\S+)" LOC = "(\w+)";', ucf)}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / mif).write_bytes((folder / mif).read_bytes())
        (work / "model.v").write_text(open_virtex2_sim.verilog(image, pads))
        files = [str((folder / file).resolve()) for file in ("text_mylab4.v", "text_vga.v", "text_keyb.v")]
        bench = HERE / "display_tb.v"
        subprocess.run([tools.iverilog, "-g2005", "-o", "sim", str(bench), "model.v", *files],
                       cwd=work, check=True, timeout=60)
        result = subprocess.run([tools.vvp, "sim"], cwd=work, capture_output=True, text=True, check=True, timeout=180)
        print(bench.name, result.stdout.strip())
        bad, colors = map(int, re.search(r"bad\s+(\d+) colors\s+(\d+)", result.stdout).groups())
        base.need(bad == 0 and colors > 0, f"{bad} VGA mismatches, {colors} color samples")


def benchmark(tools):
    from open_virtex_route import Router
    for part, src, clocks in [("XC2V40-CS144", TOP, ["clk"]),
                              ("XC2V250-FG256", base.MIXED, ["clk", "ca", "cb", "cc", "cd"]),
                              ("XC2VP40-FF1152", TOP, ["clk"])]:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "top.v").write_text(src)
            args = SimpleNamespace(source=[folder / "top.v"], top="top", yosys=tools.yosys)
            path = v2.open_virtex.synthesize(args, v2.Device(part), folder)
            pcf = pins(part, src, clocks)
            for router in (Router, v2.FastRouter):
                dev = v2.Device(part)
                d = v2.Design(dev, path, "top", v2.open_virtex.read_pins(pcf, dev))
                d.connect()
                d.place(1)
                start = time.perf_counter()
                r = router(dev.grid, avoid=v2.ENDS, cost=v2.s3.COST, margin=3, cap=8.0)
                d.route(r)
                seconds = time.perf_counter() - start
                raw = v2.open_virtex.write_bit("top", part[2:].replace("-", "").lower(),
                                              v2.write_body(dev.grid, d.write(r)))
                v2.verify(dev, raw, d, path, "top")
                print(part, router.__name__, round(seconds, 4), r.turns,
                      sum(len(p) for p, _ in d.routed.values()), len(d.slices), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--jobs", type=int, default=3, choices=range(1, 5))
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--vendor", type=Path)
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()
    if args.benchmark:
        return benchmark(args)
    if args.vendor:
        return vendor(args.vendor, args)
    if not args.sweep:
        corruptions()
        rejection_tests(args)
    with v2.PARTS.open() as f:
        parts = [r["part"] for r in csv.DictReader(f, delimiter="\t")]
    jobs = [(part, "LVCMOS33", TOP, ["clk"], args) for part in
            (parts if args.sweep else ["XC2V40-CS144", "XC2V1000-FG256", "XC2VP30-FF896"])]
    if not args.sweep:
        jobs += [(part, "LVCMOS25", base.MIXED, ["clk", "ca", "cb", "cc", "cd"], args)
                 for part in ("XC2V250-FG256", "XC2VP2-FG256")]
        jobs += [(part, "LVCMOS33", BLOCKS, ["clk"], args) for part in ("XC2V250-FG256", "XC2VP2-FG256")]
        jobs += [("XC2V40-CS144", "LVCMOS33", CROWDED, ["clk"], args), ("XC2V1000-FG256", "LVCMOS25", DUAL, ["clk"], args),
                 ("XC2VP30-FF896", "LVCMOS33", base.EDGE, ["clk", "slow"], args)]
        jobs += [(part, "LVCMOS25", every_pad(part), [f"ck[{i}]" for i in range(4)], args)
                 for part in ("XC2V40-CS144", "XC2VP2-FF672")]
        # More than 1,500 slices, and around the PowerPC of an XC2VP4: the placer for large designs.
        jobs += [(part, "LVCMOS33", base.FILL.replace("STAGES", "60"), ["clk"], args) for part in ("XC2V500-FG256", "XC2VP4-FG256")]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, jobs))
    if args.csv:
        with args.csv.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(results[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(results)
    print(len(results), "passed")


if __name__ == "__main__":
    main()
