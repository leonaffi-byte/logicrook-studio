"""XPLA3 images: codec, corruption, rejection, package sweep and simulation.

  python test_open_xpla.py --yosys EXE [--iverilog EXE --vvp EXE]
      [--xpla3-dis EXE --database xpla3.zstd] [--ise DIR --ghdl EXE] [--csv FILE] [--only REGEX]

--xpla3-dis is the Project Combine disassembler. With it the simulation model
is built from its text, so open_xpla.py's own decoder is not trusted.
--ise holds published images written by Xilinx ISE, see results/open-xpla/README.md.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from multiprocessing import Pool
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests/nextpnr")]
import open_xpla as xpla
from test_open_pld import HARD, HELD, MIXED, SHARED, full, wide

TOOLS = argparse.Namespace(yosys=None, iverilog=None, vvp=None, xpla3_dis=None, database=None,
                           ise=None, ghdl=None, csv=None, only="")
PARTS = [r["part"] for r in csv.DictReader((ROOT / "lib/open_xpla.tsv").open(), delimiter="\t")]
# Latches, enable with set and reset, registers that start at 1 with both controls, shared enables.
STORE = """module top(input clk,ck2,g,r,s,e,f,input [5:0] d,output reg [5:0] l,output reg m,output reg [5:0] q,
  output reg u,output reg v,output reg w);
initial begin l=0; m=1; q=6'h2a; u=1; v=0; w=1; end
always @* if(g&f) l=d;
always @* if(r) m=1; else if(~g) m=d[1]^d[2];
always @(posedge clk) if(e&f) q<=d; else if(e&g) q<=q+1;
wire set=s&~r;
always @(posedge clk or posedge r or posedge set) if(r) u<=0; else if(set) u<=1; else if(e) u<=d[0]^d[3];
always @(negedge ck2 or posedge s) if(s) v<=1; else if(e|f) v<=d[4];
always @(posedge (ck2&f)) if(e) w<=~w;
endmodule"""

# Pins that float through a case, a nested choice, a default or half of a word, and an output that repeats a pin.
FLOAT = """module top(input [1:0] s,input a,b,e,inout [1:0] io,output reg c,output n,output w,output t,output seen,
  output reg [1:0] p);
always @* case(s) 0:c=a; 1:c=b; 2:c=a^b; default:c=1'bz; endcase
assign n=s[0]?b:(s[1]?a:1'bz), w=s[0]?(e?b:1'bz):(s[1]?a:1'bz), t=s[0]?(s[1]?a:1'bz):1'bz;
assign io=e?{a,1'bz}:(s[0]?2'b01:2'bzz), seen=io[0];
always @* begin p=2'bzz; if(e) case(s) 0:p={a,b}; 1:p[1]=b; endcase end
endmodule"""

def every_pad(ios):
    """Each pad is used: clock pins and half of the I/O as inputs, the rest as outputs."""
    n, m = ios // 2 + 3, ios - ios // 2
    return f"""module top(input clk,input [{n-1}:0] i,output [{m-1}:0] o); reg [{m-1}:0] r=0;
genvar g; generate for(g=0;g<{m};g=g+1) begin
always @(posedge clk) r[g]<=i[g%{n}]^(i[(g+1)%{n}]&r[(g+3)%{m}]);
if(g%2) assign o[g]=r[g]; else assign o[g]=r[g]^i[(g+2)%{n}]; end endgenerate endmodule"""


def ports(source, top="top"):
    """(direction, name) of every bit, from an ANSI header."""
    result, way, size = [], None, None
    header = re.search(rf"module\s+\\?{top}\s*\((.*?)\);", source, re.S)[1]
    for item in header.split(","):
        m = re.fullmatch(r"\s*(?:(input|output|inout)\s*(?:reg|wire)?\s*(\[(\d+):0\])?\s*)?(\w+)\s*", item)
        if m[1]:
            way, size = m[1], m[3]
        result += [(way, m[4])] if size is None else [(way, f"{m[4]}[{i}]") for i in range(int(size) + 1)]
    return result


def pinout(source, part, seed=1, clocks=("clk",)):
    """Random pins. Outputs avoid the four input-only clock pins."""
    dev = xpla.Device(part)
    free = sorted(dev.pads)
    random.Random(f"{part}{seed}").shuffle(free)
    gclk = [p for p in free if dev.pads[p][0] == "GCLK"]
    pins = dict(zip(clocks, gclk))
    free = [p for p in free if p not in pins.values()]
    for want_output in (True, False):
        for way, name in ports(source):
            if name not in pins and (way != "input") == want_output:
                pins[name] = next(p for p in free if not want_output or dev.pads[p][0] != "GCLK")
                free.remove(pins[name])
    return pins


def compile_design(folder, source, part, pins, name="build", top="top"):
    (folder / f"{name}.v").write_text(source)
    (folder / f"{name}.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
    args = argparse.Namespace(device=part, pcf=folder / f"{name}.pcf", source=[folder / f"{name}.v"],
                              out=folder / name, top=top, yosys=TOOLS.yosys)
    return xpla.build(args)


def dump(dev, bits):
    """open_xpla's decoder, in the form `parse_dump` gives for the upstream disassembler."""
    config, products, sums = xpla.decode(dev, bits)
    fields = {k if k[0] != "im" else ("fb", k[1], f"IM[{k[2]}].MUX"): v for k, v in config.items()}
    return fields, {k: v for k, v in products.items() if v}, {k: v for k, v in sums.items() if v}


def parse_dump(text):
    fields, products, sums = {}, {}, {}
    for line in text.splitlines():
        head, _, tail = line.partition(":")
        head = head.split()
        at = tuple(map(int, head[1:]))
        if head[0] == "PT":
            products[at] = {(40 + int(x[3:]), False) if x.startswith("FBN") else (int(x.lstrip("!")), x[0] != "!")
                            for x in tail.split()}
        elif head[0] == "ST":
            sums[at] = set(map(int, tail.split()))
        elif head[0] in ("GLOBAL", "FB", "MC"):
            for item in tail.split():
                name, _, value = item.partition("=")
                value = re.sub(r"C0B(\d+)MC(\d+)", r"\1_\2", value)
                if name == "LUT":
                    value = value[::-1]
                elif value in ("0", "1"):
                    value = value == "1"
                fields[(head[0].lower(), *at, name)] = value
    return fields, products, sums


def model(fields, products, sums, dev):
    """Verilog of the whole device, written from the structure document's equations."""
    pads = ["p_%s_%s" % p for p in sorted(dev.pads.values(), key=str)]
    out = ["module chip(" + ",".join("inout " + p for p in pads) + ");", "wire [3:0] uct;"]
    blocks = range(dev.blocks)
    for fb in blocks:
        out.append(f"wire [47:0] pt_{fb}; wire [7:0] lct_{fb}; wire [15:0] lut_{fb},mz_{fb},iz_{fb},pad_{fb};"
                   f"reg [15:0] q_{fb}=0;")
    for i in range(4):
        found = {v for k, v in fields.items() if k[0] == "global" and k[1].endswith(f".UCT{i}")}
        assert len(found) == 1
        m = re.fullmatch(r"FB(\d+)_LCT(\d)", *found)
        out.append(f"assign uct[{i}]=" + (f"lct_{m[1]}[{m[2]}];" if m else "0;"))
    for fb in blocks:
        def source(im):
            if im >= 40:
                return f"pt_{fb}[{im}]"
            name = fields["fb", fb, f"IM[{im}].MUX"]
            if name in ("VCC", "GND"):
                return "1'b1" if name == "VCC" else "1'b0"
            if name.startswith("GCLK"):
                assert fields["global", f"FB_COL[{fb // (2 * dev.rows)}].ZIA_{name}_ENABLE"]
                return f"p_GCLK_{name[4:]}"
            kind, a, b = name.split("_")
            return f"{'mz' if kind == 'MC' else 'iz'}_{a}[{b}]"
        for pt in range(48):
            row = sorted(products.get((fb, pt), ()))
            out.append(f"assign pt_{fb}[{pt}]=&{{1'b1" + "".join(("," if p else ",~") + source(i) for i, p in row) + "};")
        for i in range(8):
            out.append(f"assign lct_{fb}[{i}]=pt_{fb}[{i}]^1'b{int(fields['fb', fb, f'LCT{i}_INV'])};")
        clocks = fields["fb", fb, "FCLK_MUX"].split("_") if fields["fb", fb, "FCLK_MUX"] != "NONE" else ["NONE"] * 2
        for mc in range(16):
            c = lambda n: fields["mc", fb, mc, n]

            def pick(kind):
                name = c(kind + "_MUX")
                if name in ("GND", "PULLUP", "VCC"):
                    return "1'b1" if name == "VCC" else "1'b0"
                if name == "PT":
                    return f"pt_{fb}[{9 + 2 * mc}]"
                if name.startswith("FCLK"):
                    net = clocks[int(name[4])]
                    return "1'b0" if net == "NONE" else f"p_GCLK_{net[4:]}"
                return f"lct_{fb}[{name[3]}]" if name.startswith("LCT") else f"uct[{name[3]}]"
            total = "|".join(["1'b0"] + [f"pt_{fb}[{p}]" for p in sorted(sums.get((fb, mc), ()))])
            u, lut = f"{fb}[{mc}]", c("LUT")
            # LUT text is in index order, a Verilog literal is not.
            out.append(f"wire [3:0] t_{fb}_{mc}=4'b{lut[::-1]};"
                       f"assign lut_{u}=t_{fb}_{mc}[{{pt_{fb}[{8 + 2 * mc}],({total})}}];")
            out.append(f"assign mz_{u}={'q' if c('MC_ZIA_MUX') == 'REG' else 'lut'}_{u};")
            io = mc in dev.io_mcs
            if io:
                bonded = (fb, mc) in dev.pads.values()
                out.append(f"assign pad_{u}=" + (f"p_{fb}_{mc};" if bonded else "1'b0;"))
                out.append(f"assign iz_{u}={'q' if c('IOB_ZIA_MUX') == 'REG' else 'pad'}_{u};")
                if bonded and c("OE_MUX") not in ("GND", "PULLUP"):
                    out.append(f"assign p_{fb}_{mc}=({pick('OE')})?"
                               f"{'q' if c('MC_IOB_MUX') == 'REG' else 'lut'}_{u}:1'bz;")
            data = f"lut_{u}"
            if c("REG_D_SHIFT"):
                data = f"q_{fb}[{(mc + (1 if c('REG_D_SHIFT_DIR') == 'DOWN' else -1)) % 16}]"
            elif c("REG_D_IREG"):
                data = f"pad_{u}"
            mode, v = c("REG_MODE"), f"{fb}_{mc}"
            out.append(f"wire k_{v}={pick('CLK')}^1'b{int(c('CLK_INV'))},r_{v}={pick('RST')},"
                       # Set acts by level, also when reset lets go first.
                       f"s_{v}={pick('SET')}&~r_{v};")
            if mode == "LATCH":
                out.append(f"always @* if(r_{v}) q_{u}=0; else if(s_{v}) q_{u}=1; else if(k_{v}) q_{u}={data};")
            else:
                gate = f"if({pick('CE')}) " if mode == "DFFCE" else ""
                out.append(f"always @(posedge k_{v} or posedge r_{v} or posedge s_{v}) if($time>0) if(r_{v}) q_{u}<=0;"
                           f"else if(s_{v}) q_{u}<=1; else {gate}q_{u}<={data}{f'^q_{u}' if mode == 'TFF' else ''};")
    return "\n".join(out + ["endmodule"])


def simulate(folder, name, source, dev, pins, dumped, steps=12000, top="top", clock="clk", settle=0,
             stimulus=None, chip=None):
    """Drive the source and the decoded chip together, one random input edge at a time.

    `chip` makes the Verilog model of the device; test_open_xc2c.py gives its own.

    `settle` input steps pass before outputs are compared. `stimulus` replaces the
    random edges: Verilog that sets v[..], with {port} standing for a port's bits.
    """
    bits = ports(source, top)
    wires = {n: "g_" + re.sub(r"\W", "_", n).rstrip("_") for _, n in bits}
    driven = [n for w, n in bits if w != "output"]
    text = [(chip or model)(*dumped, dev), "module tb; integer i,k,n,bad=0,moved=0; reg [255:0] v=0,old=0;"]
    for way, n in bits:
        text.append(f"wire {wires[n]},{wires[n]}_c;")
        if way != "output":
            k = driven.index(n)
            for net in (wires[n], wires[n] + "_c"):
                text.append(f"assign (weak1,weak0) {net}=v[{k}];")
    names = {}
    for _, n in bits:
        names.setdefault(n.partition("[")[0], []).append(wires[n])
    text.append(f"{top} g(" + ",".join(f".{k}({{{','.join(reversed(v))}}})" for k, v in names.items()) + ");")
    text.append("chip c(" + ",".join(f".p_{'_'.join(map(str, dev.pads[p]))}({wires[n]}_c)" for n, p in pins.items()) + ");")
    pair = [",".join(wires[n] + s for _, n in bits) for s in ("", "_c")]
    size = len(bits)
    text.append(f"wire [{size-1}:0] want={{{pair[0]}}}, got={{{pair[1]}}}; reg differ; integer b;")
    # Outputs that were compared at both levels, and outputs the source never defined.
    outputs = "".join(str(int(way != "input")) for way, _ in bits)
    text.append(f"reg [{size-1}:0] low=0,high=0,out={size}'b{outputs}; integer both=0,never=0;")
    # A bit the source leaves undefined (x) may have any value on the chip.
    text.append(f"always @* begin differ=0; if(want!==got) for(b=0;b<{size};b=b+1) if(want[b]!==1'bx && want[b]!==got[b]) differ=1; end")
    # The clock moves on every second step so that sequences go somewhere.
    move = stimulus or f"k=(i%2)?{driven.index(clock) if clock in driven else 0}:($urandom%{len(driven)}); v[k]=~v[k];"
    for port in {n.partition("[")[0] for n in driven} if stimulus else ():
        at = [k for k, n in enumerate(driven) if n.partition("[")[0] == port]
        move = move.replace("{" + port + "}", f"v[{at[-1]}:{at[0]}]")
    text.append(f"""initial begin #1; for(i=0;i<{steps};i=i+1) begin
if((want&out)!==(old&out) || i<{settle+2}) for(n=0;n<{size};n=n+1) if(out[n]) begin
low[n]=low[n]|(want[n]===0)|(want[n]===1'bz); high[n]=high[n]|(want[n]===1); end
if(i>={settle} && differ) begin bad=bad+1; if(bad<4) $display("step %0d want %b got %b",i,want,got); end
if(want!==old[{size-1}:0]) moved=moved+1; old=want;
{move} #1; end
for(n=0;n<{size};n=n+1) begin if(low[n]&high[n]) both=both+1; if(out[n]&(~low[n]&~high[n]|want[n]===1'bx)) never=never+1; end
$display("RESULT %0d %0d %0d %0d",bad,moved,both,never); $finish; end endmodule""")
    # Nets leave x at time 0, which Verilog counts as clock edges. Both sides ignore those.
    source = re.sub(r"(always @\((?:pos|neg)edge (?:[^()]|\([^()]*\))*\))", r"\1 if($time>0)", source)
    (folder / f"{name}_tb.v").write_text(source + "\n" + "\n".join(text))
    subprocess.run([TOOLS.iverilog, "-g2012", "-s", "tb", "-o", f"{name}.vvp", f"{name}_tb.v"],
                   cwd=folder, check=True, timeout=60)
    run = subprocess.run([TOOLS.vvp, "-n", f"{name}.vvp"], cwd=folder, check=True, timeout=100,
                         capture_output=True, text=True).stdout
    bad, moved, simulate.toggled, never = map(int, re.search(r"RESULT (\d+) (\d+) (\d+) (\d+)", run).groups())
    assert bad == 0 and moved > steps // 8, (name, dev.part, run[-700:])
    assert never == 0, f"{name} {dev.part}: the source leaves {never} outputs undefined, so they were not compared"
    return steps


def disassemble(raw_file):
    run = subprocess.run([TOOLS.xpla3_dis, TOOLS.database, raw_file], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return parse_dump(run.stdout)


def read_image(dev, file):
    """Decoded settings, from both decoders when the upstream one is given."""
    dumped, by = dump(dev, xpla.read_jedec(file.read_bytes())[0]), "own decoder"
    if TOOLS.xpla3_dis:
        # Published files lost their CR LF line ends in git; upstream insists on the original checksum.
        raw = file.read_bytes().replace(b"\r\n", b"\n")
        if b"VERSION" in raw:
            raw = raw.replace(b"\n", b"\r\n")
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "image.jed").write_bytes(raw)
            other = disassemble(Path(d) / "image.jed")
        assert other == dumped, f"{file.name} {dev.part}: decoders disagree"
        dumped, by = other, "Project Combine"
    return dumped, by


def full_check(job):
    """Compile, cross-check both decoders, simulate. Returns a report row."""
    label, source, part, clocks = job
    with tempfile.TemporaryDirectory(prefix="xpla ") as d:
        folder = Path(d)
        for seed in range(1, 31):
            pins = pinout(source, part, seed, clocks=clocks)
            try:
                report = compile_design(folder, source, part, pins)
                break
            except ValueError as exc:
                # A small part has few output enable terms in a block, so not every random pinout is possible.
                if label != "float" or seed == 30 or "shared resources" not in str(exc):
                    raise
                shutil.rmtree(folder / "build")
        dev = xpla.Device(part)
        dumped, by = read_image(dev, folder / "build/design.jed")
        steps = 0
        if TOOLS.iverilog:
            # A latch in the source is only evaluated after its inputs first move.
            steps = simulate(folder, "sim", source, dev, pins, dumped, 12000 if dev.blocks < 20 else 4000,
                             settle=100 if label == "store" else 0)
        return dict(design=label, part=part, macrocells=report["macrocells"], registers=report["registers"],
                    product_terms=report["product_terms"], fuses=report["fuses"],
                    combinations=report["combinations"], decoder=by, steps=steps, sha256=report["sha256"])


class Format(unittest.TestCase):
    def test_every_fuse_has_one_meaning(self):
        sizes = {"XCR3032XL-VQ44": 11529, "XCR3064XL-VQ44": 24481, "XCR3128XL-VQ100": 52009,
                 "XCR3256XL-TQ144": 115869, "XCR3384XL-TQ144": 189969, "XCR3512XL-PQ208": 278721}
        for part, size in sizes.items():
            dev = xpla.Device(part)
            seen = [i for _, where, _ in dev.fields() for i in where]
            for fb in range(dev.blocks):
                for pt in range(48):
                    seen += [dev.literal(fb, pt, im, p) for im in range(40) for p in (True, False)]
                    seen += [dev.literal(fb, pt, 40 + k, False) for k in range(8)]
                    seen += [dev.member(fb, mc, pt) for mc in range(16)]
            self.assertEqual(sorted(seen), list(range(size)))
            self.assertEqual(dev.count, size)

    def test_catalog(self):
        self.assertEqual(len(PARTS), 22)
        for part in PARTS:
            dev = xpla.Device(part)
            self.assertEqual(len(set(dev.pads.values())), len(dev.pads))
            self.assertEqual({use for use in dev.bond.values()} >= {"TCK", "TMS", "TDI", "TDO"}, True)
        for name in ("xcr3064xl-10-vq44", "XCR3064XL-10VQ44C", "XCR3064XL-10VQ44I"):
            self.assertEqual(xpla.Device(name).part, "XCR3064XL-10-VQ44")
        for bad in ("XCR3064XL-TQ144", "XCR3064XL-5-VQ44", "XCR3064XL", "XCR3064-VQ44", "XC2C64A-VQ44"):
            with self.assertRaises(ValueError):
                xpla.Device(bad)

    def test_jedec(self):
        dev = xpla.Device("XCR3032XL-VQ44")
        rng = random.Random(3)
        bits = [rng.randrange(2) for _ in range(dev.count)]
        raw = xpla.write_jedec(dev, bits)
        self.assertEqual(xpla.read_jedec(raw), (bits, dev.part))
        broken = bytearray(raw)
        broken[raw.index(b"L000040") + 9] ^= 1
        with self.assertRaisesRegex(ValueError, "transmission"):
            xpla.read_jedec(bytes(broken))

    def test_codec(self):
        """Random legal settings survive encoding, and an undefined value is refused."""
        dev, rng = xpla.Device("XCR3128XL-VQ100"), random.Random(4)
        config = {}
        for key, where, item in dev.fields():
            config[key] = (rng.choice(sorted(item["values"])) if "values" in item else rng.random() < .5
                           if len(where) == 1 else "".join(rng.choice("01") for _ in where))
        products = {(fb, pt): {(rng.randrange(40), rng.random() < .5), (40 + rng.randrange(8), False)}
                    for fb in range(dev.blocks) for pt in range(48)}
        sums = {(fb, mc): set(rng.sample(range(48), 5)) for fb in range(dev.blocks) for mc in range(16)}
        bits = xpla.encode(dev, config, products, sums)
        self.assertEqual(xpla.decode(dev, bits), (config, products, sums))
        bits[:dev.width] = [0] * dev.width
        with self.assertRaisesRegex(ValueError, "undefined value"):
            xpla.decode(dev, bits)


class Corruption(unittest.TestCase):
    """verify() must notice a wrong fuse wherever the fuse can matter."""
    def test_single_fuses(self):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        for source in (MIXED, STORE)[:2 if TOOLS.iverilog else 1]:
            with tempfile.TemporaryDirectory() as d:
                folder, part = Path(d), "XCR3032XL-VQ44"
                pins, kept, original = pinout(source, part), {}, xpla.verify

                def spy(dev, bits, *rest):
                    kept.update(dev=dev, bits=bits, rest=rest)
                    return original(dev, bits, *rest)
                xpla.verify = spy
                try:
                    compile_design(folder, source, part, pins)
                finally:
                    xpla.verify = original
                dev, bits, rest = kept["dev"], kept["bits"], kept["rest"]
                config, products, sums = xpla.decode(dev, bits)
                # Fuses that say something: connected literals and sums, and settings ISE would not leave blank.
                live = [dev.literal(*at, *x) for at, row in products.items() for x in row]
                live += [dev.member(*at, pt) for at, row in sums.items() for pt in row]
                live += [i for key, where, _ in dev.fields() if config[key] != xpla.blank(key) for i in where]
                rows = [dev.literal(*at, im, p) for at, row in products.items() if row
                        for im in range(40) for p in (True, False) if bits[dev.literal(*at, im, p)]
                        # A true literal on an unused input is "and 1".
                        and not (p and config["im", at[0], im] == "VCC")]
                # An empty fast product is 1, so these two table entries are never read.
                idle = {where[k] for key, where, _ in dev.fields() for k in (0, 1)
                        if key[-1] == "LUT" and not products[key[1], 8 + 2 * key[2]]}
                live = [i for i in live if i not in idle]
                missed = []
                for i in live + random.Random(5).sample(rows, 200):
                    bits[i] ^= 1
                    try:
                        original(dev, bits, *rest)
                        missed.append(i)
                    except ValueError:
                        pass
                    bits[i] ^= 1
                print(f"{len(live) + 200} single fuses, {len(missed)} accepted")
                self.assertGreater(len(live), 150)
                self.assertLess(len(missed), 12)
                # Accept only fuses that the separate simulation model finds harmless.
                for n, i in enumerate(missed if TOOLS.iverilog else ()):
                    bits[i] ^= 1
                    simulate(folder, f"m{n}", source, dev, pins, dump(dev, bits), settle=100)
                    bits[i] ^= 1
                original(dev, bits, *rest)


class Hierarchy(unittest.TestCase):
    def test_submodule(self):
        """Yosys leaves a marker cell for each flattened module, which is not logic."""
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        source = """module bit1(input clk,d,output reg q); initial q=0; always @(posedge clk) q<=~d; endmodule
module top(input clk,a,output y); wire n; bit1 u(clk,a,n); bit1 v(clk,n,y); endmodule"""
        with tempfile.TemporaryDirectory() as d:
            report = compile_design(Path(d), source, "XCR3032XL-VQ44", pinout(source, "XCR3032XL-VQ44"))
        self.assertEqual((report["macrocells"], report["registers"]), (2, 2))


class Rejection(unittest.TestCase):
    CASES = [
        ("loop", "module top(input a,b,output y); assign y=~(y&a)^b; endmodule", {}, None),
        ("undriven", "module top(input a,b,output y); wire n; assign y=n^a; endmodule", {}, None),
        ("tied", "module top(input a,b,output y); assign y=1'b1; bufif1(y,a,b); endmodule", {}, "constant"),
        ("missing", "module top(input a,b,c,output y); assign y=a^b^c; endmodule", {}, "missing pin for c"),
        ("extra", "module top(input a,output y); assign y=a; endmodule", {}, "does not exist"),
        ("clock", "module top(input a,b,output y); assign y=a^b; endmodule", {"y": "P40"}, "input-only"),
        ("ground", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "4"}, "not an I/O"),
        ("jtag", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "P1"}, "is TDI"),
        ("pin", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "P45"}, "no pin"),
        ("twice", "module top(input a,b,output y); assign y=a^b; endmodule", {"b": "2"}, "duplicate"),
        ("big", "module top(input a,b,output y); reg [47:0] r=0; always @(posedge a) r<={r[46:0],b^r[40]};"
                " assign y=r[47]; endmodule", {}, "macrocells"),
    ]

    def test_no_image(self):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")

        def run(case):
            name, source, change, message = case
            with tempfile.TemporaryDirectory() as d:
                folder = Path(d)
                (folder / "top.v").write_text(source)
                pins = {**dict(a="P2", b="P3", y="P5"), **change}
                (folder / "p.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
                proc = subprocess.run([sys.executable, str(ROOT / "scripts/open_xpla.py"), "--yosys", TOOLS.yosys,
                                       "--device", "XCR3032XL-VQ44", "--top", "top", "--source", folder / "top.v",
                                       "--pcf", folder / "p.pcf", "--out", folder / "out"],
                                      capture_output=True, text=True, timeout=60)
                left = [f.name for f in folder.glob("out/*") if f.name != "yosys.log"]
                return name, proc.returncode, proc.stderr, left, message
        with ThreadPoolExecutor(6) as pool:
            for name, code, error, left, message in pool.map(run, self.CASES):
                with self.subTest(name):
                    self.assertEqual((code, left), (1, []), error)
                    self.assertTrue(error.startswith("XPLA3: "), error)
                    if message:
                        self.assertIn(message, error)


BUS = """case(i%8)
0: begin {d_adr}=1; {d_n_rd}=1; {d_n_wr}=1; {d_a}=($urandom%8)?0:$urandom; k=$urandom;
  {d_da}=(k[3])?((k[2:0]==0)?8'h1f:(k[2:0]==1)?8'h1e:(k[2:0]==2)?8'h20:(k[2:0]==3)?8'h21:(k[2:0]==4)?8'h22:
    (k[2:0]==5)?8'h23:k[2:0]-6):$urandom; EXTRA end
1: begin {d_adr}=0; {e_n_init}=($urandom%64)!=0; end
2: begin {d_da}=$urandom; {c_pa}=$urandom; {c_pb}=$urandom; {e_n_is}=$urandom; {d_n_irp}=$urandom; end
3: if($urandom%2) begin {d_n_wr}=0; end else begin {d_n_rd}=0; end
4: {d_cclk}=~{d_cclk};
5: begin {c_pa}=$urandom; {c_pb}=$urandom; {d_da}=$urandom; end
6: begin {d_n_wr}=1; {d_n_rd}=1; end
7: {d_cclk}=~{d_cclk}; endcase"""


def ise_check(file):
    """An ISE image and our image of the same design, both against the design's own VHDL."""
    vhdl = file.with_suffix(".vhd").read_text(errors="replace")
    top = re.search(r"\barchitecture\s+\w+\s+of\s+(io_expander)\s+is", vhdl)[1]
    lock = file.with_suffix(".lock.ucf")
    ucf = (lock if lock.exists() and "LOC" in lock.read_text() else file.with_suffix(".ucf")).read_text()
    raw = file.read_bytes()
    bits, note = xpla.read_jedec(raw)
    dev = xpla.Device(note)
    assert xpla.encode(dev, *xpla.decode(dev, bits)) == bits, "the image does not survive decoding and encoding"
    with tempfile.TemporaryDirectory(prefix="xpla ") as d:
        folder = Path(d)
        (folder / "top.vhd").write_text(vhdl)
        elaborate = lambda name: subprocess.run(
            [TOOLS.ghdl, "--synth", "--std=08", "-fsynopsys", "-frelaxed", "--latches", "--out=verilog", name, "-e", top],
            cwd=folder, check=True, timeout=60, capture_output=True, text=True).stdout
        source = elaborate("top.vhd")
        low = {n.lower(): int(b) for n, b in re.findall(r"(\w+)\s*:\s*\w+\s+std_logic_vector\(\d+ downto (\d+)\)", vhdl)}
        pins = {}
        for net, index, pin in re.findall(r'^\s*NET "(\w+)(?:<(\d+)>)?"\s+LOC\s*=\s*"(?:S:PIN|P)(\d+)"', ucf, re.M | re.I):
            pins[net + (f"[{int(index) - low[net.lower()]}]" if index else "")] = f"P{pin}"
        names = {n for _, n in ports(source, top)}
        assert set(pins) >= names, f"no pin for {sorted(names - set(pins))}"
        pins = {n: p for n, p in pins.items() if n in names}
        extra = "{x_n_init}=$urandom; {x_adr}=1;" if "x_adr" in names else ""
        move = BUS.replace("EXTRA", extra)
        if extra:  # the second bus master repeats the strobes
            for own, other in (("d_adr", "x_adr"), ("d_n_rd", "x_n_rd"), ("d_n_wr", "x_n_wr")):
                move = re.sub(rf"{{{own}}}=(\d)", rf"{{{own}}}=\1; {{{other}}}=\1", move)
        # GHDL writes an asynchronous load as edge-triggered Verilog. In the VHDL the data input is in the
        # sensitivity list, so the register follows it while the load is active. Put that back.
        golden = re.sub(r"(always @\((?:pos|neg)edge \w+ or posedge (\w+)\)\s+if \(\2\)\s+(\w+) <= (n\d+);"
                        r"\s+else\s+\w+ <= \w+;)", r"\1\nalways @(\4) if (\2) \3 <= \4;", source)
        run = lambda name, dumped: simulate(folder, name, golden, dev, pins, dumped, 40000, top, settle=64, stimulus=move)
        dumped, by = read_image(dev, file)
        steps = run("ise", dumped)
        # Yosys cannot read a z nested in a multiplexer, so for our build only, the same
        # condition moves to the outer enable. The reference above is the untouched design.
        flat = vhdl.replace("if n_rd = '0' then", "if n_rd = '0' and (reg_ddrb_en or reg_porta_en or reg_portal_en or "
                            "reg_portb_en or reg_pbcs_en or reg_memc_en or reg_ver_en) = '1' then")
        flat = re.sub(r"d_da <= \(others => 'Z'\);", "d_da <= (others => '0');", flat, count=1)
        assert flat.count("others => 'Z'") == 1
        (folder / "flat.vhd").write_text(flat)
        try:
            report = compile_design(folder, elaborate("flat.vhd"), note, pins, top=top)
        except ValueError as exc:
            # One variant's open address latch feeds its own bus pin, a loop that we refuse on purpose.
            if "LATCH" not in dumped[0].values() or "logic loop" not in str(exc):
                raise
            return f"ISE {file.stem} {note}: {steps} steps equal for the ISE image; ours refused (logic loop, {by})"
        ours, _ = read_image(dev, folder / "build/design.jed")
        run("ours", ours)
    return (f"ISE {file.stem} {note}: {steps} steps equal for the ISE image and for ours "
            f"({report['macrocells']} macrocells, {report['combinations']} combinations, {by})")


def attempt_ise(file):
    try:
        return ise_check(file)
    except Exception as exc:
        return f"FAIL {file.name}: {type(exc).__name__}: {str(getattr(exc, 'stderr', None) or exc)[-900:]}"


def main():
    parser = argparse.ArgumentParser()
    for name in vars(TOOLS):
        parser.add_argument("--" + name.replace("_", "-"), default=getattr(TOOLS, name))
    parser.add_argument("--jobs", type=int, default=8)
    parser.parse_args(namespace=TOOLS)
    if not TOOLS.only:
        result = unittest.main(argv=[sys.argv[0]], exit=False).result
        if not result.wasSuccessful():
            sys.exit(1)
    if not TOOLS.yosys:
        return
    jobs = [("mixed", MIXED, p, ("clk",)) for p in PARTS]
    jobs += [("store", STORE, p, ("clk",)) for p in PARTS]
    jobs += [("float", FLOAT, p, ()) for p in PARTS]
    jobs += [(n, s, p, ()) for n, s in (("shared", SHARED), ("held", HELD)) for p in ("XCR3032XL-VQ44", "XCR3064XL-CP56", "XCR3512XL-PQ208")]
    jobs += [("every pad", every_pad(sum(a != "GCLK" for a, _ in xpla.Device(p).pads.values())), p, ("clk",))
             for p in PARTS]
    jobs += [("hard", HARD, p, c) for p in ("XCR3032XL-PC44", "XCR3064XL-VQ100", "XCR3256XL-TQ144", "XCR3512XL-FG324")
             for c in (("clk",), ("clk", "ck2"))]
    jobs += [("wide", wide(w), p, ("clk",)) for w, p in
             ((16, "XCR3064XL-CP56"), (40, "XCR3128XL-VQ100"), (64, "XCR3256XL-PQ208"), (64, "XCR3384XL-FT256"))]
    jobs += [("full", full(w), p, ("clk",)) for w, p in
             ((30, "XCR3032XL-PC44"), (60, "XCR3064XL-VQ44"), (120, "XCR3128XL-CS144"), (240, "XCR3256XL-TQ144"),
              (360, "XCR3384XL-TQ144"), (480, "XCR3512XL-PQ208"))]
    jobs = [j for j in jobs if re.search(TOOLS.only, f"{j[0]} {j[2]}")]
    with Pool(TOOLS.jobs, initializer=share, initargs=(vars(TOOLS),)) as pool:
        rows = pool.map(attempt, jobs, chunksize=1)
    failed = [r for r in rows if isinstance(r, str)]
    good = [r for r in rows if isinstance(r, dict)]
    print("\n".join(failed))
    print(f"{len(good)}/{len(jobs)} images verified, {sum(r['combinations'] for r in good)} combinations, "
          f"{sum(r['steps'] for r in good)} simulation steps")
    if TOOLS.csv and not failed:
        with open(TOOLS.csv, "w", newline="") as stream:
            out = csv.DictWriter(stream, good[0], lineterminator="\n")
            out.writeheader()
            out.writerows(good)
    if TOOLS.ise and TOOLS.ghdl:
        with Pool(6, initializer=share, initargs=(vars(TOOLS),)) as pool:
            results = pool.map(attempt_ise, sorted(Path(TOOLS.ise).glob("*.jed")), chunksize=1)
        print("\n".join(results))
        failed += [r for r in results if r.startswith("FAIL")]
    sys.exit(bool(failed))


def share(values):
    vars(TOOLS).update(values)


def attempt(job):
    try:
        return full_check(job)
    except Exception as exc:
        return f"FAIL {job[0]} {job[2]}: {type(exc).__name__}: {str(exc)[-600:]}"


if __name__ == "__main__":
    main()
