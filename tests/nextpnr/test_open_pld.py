"""XC9500, XC9500XL and XC9500XV images: decoder, corruption, rejection, package sweep and simulation.

  python test_open_pld.py --yosys EXE [--iverilog EXE --vvp EXE]
      [--xc9500-dis EXE --databases DIR] [--jedcompare EXE --ise DIR --reference DIR] [--csv FILE]

--xc9500-dis is the Project Combine disassembler. With it the simulation model
is built from its text, so open_pld.py's own decoder is not trusted.
--jedcompare is FuseCraft's comparator; --ise holds images written by Xilinx ISE.
--reference is the tests folder of FuseCraft, whose xc9500 and xc95xl folders hold more of them.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import json
from multiprocessing import Pool
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_pld as pld

# Defaults run everything. Separate processes can share the work:
#   --only Format,Rejection   --only Corruption.test_xc9500xv   --only sweep --shard 2/3   --only reference
TOOLS = argparse.Namespace(yosys=None, iverilog=None, vvp=None, xc9500_dis=None, databases=None,
                           jedcompare=None, ise=None, reference=None, csv=None)
PARTS = [r["part"] for r in csv.DictReader((ROOT / "lib/open_pld.tsv").open(), delimiter="\t")]

MIXED = """module top(input clk,rst,en,load,input [3:0] d,output reg [3:0] q,output co,inout io,
  output par,output z,output reg s);
reg [11:0] c=12'h5; initial begin q=4'h9; s=1; end
always @(posedge clk or posedge rst) if(rst) q<=4'h9; else if(load) q<=d; else if(en) q<=q+1;
always @(posedge clk) c<=c+1;
always @(negedge clk) s<=io^c[3];
assign co=&c[4:1]; assign io=(en&~load)?q[3]:1'bz; assign par=^d^s; assign z=q[3];
endmodule"""
# Product-term clock, set with reset, gated enable, inverted enable and an 11-term function.
HARD = """module top(input clk,ck2,a,b,c,e,input [6:0] d,output reg x,output reg y,output w,output t,
  output reg r,output one,output thru);
initial begin x=0;y=1;r=0; end
always @(posedge ck2 or posedge a) if(a) x<=0; else if(b&c) x<=d[0]^x;
wire set=b&~a; // releasing reset under set must set, which RTL simulation misses with plain b
always @(negedge clk or posedge a or posedge set) if(a) y<=0; else if(set) y<=1; else y<=^d[3:0];
always @(posedge clk or negedge c) if(!c) r<=1; else if(e) r<=(d[0]&d[1])|(d[2]&d[3])|(d[4]&d[5]&d[6]);
assign w=(d[0]&d[1])|(d[1]&d[2])|(d[2]&d[3])|(d[3]&d[4])|(d[4]&d[5])|(d[5]&d[6])|(a&d[0])
  |(a&d[3])|(b&d[6])|(c&~d[2]&a)|(e&~d[1]&b);
assign t=(d[0]|d[1])?1'bz:e; assign one=1; assign thru=d[2];
endmodule"""


# Pins that float through a case, a nested choice, a default or half of a word, and an output that repeats a pin.
FLOAT = """module top(input [1:0] s,input a,b,e,inout [1:0] io,output reg c,output n,output w,output t,output seen,
  output reg [1:0] p);
always @* case(s) 0:c=a; 1:c=b; 2:c=a^b; default:c=1'bz; endcase
assign n=s[0]?b:(s[1]?a:1'bz), w=s[0]?(e?b:1'bz):(s[1]?a:1'bz), t=s[0]?(s[1]?a:1'bz):1'bz;
assign io=e?{a,1'bz}:(s[0]?2'b01:2'bzz), seen=io[0];
always @* begin p=2'bzz; if(e) case(s) 0:p={a,b}; 1:p[1]=b; endcase end
endmodule"""

# Two buffers that agree, a bus with one driver at a time, a nested enable, and an inout that is only read or repeated.
SHARED = """module top(input a,b,c,inout io,inout idle,output y,output n,output x,output z,output seen);
assign y=1'bz; bufif1(y,a,b); bufif1(y,b,a);
wire w; assign w=b?a:1'bz; assign w=b?1'bz:~a; assign n=w;
wire k=b?1'b0:1'bz; assign x=a?k:1'b1;
assign io=c?a:1'bz; assign seen=io; assign idle=1'bz; assign z=idle^a; endmodule"""

# A register that holds a z, which takes a second one for the enable, next to a bus inside the design.
HELD = """module top(input clk,a,b,e,output reg y,output n,output z,inout io); initial y=1'bz;
reg d; initial d=0; always @(posedge clk) begin y<=e?a^d:1'bz; d<=b; end
wire t; assign t=a?b:1'bz; assign t=a?1'bz:d; assign n=t^e; assign io=d?a:1'bz; assign z=~io; endmodule"""

# Every global net: three clocks, active-low set/reset and output enables of both polarities.
GLOBALS = """module top(input clk,ck2,ck3,gsr,goe0,goe1,en,b,input [2:0] d,output reg [2:0] q,output reg r,
  output y,output z,inout io); initial begin q=0; r=1; end
always @(posedge clk or negedge gsr) if(!gsr) q[0]<=0; else if(en) q[0]<=d[0]^q[1];
always @(negedge ck2 or negedge gsr) if(!gsr) q[1]<=1; else q[1]<=d[1]^q[0];
always @(posedge ck3) q[2]<=^d;
wire set=b&d[2]&gsr;
always @(posedge clk or negedge gsr or posedge set) if(!gsr) r<=0; else if(set) r<=1; else if(en) r<=io^r;
assign y=goe0?q[0]:1'bz; assign z=goe1?1'bz:q[2]; assign io=goe0?d[0]:1'bz; endmodule"""
# One function with 40 products, which needs a chain of donors on a device this small.
CHAIN = "module top(input clk,input [11:0] d,output reg y,output w); initial y=0;\nwire f=" + "|".join(
    f"(d[{i % 12}]&{'~' if i % 3 else ''}d[{(i + 1 + i // 12) % 12}]&d[{(i * 5 + 3 + i // 12) % 12}]&"
    f"{'~' if i % 2 else ''}d[{(i * 7 + 6) % 12}])"
    for i in range(40)) + ";\nalways @(posedge clk) y<=f; assign w=y&d[0]; endmodule"


def wide(width):
    return f"""module top(input clk,rst,en,input [7:0] d,output [7:0] q,output tick);
reg [{width-1}:0] n=1; reg [{width-1}:0] h=0;
always @(posedge clk or posedge rst) if(rst) n<=1; else if(en) n<=n+1;
always @(posedge clk) if(d==8'h3c) h<=0; else h<={{h[{width-2}:0],h[{width-1}]}}^{{d,{{{width-16}{{1'b0}}}},d}};
assign q=h[{width-1}:{width-8}]^n[7:0]; assign tick=&n[6:2]; endmodule"""


def full(width):
    """Nearly every macrocell in use."""
    return f"""module top(input clk,en,a,output [3:0] q); reg [{width-1}:0] r=1;
always @(posedge clk) if(en) r<={{r[{width-2}:0],r[{width-1}]^r[{width//2}]^a}}; assign q=r[{width-1}:{width-4}];
endmodule"""


def dense(count, width):
    """Loadable up/down counters and a shift register that together use every macrocell of a small part."""
    top, each = width - 1, range(count)
    return (f"module top(input clk,up,en,input [{count - 1}:0] load,input [{top}:0] d,output [{count - 1}:0] y);\n"
            + "".join(f"reg [{top}:0] c{i}=0; always @(posedge clk) if(load[{i}]) c{i}<=d; else if(en) c{i}<=up?c{i}+1:c{i}-1;\n"
                      for i in each)
            + f"reg [3:0] s=0; always @(posedge clk) s<={{s[2:0],c0[{top}]}};\n"
            + "assign y={" + ",".join(f"c{i}[{top}]^s[3]" for i in reversed(each)) + "};\nendmodule")


def every_pad(count):
    """Each pad is used: half as inputs, half as registered or combinational outputs."""
    n, m = (count - 1) // 2, count - 1 - (count - 1) // 2
    return f"""module top(input clk,input [{n-1}:0] i,output [{m-1}:0] o); reg [{m-1}:0] r=0;
genvar g; generate for(g=0;g<{m};g=g+1) begin
always @(posedge clk) r[g]<=i[g%{n}]^(i[(g+1)%{n}]&r[(g+3)%{m}]);
if(g%2) assign o[g]=r[g]; else assign o[g]=r[g]^i[(g+2)%{n}]; end endgenerate endmodule"""


def ports(source):
    """(direction, name) of every bit, from the header of the designs above."""
    result, way, size = [], None, None
    for item in re.search(r"module top\((.*?)\);", source, re.S)[1].split(","):
        m = re.fullmatch(r"\s*(?:(input|output|inout)\s*(?:reg)?\s*(\[(\d+):0\])?\s*)?(\w+)\s*", item)
        if m[1]:
            way, size = m[1], m[3]
        result += [(way, m[4])] if size is None else [(way, f"{m[4]}[{i}]") for i in range(int(size) + 1)]
    return result


def pinout(source, part, seed=1, clocks=("clk",)):
    dev = pld.Device(part)
    where = {pad: pin for pin, pad in dev.pads.items()}
    special = {"gsr": dev.gsr, "goe0": dev.goe[0], "goe1": dev.goe[1]}
    pins = {name: where[dev.gclk[i]] for i, name in enumerate(clocks)}
    pins.update({n: where[special[n]] for _, n in ports(source) if n in special})
    rest = sorted(set(dev.pads) - set(pins.values()))
    random.Random(f"{part}{seed}").shuffle(rest)
    pins.update(zip([n for _, n in ports(source) if n not in pins], rest))
    return pins


def compile_design(folder, source, part, pins, name="build"):
    (folder / f"{name}.v").write_text(source)
    (folder / f"{name}.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
    args = argparse.Namespace(device=part, pcf=folder / f"{name}.pcf", source=[folder / f"{name}.v"],
                              out=folder / name, top="top", yosys=TOOLS.yosys)
    return pld.build(args)


def dump(dev, bits):
    """open_pld's decoder, in the form `parse_dump` gives for the upstream disassembler."""
    config, products, wired = pld.decode(dev, bits)
    fields = {k: v for k, v in config.items() if k[0] not in ("im", "ibuf")}
    fields.update({("fb", k[1], f"IM[{k[2]}].MUX"): v for k, v in config.items() if k[0] == "im"})
    return fields, {k: v for k, v in products.items() if v}, {k: v for k, v in wired.items() if v}


def parse_dump(text):
    fields, products, wired = {}, {}, {}
    for line in text.splitlines():
        head, _, tail = line.partition(":")
        head = head.split()
        if head[0] == "PT":
            products[tuple(map(int, head[1:]))] = {(int(x.lstrip("!")), x[0] != "!") for x in tail.split()}
        elif head[0] == "UIM":
            wired[tuple(map(int, head[1:]))] = {tuple(map(int, x.split("."))) for x in tail.split()}
        elif head[0] in ("GLOBAL", "FB", "MC"):
            for item in tail.split():
                name, _, value = item.lstrip("!").partition("=")
                value = re.sub(r"(IOB|MC)_C0B(\d+)MC(\d+)", r"\1_\2_\3", value) or item[0] != "!"
                fields[(head[0].lower(), *map(int, head[1:]), name)] = value
    return fields, products, wired


def model(fields, products, wired, dev):
    """Verilog of the whole device, written from the structure document's equations."""
    old, bonded = dev.old, sorted(dev.pads.values())
    pads = ["p_%d_%d" % p for p in bonded]
    out = ["module chip(" + ",".join("inout " + p for p in pads) + ");"]
    for fb in range(dev.blocks):
        for mc in range(18):
            out.append(f"wire o_{fb}_{mc},u_{fb}_{mc}; wire [4:0] t_{fb}_{mc}; wire e_{fb}_{mc};")
    pin = lambda p: "p_%d_%d" % p if p in bonded else "1'b0"

    def network(kind, i, special):
        if not old:
            return pin(special[i]) if fields["global", f"{kind}{i}_ENABLE"] else "1'b0"
        mux = fields["global", f"{kind}{i}_MUX"]
        return "1'b0" if mux == "NONE" else f"({pin(special[int(mux[-1])])}^1'b{int(fields['global', f'{kind}{i}_INV'])})"
    out.append(f"wire fsr={pin(dev.gsr)}^1'b{int(fields['global', 'FSR_INV'])};")
    out += [f"wire fclk{i}={network('FCLK', i, dev.gclk)};" for i in range(3)]
    out += [f"wire foe{i}={network('FOE', i, dev.goe)};" for i in range(len(dev.goe))]
    for fb in range(dev.blocks):
        for im in range(36 if old else 54):
            source = fields["fb", fb, f"IM[{im}].MUX"]
            if source == "NONE":
                value = "1'b0" if old else "1'bx"
            elif source == "UIM":
                value = "&{1'b1" + "".join(",u_%d_%d" % k for k in sorted(wired.get((fb, im), ()))) + "}"
            elif source.startswith("FBK_MC"):
                value = f"o_{fb}_{source[6:]}"
            else:
                kind, a, b = source.split("_")
                value = f"o_{a}_{b}" if kind == "MC" else pin((int(a), int(b)))
            out.append(f"wire i_{fb}_{im}={value};")
        for mc in range(18):
            c = lambda n, m=mc: fields["mc", fb, m % 18, n]
            u, on = f"{fb}_{mc}", fields["fb", fb, "ENABLE"]
            terms = []
            for pt in range(5):
                row = sorted(products.get((fb, mc, pt), ()))
                if c(f"PT[{pt}].ALLOC") == "NONE":
                    terms.append("1'b0")
                else:
                    terms.append("&{1'b1" + "".join(("," if p else ",~") + f"i_{fb}_{i}" for i, p in row if on) + "}")
            out.append(f"assign t_{u}={{{','.join('(' + t + ')' for t in reversed(terms))}}};")
            pick = lambda kind: "|".join(["1'b0"] + [f"t_{u}[{p}]" for p in range(5) if c(f"PT[{p}].ALLOC") == kind])
            special = lambda p: f"t_{u}[{p}]" if c(f"PT[{p}].ALLOC") == "SPECIAL" else "1'b0"
            up, down = f"e_{fb}_{(mc-1)%18}", f"e_{fb}_{(mc+1)%18}"
            open_up = c("EXPORT_CHAIN_DIR", mc - 1) == "UP" and (mc != 0 or fields["fb", fb, "EXPORT_ENABLE"])
            export, total = pick("EXPORT"), pick("SUM")
            if c("IMPORT_UP_ALLOC") == "SUM":
                total += "|" + up
            elif open_up:
                export += "|" + up
            if c("IMPORT_DOWN_ALLOC") == "SUM":
                total += "|" + down
            elif c("EXPORT_CHAIN_DIR", mc + 1) == "DOWN":
                export += "|" + down
            out.append(f"assign e_{u}={export};")
            out.append(f"wire x_{u}=({total})^{special(4)}^1'b{int(c('INV'))};")
            if c("OUT_MUX") == "COMB":
                out.append(f"assign o_{u}=x_{u};")
            else:
                mux, ce = c("CLK_MUX"), "NONE" if old else c("CE_MUX")
                clk = special(0) if mux == "PT" else mux.lower()
                rst = "fsr" if c("RST_MUX") == "FSR" else "1'b0" if ce == "PT2" else special(2)
                pre = "fsr" if c("SET_MUX") == "FSR" else "1'b0" if ce == "PT3" else special(3)
                ena = "1'b1" if ce == "NONE" else special(int(ce[2]))
                data = f"x_{u}" + (f"^q_{u}" if c("REG_MODE") == "TFF" else "")
                out.append(f"reg q_{u}=1'b{int(c('REG_INIT'))}; assign o_{u}=q_{u};"
                           f"wire k_{u}={clk}^1'b{int(not old and c('CLK_INV'))},r_{u}={rst},s_{u}={pre},p_{u}_=s_{u}&~r_{u};"
                           f"always @(posedge k_{u} or posedge r_{u} or posedge p_{u}_) if($time>0) if(r_{u}) q_{u}<=0;"
                           f"else if(s_{u}) q_{u}<=1; else if({ena}) q_{u}<={data};")
            enable = special(1) if c("OE_MUX") == "PT" else c("OE_MUX").lower()
            if old:
                choose = {"GND": "1'b0", "VCC": "1'b1", "OE_MUX": enable}
                out.append(f"assign u_{u}=(({choose[c('UIM_OE_MUX')]})?o_{u}:1'b1)^1'b{int(c('UIM_OUT_INV'))};")
                enable = choose[c("IOB_OE_MUX")]
            else:
                enable += f"^1'b{int(c('OE_INV'))}"
            if (fb, mc) in bonded:
                out.append(f"assign p_{u}=" + ("1'b0;" if c("IOB_GND") else f"({enable})?o_{u}:1'bz;"))
    return "\n".join(out + ["endmodule"])


def simulate(folder, name, source, dev, pins, dumped, steps=12000):
    """Drive the source and the decoded chip together, one random input edge at a time."""
    bits = ports(source)
    wires = {n: "g_" + re.sub(r"\W", "_", n) for _, n in bits}
    driven = [n for w, n in bits if w != "output"]
    text = [model(*dumped, dev), "module tb; integer i,k,bad=0,moved=0; reg [255:0] v=0,old=0;"]
    for i, (way, n) in enumerate(bits):
        text.append(f"wire {wires[n]},{wires[n]}_c;")
        if way != "output":
            k = driven.index(n)
            for net in (wires[n], wires[n] + "_c"):
                text.append(f"assign (weak1,weak0) {net}=v[{k}];")
    names = {}
    for _, n in bits:
        names.setdefault(n.partition("[")[0], []).append(wires[n])
    text.append("top g(" + ",".join(f".{k}({{{','.join(reversed(v))}}})" for k, v in names.items()) + ");")
    text.append("chip c(" + ",".join(".p_%d_%d(%s_c)" % (*dev.pads[p], wires[n]) for n, p in pins.items()) + ");")
    pair = [",".join(wires[n] + s for _, n in bits) for s in ("", "_c")]
    size = len(bits)
    text.append(f"wire [{size-1}:0] want={{{pair[0]}}}, got={{{pair[1]}}}; reg differ; integer b;")
    # A bit the source leaves undefined (x), such as an always @* block before its first event, may have any value.
    text.append(f"always @* begin differ=0; for(b=0;b<{size};b=b+1) if(want[b]!==1'bx && want[b]!==got[b]) differ=1; end")
    # The clock moves on every second step so that sequences go somewhere.
    text.append(f"""initial begin #1; for(i=0;i<{steps};i=i+1) begin
if(differ) begin bad=bad+1; if(bad<4) $display("step %0d want %b got %b",i,want,got); end
if(want!==old[{size-1}:0]) moved=moved+1; old=want;
k=(i%2)?{next((i for i, n in enumerate(driven) if n.startswith('clk')), 0)}:($urandom%{len(driven)}); v[k]=~v[k]; #1; end
$display("RESULT %0d %0d",bad,moved); $finish; end endmodule""")
    # Nets leave x at time 0, which Verilog counts as clock edges. Both sides ignore those.
    source = re.sub(r"(always @\((?:pos|neg)edge [^)]*\))", r"\1 if($time>0)", source)
    (folder / f"{name}_tb.v").write_text(source + "\n" + "\n".join(text))
    subprocess.run([TOOLS.iverilog, "-g2012", "-s", "tb", "-o", f"{name}.vvp", f"{name}_tb.v"],
                   cwd=folder, check=True, timeout=60)
    run = subprocess.run([TOOLS.vvp, "-n", f"{name}.vvp"], cwd=folder, check=True, timeout=60,
                         capture_output=True, text=True).stdout
    bad, moved = map(int, re.search(r"RESULT (\d+) (\d+)", run).groups())
    assert bad == 0 and moved > steps // 8, (name, dev.part, run[-600:])
    return steps


def disassemble(raw_file):
    run = subprocess.run([TOOLS.xc9500_dis, TOOLS.databases, raw_file], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return parse_dump(run.stdout)


def full_check(job):
    """Compile, cross-check both decoders, simulate. Returns a report row."""
    label, source, part, clocks = job
    with tempfile.TemporaryDirectory(prefix="pld ") as d:
        folder, pins = Path(d), pinout(source, part, clocks=clocks)
        report = compile_design(folder, source, part, pins)
        dev, raw = pld.Device(part), (folder / "build/design.jed").read_bytes()
        dumped = dump(dev, pld.read_jedec(raw)[0])
        by = "own decoder"
        if TOOLS.xc9500_dis:
            other = disassemble(folder / "build/design.jed")
            assert other == dumped, f"{label} {part}: decoders disagree"
            dumped, by = other, "Project Combine"
        steps = simulate(folder, "sim", source, dev, pins, dumped) if TOOLS.iverilog else 0
        return dict(design=label, part=part, macrocells=report["macrocells"], registers=report["registers"],
                    borrowed=report["borrowed_terms"], fuses=report["fuses"],
                    combinations=report["combinations"], decoder=by, steps=steps, sha256=report["sha256"])


class Format(unittest.TestCase):
    def test_every_fuse_has_one_meaning(self):
        for part in sorted({pld.Device(p).name: p for p in PARTS}.values()):
            dev = pld.Device(part)
            seen = [i for _, where, _ in dev.fields() for i in where]
            seen += [dev.literal(fb, mc, pt, im, p) for fb in range(dev.blocks) for mc in range(18)
                     for pt in range(5) for im in range(dev.inputs) for p in (0, 1)]
            if dev.old:
                seen += [dev.wire(fb, im, s, mc) for fb in range(dev.blocks) for im in range(36)
                         for s in range(dev.blocks) for mc in range(18)]
            self.assertEqual(len(seen), len(set(seen)))
            self.assertLess(max(seen), dev.count)
            self.assertEqual(dev.count, ({2: 18144, 4: 41472, 6: 69984, 8: 103680, 12: 186624, 16: 290304} if dev.old
                                         else {2: 23328, 4: 46656, 8: 93312, 16: 186624})[dev.blocks])

    def test_catalog(self):
        self.assertEqual(len(PARTS), len(set(PARTS)))
        self.assertEqual(Counter(pld.Device(p).family for p in PARTS), dict(XC9500XL=22, XC9500=19, XC9500XV=14))
        for part in PARTS:
            dev = pld.Device(part)
            self.assertEqual(len(set(dev.pads.values())), len(dev.pads))
            self.assertTrue({*dev.gclk, *dev.goe[:2], dev.gsr} <= set(dev.pads.values()))
        self.assertEqual(pld.Device("xc9572xl-10-vq44").part, "XC9572XL-10-VQ44")
        for bad in ("XC9572XL-VQ100", "XC9572XL-6-VQ44", "XC9572XL", "XC9572XV-10-VQ44", "XC9572-VQ44", "XC95180-HQ208"):
            with self.assertRaises(ValueError):
                pld.Device(bad)

    def test_jedec(self):
        dev = pld.Device("XC9536XL-VQ44")
        bits = [0] * dev.count
        for i in random.Random(3).sample(range(dev.count), 500):
            bits[i] = 1
        raw = pld.write_jedec(dev, bits)
        self.assertEqual(pld.read_jedec(raw), (bits, dev.part))
        stx, etx = raw.index(b"\x02"), raw.index(b"\x03")
        dos = raw[stx:etx + 1].replace(b"\n", b"\r\n")
        self.assertEqual(pld.read_jedec(dos + b"%04X" % (sum(dos) & 65535)), (bits, dev.part))
        broken = bytearray(raw)
        broken[raw.index(b"L0000432") + 12] ^= 1
        with self.assertRaisesRegex(ValueError, "transmission"):
            pld.read_jedec(bytes(broken))
        total = sum(broken[stx:etx + 1]) & 65535
        broken[etx + 1:] = b"%04X" % total
        with self.assertRaisesRegex(ValueError, "fuse checksum"):
            pld.read_jedec(bytes(broken))

    def test_done(self):
        """An XC9500XV image without DONE leaves every output off, so it must not pass."""
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        with tempfile.TemporaryDirectory() as d:
            part = "XC9536XV-VQ44"
            compile_design(Path(d), MIXED, part, pinout(MIXED, part))
            dev, bits = pld.Device(part), pld.read_jedec((Path(d) / "build/design.jed").read_bytes())[0]
            self.assertEqual(dev.side(0, 11, 6), 11 * 216 + 6 * 16 + 6)
            self.assertEqual(bits[dev.side(0, 11, 6)], 1)
            self.assertTrue(pld.decode(dev, bits)[0]["global", "DONE"])

    def test_undocumented_fuse(self):
        dev = pld.Device("XC9536XL-VQ44")
        bits = [0] * dev.count
        bits[dev.fuse(0, 0, 0, 7)] = 1
        with self.assertRaisesRegex(ValueError, "undocumented"):
            pld.decode(dev, bits)


class Corruption(unittest.TestCase):
    """verify() must notice a wrong fuse wherever the fuse can matter."""
    def test_xc9500(self):
        self.single_fuses("XC9536-VQ44")

    def test_xc9500xl(self):
        self.single_fuses("XC9536XL-VQ44")

    def test_xc9500xv(self):
        self.single_fuses("XC9536XV-VQ44")

    def single_fuses(self, part):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        for source in (MIXED, HARD)[:2 if TOOLS.iverilog else 1]:
            with tempfile.TemporaryDirectory() as d:
                folder, clocks = Path(d), ("clk",)
                pins = pinout(source, part, clocks=clocks)
                kept = {}
                original = pld.verify

                def spy(dev, bits, *rest):
                    kept.update(dev=dev, bits=bits, rest=rest)
                    return original(dev, bits, *rest)
                pld.verify = spy
                try:
                    compile_design(folder, source, part, pins)
                finally:
                    pld.verify = original
                dev, bits, rest = kept["dev"], kept["bits"], kept["rest"]
                config, products, wired = pld.decode(dev, bits)
                owner = {i: key for key, where, _ in dev.fields() for i in where}
                used = {k for k, v in products.items() if v and config["mc", k[0], k[1], f"PT[{k[2]}].ALLOC"] != "NONE"}
                for fb, im in wired:
                    if config["im", fb, im] == "UIM":
                        owner.update({dev.wire(fb, im, s, m): ("row", "wired") for s in range(dev.blocks)
                                      for m in range(18)})
                for key in used:
                    for im in range(dev.inputs):
                        for p in (False, True):
                            owner[dev.literal(*key, im, p)] = ("row", *key)
                # Speed, slew, blank-device pull-ups and the user code have no logic function.
                neutral = re.compile(r"HP$|SLEW|PULLUP|USERCODE")
                live = [i for i, k in owner.items() if bits[i] != (0 if k[0] == "row" else dev.erased)
                        and not neutral.search(str(k[-1]))]
                rows = [i for i, k in owner.items() if k[0] == "row" and not bits[i]]
                missed = []
                for i in live + random.Random(5).sample(rows, 150):
                    bits[i] ^= 1
                    try:
                        original(dev, bits, *rest)
                        missed.append(i)
                    except ValueError:
                        pass
                    bits[i] ^= 1
                # A term can reach its sum by another chain, or a literal can be redundant.
                # Accept that only when the separate simulation model agrees.
                self.assertLess(len(missed), 12)
                if source is MIXED:
                    self.assertEqual(missed, [])
                for n, i in enumerate(missed):
                    bits[i] ^= 1
                    simulate(folder, f"m{n}", source, dev, pins, dump(dev, bits))
                    bits[i] ^= 1
                self.assertGreater(len(live), 100)
                original(dev, bits, *rest)


class Rejection(unittest.TestCase):
    CASES = [
        ("latch", "module top(input a,b,output reg y); always @* if(a) y=b; endmodule", {}, "latch"),
        ("loop", "module top(input a,b,output y); assign y=~(y&a)^b; endmodule", {}, None),
        ("undriven", "module top(input a,b,output y); wire n; assign y=n^a; endmodule", {}, None),
        ("missing", "module top(input a,b,c,output y); assign y=a^b^c; endmodule", {}, "missing pin for c"),
        ("extra", "module top(input a,output y); assign y=a; endmodule", {}, "does not exist"),
        ("ground", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "4"}, "not an I/O"),
        ("jtag", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "P24"}, "not an I/O"),
        ("pin", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "P45"}, "no pin"),
        ("twice", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "2"}, "duplicate"),
        ("big", "module top(input a,b,output y); reg [47:0] r=0; always @(posedge a) r<={r[46:0],b^r[40]};"
                " assign y=r[47]; endmodule", {}, "macrocells"),
    ]

    def test_no_image(self):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")

        def run(job):
            part, (name, source, change, message) = job
            with tempfile.TemporaryDirectory() as d:
                folder = Path(d)
                (folder / "top.v").write_text(source)
                pins = {**dict(a="P2", b="P3", y="P5"), **change}
                (folder / "p.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
                proc = subprocess.run([sys.executable, str(ROOT / "scripts/open_pld.py"), "--yosys", TOOLS.yosys,
                                       "--device", part, "--top", "top", "--source", folder / "top.v",
                                       "--pcf", folder / "p.pcf", "--out", folder / "out"],
                                      capture_output=True, text=True, timeout=60)
                left = [f.name for f in folder.glob("out/*") if f.name != "yosys.log"]
                return f"{part} {name}", proc.returncode, proc.stderr, left, message
        with ThreadPoolExecutor(6) as pool:
            for name, code, error, left, message in pool.map(run, [(p, c) for p in ("XC9536XL-VQ44", "XC9536-VQ44", "XC9536XV-VQ44")
                                                                         for c in self.CASES]):
                with self.subTest(name):
                    self.assertEqual(code, 1)
                    self.assertEqual(left, [])
                    self.assertTrue(error.startswith(name.split("-")[0].replace("36", "00") + ": "), error)
                    if message:
                        self.assertIn(message, error)

    def test_existing_output(self):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "build").mkdir()
            with self.assertRaises(OSError):
                compile_design(Path(d), MIXED, "XC9536XL-VQ44", pinout(MIXED, "XC9536XL-VQ44"))


def reference(job):
    """One published ISE image with its source: read, simulate, rebuild and compare."""
    description, name = json.loads(Path(job).read_text()), Path(job).stem
    source = re.sub(r"\bmodule t\b", "module top", (Path(job).parent / description["design"]).read_text())
    raw = gzip.decompress(Path(job).with_suffix(".jed.gz").read_bytes())
    bits, part = pld.read_jedec(raw)
    dev = pld.Device(part)
    assert pld.encode(dev, *pld.decode(dev, bits)) == bits, "codec changes the ISE image"
    # FuseCraft numbers the balls of a CS package row by row.
    balls = sorted(dev.bond, key=lambda b: (b[0], int(b[1:])))
    pins = {k: f"P{v}" if f"P{v}" in dev.bond else balls[v - 1] for k, v in description["pins"].items()}
    for line in filter(None, description["ucf"]):
        m = re.fullmatch(r'NET "(\w+)" LOC = "(\w+)";', line)
        assert m and pins[m[1]] == m[2], f"constraint {line!r} disagrees with the pin list"
    row = dict(image=name, part=part, simulated="", compared="")
    with tempfile.TemporaryDirectory(prefix="ise ") as d:
        folder = Path(d)
        (folder / "ise.jed").write_bytes(raw)
        dumped = dump(dev, bits)
        if TOOLS.xc9500_dis:
            other = disassemble(folder / "ise.jed")
            assert other == dumped, "decoders disagree"
        # ISE's own image must behave like its source, or the model is wrong.
        row["simulated"] = simulate(folder, "ise", source, dev, pins, dumped, 4000)
        compile_design(folder, source, part, pins)
        ours = folder / "build/design.jed"
        simulate(folder, "ours", source, dev, pins, dump(dev, pld.read_jedec(ours.read_bytes())[0]), 4000)
        if TOOLS.jedcompare:
            # ISE drove the unused pads of these images, ours leaves them as inputs.
            skip = ["-i", ",".join(sorted(set(dev.pads) - set(pins.values())))] if "ground" in description["fit_options"] else []
            proofs = {"all inputs": [], "matched registers": ["--registers"],
                      "all inputs by cubes": ["--wide"], "reachable states": ["--sequential"],
                      "reachable states, equal unknowns": ["--sequential", "--match-unknown"]}
            for proof, option in proofs.items():
                try:
                    run = subprocess.run([TOOLS.jedcompare, *skip, *option, folder / "ise.jed", ours],
                                         capture_output=True, text=True, timeout=45)
                except subprocess.TimeoutExpired:
                    row["compared"] = "not decided: timeout"
                    continue
                assert "differ" not in (run.stdout + run.stderr).lower(), run.stdout + run.stderr
                if run.returncode == 0:
                    row["compared"] = f"equivalent ({proof})"
                    break
                row["compared"] = "not decided: " + (run.stdout + run.stderr).strip().rpartition("inconclusive: ")[2][-120:]
            assert row["compared"].startswith("equivalent"), row["compared"]
    return row


def ise(folder):
    """Rebuild published ISE designs on the same pins; FuseCraft must find them equal."""
    for name in ("and_", "or_", "led_", "frequency_"):
        source = (folder / f"{name}.v").read_text().replace(f"module {name}", "module top")
        raw = (folder / f"{name}.jed").read_bytes()
        bits, note = pld.read_jedec(raw)
        dev = pld.Device(note)
        assert pld.encode(dev, *pld.decode(dev, bits)) == bits, name
        where = {pad: pin for pin, pad in dev.pads.items()}
        pins = {n: where[int(fb) - 1, int(mc) - 1] for n, fb, mc in
                re.findall(r'NET "(\w+)"\s+LOC = "FB(\d+)_(\d+)"', (folder / f"{name}.ucf").read_text())}
        with tempfile.TemporaryDirectory() as d:
            compile_design(Path(d), source, note, pins)
            command = [TOOLS.jedcompare] + (["--sequential"] if name == "frequency_" else [])
            run = subprocess.run(command + [folder / f"{name}.jed", Path(d) / "build/design.jed"],
                                 capture_output=True, text=True, timeout=60)
        print(f"ISE {name} {note}: exit {run.returncode}: {(run.stdout + run.stderr).strip()[-300:]}")
        assert run.returncode == 0


def main():
    parser = argparse.ArgumentParser()
    for name in vars(TOOLS):
        parser.add_argument("--" + name.replace("_", "-"))
    parser.add_argument("--only", default="", help="unittest names, sweep or reference, separated by commas")
    parser.add_argument("--shard", default="1/1", help="K/N: every Nth image of the sweep and the references")
    parser.add_argument("--jobs", type=int, default=8)
    args = vars(parser.parse_args())
    size = args.pop("jobs")
    only, (shard, shards) = set(filter(None, args.pop("only").split(","))), map(int, args.pop("shard").split("/"))
    vars(TOOLS).update(args)
    names = sorted(only - {"sweep", "reference"})
    if names or not only:
        if not unittest.main(argv=[sys.argv[0], *names], exit=False).result.wasSuccessful():
            sys.exit(1)
    if not TOOLS.yosys or only and not only & {"sweep", "reference"}:
        return
    jobs = [("mixed", MIXED, p, ("clk",)) for p in PARTS]
    jobs += [("every pad", every_pad(len(pld.Device(p).pads)), p, ("clk",)) for p in PARTS]
    jobs += [("hard", HARD, p, c) for p in ("XC9536XL-PC44", "XC9572XL-TQ100", "XC95144XL-TQ144", "XC95288XL-BG256")
             for c in (("clk",), ("clk", "ck2"))]
    jobs += [("hard", HARD, p, c) for p in ("XC9536-PC44", "XC9572-TQ100", "XC95216-PQ160", "XC95288-HQ208",
                                            "XC9536XV-CS48", "XC95288XV-FG256") for c in (("clk",), ("clk", "ck2"))]
    jobs += [("globals", GLOBALS, p, ("clk", "ck2", "ck3")) for p in PARTS]
    jobs += [(n, s, p, ()) for n, s in (("float", FLOAT), ("shared", SHARED), ("held", HELD))
             for p in ("XC9536XL-VQ44", "XC95144XL-TQ100", "XC9536XV-VQ44", "XC9572XV-TQ100", "XC9572-PC84", "XC95288-HQ208")]
    jobs += [("chain", CHAIN, p, ("clk",)) for p in ("XC9536XL-VQ44", "XC9536-VQ44", "XC9536XV-VQ44")]
    jobs += [("wide", wide(w), p, ("clk",)) for w, p in
             ((16, "XC9572XL-VQ64"), (40, "XC95144XL-TQ100"), (64, "XC95288XL-PQ208"), (16, "XC9572-PC84"), (40, "XC95108-PQ100"),
              (40, "XC95144-PQ160"), (64, "XC95288-BG352"), (40, "XC95144XV-TQ100"))]
    jobs += [("full", full(w), p, ("clk",)) for w, p in
             ((36, "XC9536XL-PC44"), (70, "XC9572XL-VQ44"), (140, "XC95144XL-CS144"), (280, "XC95288XL-TQ144"),
              (36, "XC9536-VQ44"), (70, "XC9572-PC44"), (106, "XC95108-PC84"), (140, "XC95144-TQ100"), (210, "XC95216-HQ208"),
              (280, "XC95288-HQ208"), (280, "XC95288XV-TQ144"))]
    jobs += [("dense", dense(n, w), p, ("clk",)) for n, w, p in ((2, 14, "XC9536XL-VQ44"), (4, 15, "XC9572XL-VQ44"))]
    jobs = jobs[shard - 1::shards] if not only or "sweep" in only else []
    with Pool(size, initializer=share, initargs=(vars(TOOLS),)) as pool:
        waiting = [pool.apply_async(attempt, (job,)) for job in jobs]
        files = sorted(Path(TOOLS.reference).glob("xc95*/*.json")) if TOOLS.reference and TOOLS.iverilog else []
        files = files[shard - 1::shards] if not only or "reference" in only else []
        images = [pool.apply_async(attempt_reference, (f,)) for f in files]
        rows, images = [w.get() for w in waiting], [w.get() for w in images]
    failed = [r for r in rows if isinstance(r, str)]
    good = [r for r in rows if isinstance(r, dict)]
    print("\n".join(failed))
    print(f"{len(good)}/{len(jobs)} images verified, {sum(r['combinations'] for r in good)} combinations, "
          f"{sum(r['steps'] for r in good)} simulation steps")
    if TOOLS.csv and good and not failed:
        with open(TOOLS.csv, "w", newline="") as stream:
            out = csv.DictWriter(stream, good[0], lineterminator="\n")
            out.writeheader()
            out.writerows(good)
    for r in images:
        print(r if isinstance(r, str) else "ISE {image} {part}: simulated {simulated}, {compared}".format(**r))
    failed += [r for r in images if isinstance(r, str)]
    if TOOLS.ise and TOOLS.jedcompare and shard == 1 and (not only or "reference" in only):
        ise(Path(TOOLS.ise))
    sys.exit(bool(failed))


def share(values):
    vars(TOOLS).update(values)


def attempt_reference(job):
    try:
        return reference(job)
    except Exception as exc:
        return f"FAIL ISE {Path(job).stem}: {type(exc).__name__}: {str(exc)[-500:]}"


def attempt(job):
    try:
        return full_check(job)
    except Exception as exc:
        return f"FAIL {job[0]} {job[2]}: {type(exc).__name__}: {str(exc)[-500:]}"


if __name__ == "__main__":
    main()
