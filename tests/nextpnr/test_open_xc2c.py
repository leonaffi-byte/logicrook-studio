# SPDX-License-Identifier: MPL-2.0
"""CoolRunner-II images: codec, corruption, rejection, target sweep, simulation and published ISE images.

  python test_open_xc2c.py --yosys EXE [--iverilog EXE --vvp EXE]
      [--xc2c-dis EXE --combine coolrunner2.zstd] [--database coolrunner2.txt]
      [--ise DIR --ghdl EXE] [--full] [--csv DIR] [--keep DIR] [--only REGEX] [--jobs N]

--xc2c-dis is the Project Combine disassembler. With it the simulation model is built from its text, so
open_xc2c.py's own decoder is not trusted. --database runs the decoder and the Yosys proof of
openfpga_verify.py on every image that uses only what it models. Without --full, a sample of parts is built.
--ise holds the published images and sources of results/open-xc2c/ise.tsv; missing files are downloaded.
--csv writes sweep.csv and ise.csv there.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import io
import json
from multiprocessing import Pool
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests/nextpnr")]
import open_cpld_timing as timing
import open_xc2c as xc2c
import openfpga_verify
import test_open_xpla as xp
from test_open_pld import GLOBALS, HARD, HELD, MIXED, SHARED, every_pad, full, wide
from test_open_xpla import FLOAT, STORE, parse_dump, ports

TOOLS = argparse.Namespace(yosys=None, iverilog=None, vvp=None, xc2c_dis=None, combine=None, database=None,
                           ise=None, ghdl=None, full=False, csv=None, keep=None, only="", jobs=4)
PARTS = [r["part"] for r in csv.DictReader((ROOT / "lib/open_xc2c.tsv").open(), delimiter="\t")]
SAMPLE = ["XC2C32-4-PC44", "XC2C32A-6-QFG32", "XA2C64A-8-VQ44", "XC2C128-7-CP132", "XC2C256-6-VQ100",
          "XC2C384-10-TQ144", "XC2C512-7-FG324"]
COMB = """module top(input [5:0] a,input s,output [2:0] y,output z);
assign y={3{s}}^{a[5]&a[4],a[3]|a[2],a[1]^a[0]}; assign z=(a[0]&a[1])|(a[2]&a[3])|(a[4]&a[5]&s); endmodule"""
# Both directions on every pad, a shared enable, a private one and one that is inverted.
BIDIR = """module top(input clk,oe,dir,input [2:0] d,inout [2:0] p,inout w,output reg [3:0] seen);
initial seen=4'h5; assign p=oe?d:3'bz; assign w=(dir&~oe)?seen[0]:1'bz;
always @(posedge clk) seen<={w,p}^{4{dir}}; endmodule"""
# Dual-edge registers with every control, and the divider with a reset.
# Registers that load a pin, with and without an enable, in a module of their own.
LOAD = """module sample(input clk,e,input [3:0] d,output reg [3:0] q); initial q=5;
always @(posedge clk) begin q[1:0]<=d[1:0]; if(e) q[3:2]<=d[3:2]; end endmodule
module top(input clk,e,input [3:0] d,output reg [2:0] y); wire [3:0] q; sample s(clk,e,d,q); initial y=0;
always @(negedge clk) y<=q[3:2]+q[1:0]; endmodule"""
EDGES = """module top(input clk,ck2,rdiv,r,s,e,input [2:0] d,output [3:0] q,output reg [2:0] n);
wire slow; CLK_DIV6R u(.CLKDV(slow),.CDRST(rdiv),.CLKIN(ck2)); initial n=3;
always @(posedge slow or posedge r) if(r) n<=0; else n<=n+d[0];
FDD a(.Q(q[0]),.C(clk),.D(d[0]^q[1])); FDDCPE #(.INIT(1'b1)) b(.Q(q[1]),.C(clk),.CE(e),.CLR(r),.D(d[1]),.PRE(s&~r));
FDDCE c(.Q(q[2]),.C(clk),.CE(e|d[2]),.CLR(r),.D(~q[2])); FDDP f(.Q(q[3]),.C(clk&e),.D(&d),.PRE(s)); endmodule"""


def pinout(source, part, seed=1, clocks=("clk",), special=None):
    """Random pins. `special` names the ports that go to a pad with a global function."""
    dev = xc2c.Device(part)
    free = sorted(dev.pads)
    random.Random(f"{part}{seed}").shuffle(free)
    at = {pad: pin for pin, pad in dev.pads.items()}
    special = dict(special or {}, **{c: f"GCLK{i}" for i, c in enumerate(clocks)})
    pins = {port: at[dev.special[name]] for port, name in special.items()}
    if "rdiv" not in special and "CDR" in dev.special and "CLK_DIV" in source:
        free = [p for p in free if dev.pads[p] != dev.special["CDR"]]
    free = [p for p in free if p not in pins.values()]
    # The dedicated input goes to an input port, so it is used wherever it exists.
    only = [p for p in free if dev.pads[p] == ("IPAD0",)]
    for want_output in (True, False):
        for way, name in ports(source):
            if name not in pins and (way != "input") == want_output:
                pins[name] = next(p for p in (free if want_output else only + free) if not want_output or p not in only)
                free.remove(pins[name])
                only = [p for p in only if p != pins[name]]
    return pins


def compile_design(folder, source, part, pins, name="build", top="top", options={}):
    (folder / f"{name}.v").write_text(source)
    (folder / f"{name}.pcf").write_text("".join(f"set_io {options.get(k, '')} {k} {v}\n" for k, v in pins.items()))
    args = argparse.Namespace(device=part, pcf=folder / f"{name}.pcf", source=[folder / f"{name}.v"],
                              out=folder / name, top=top, yosys=TOOLS.yosys)
    return xc2c.build(args)


def dump(dev, bits):
    """open_xc2c's decoder, in the form `parse_dump` gives for the upstream disassembler."""
    config, products, sums = xc2c.decode(dev, bits)
    fields = {k if k[0] != "im" else ("fb", k[1], f"IM[{k[2]}].MUX"): v for k, v in config.items()}
    return fields, {k: v for k, v in products.items() if v}, {k: v for k, v in sums.items() if v}


def model(fields, products, sums, dev):
    """Verilog of the whole device, written from the structure document. The divider comes from open_xc2c_prims.v."""
    g = lambda name: fields.get(("global", name))
    text = xc2c.PRIMITIVES.read_text()
    pads = sorted(dev.pads.values(), key=str)
    port = lambda pad: "p_" + "_".join(map(str, pad))
    out = ["module chip(" + ",".join("inout " + port(p) for p in pads) + ");"]
    blocks = range(dev.blocks)
    for fb in blocks:
        out.append(f"wire [55:0] pt_{fb}; wire [15:0] x_{fb},mz_{fb},iz_{fb},pad_{fb}; reg [15:0] q_{fb};")
    special = lambda name: "pad_%d[%d]" % dev.special[name]
    third = special("GCLK2")
    if g("CLKDIV_ENABLE"):
        grounded = fields[("mc", *dev.special["CDR"], "OE_MUX")] == "IS_GND"
        out.append(f"wire slow; CLK_DIV{g('CLKDIV_DIV')}R div(.CLKDV(slow),.CDRST({0 if grounded else special('CDR')}),"
                   f".CLKIN({third}));")
        third = "slow"
    nets = {f"FCLK{i}": s if g(f"FCLK{i}_ENABLE") else "1'b0" for i, s in enumerate((special("GCLK0"), special("GCLK1"), third))}
    nets["FSR"] = ("~" if g("FSR_INV") else "") + special("GSR") if g("FSR_ENABLE") else "1'b0"
    for i in range(4):
        way = g(f"FOE{i}_MUX")
        nets[f"FOE{i}"] = {"IBUF": "", "IBUF_INV": "~"}[way] + special(f"GOE{i}") if way != "NONE" else "1'b0"
    for fb in blocks:
        def source(im):
            name = fields["fb", fb, f"IM[{im}].MUX"]
            if name in ("VCC", "IPAD0"):
                return "1'b1" if name == "VCC" else "p_IPAD0"
            kind, a, b = name.split("_")
            return f"{'mz' if kind == 'MC' else 'iz'}_{a}[{b}]"
        for pt in range(56):
            row = sorted(products.get((fb, pt), ()))
            out.append(f"assign pt_{fb}[{pt}]=&{{1'b1" + "".join(("," if p else ",~") + source(i) for i, p in row) + "};")
        for mc in range(16):
            c, u, v = lambda n: fields["mc", fb, mc, n], f"{fb}[{mc}]", f"{fb}_{mc}"
            pt = lambda i: f"pt_{fb}[{i}]"

            def pick(kind, own):
                name = c(kind + "_MUX")
                return {"GND": "1'b0", "VCC": "1'b1", "PT": pt(own + 3 * mc)}.get(name) or (
                    pt(name[2]) if name.startswith("CT") else nets[name])
            total = "|".join(["1'b0"] + [pt(p) for p in sorted(sums.get((fb, mc), ()))])
            other = {"GND": "1'b0", "VCC": "1'b1", "PT": pt(10 + 3 * mc), "PT_INV": "~" + pt(10 + 3 * mc)}[c("XOR_MUX")]
            out.append(f"assign x_{u}=({total})^{other};")
            way = {"REG": f"q_{u}", "XOR": f"x_{u}", "NONE": "1'bx"}
            out.append(f"assign mz_{u}={way[c('MC_ZIA_MUX')]};")
            data = f"x_{u}"
            if ("mc", fb, mc, "OE_MUX") in fields:
                bonded = (fb, mc) in dev.pads.values()
                out.append(f"assign pad_{u}={port((fb, mc)) if bonded else 0};")
                out.append(f"assign iz_{u}={dict(way, IBUF=f'pad_{u}')[c('IOB_ZIA_MUX')]};")
                if bonded and c("OE_MUX") in ("IS_GND", "GND"):
                    out.append(f"assign {port((fb, mc))}=1'b{'0' if c('OE_MUX') == 'IS_GND' else 'z'};")
                elif bonded:
                    out.append(f"assign {port((fb, mc))}=({pick('OE', 9)})?{way[c('MC_IOB_MUX')]}:1'bz;")
                if c("REG_D_MUX") == "IBUF":
                    data = f"pad_{u}"
            mode, start = c("REG_MODE"), int(c("REG_INIT"))
            out.append(f"initial q_{u}={start};wire k_{v}={pick('CLK', 10)}^1'b{int(c('CLK_INV'))},r_{v}={pick('RST', 8)},"
                       f"s_{v}={pick('SET', 8)}&~r_{v};")
            if mode == "LATCH":
                out.append(f"always @* if(r_{v}) q_{u}=0; else if(s_{v}) q_{u}=1; else if(k_{v}) q_{u}={data};")
            elif c("MC_ZIA_MUX") == "REG" or ("mc", fb, mc, "OE_MUX") in fields and "REG" in (c("MC_IOB_MUX"), c("IOB_ZIA_MUX")):
                gate = f"if({pt(10 + 3 * mc)}) " if mode == "DFFCE" else ""
                edges = f"posedge k_{v}" + (f" or negedge k_{v}" if c("CLK_DDR") else "")
                out.append(f"always @({edges} or posedge r_{v} or posedge s_{v}) if($time>0) if(r_{v}) q_{u}<=0;"
                           f"else if(s_{v}) q_{u}<=1; else {gate}q_{u}<={data}{f'^q_{u}' if mode == 'TFF' else ''};")
    # The design under test brings the primitives too when it uses them.
    return "\n".join(out + ["endmodule"]) + "\n" + text


def simulate(*args, **rest):
    vars(xp.TOOLS).update(iverilog=TOOLS.iverilog, vvp=TOOLS.vvp)
    return xp.simulate(*args, chip=model, **rest)


def disassemble(raw_file):
    run = subprocess.run([TOOLS.xc2c_dis, TOOLS.combine, raw_file], capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    return parse_dump(run.stdout)


def read_image(dev, file):
    """Decoded settings, from both decoders when the upstream one is given."""
    dumped, by = dump(dev, xc2c.read_jedec(file.read_bytes())[0]), "own decoder"
    if TOOLS.xc2c_dis:
        # Git changed the line ends of some published files. Take the ones that the file's checksum was made for.
        plain = file.read_bytes().replace(b"\r\n", b"\n")
        body = lambda raw: raw[raw.index(b"\2"):raw.index(b"\3") + 1]
        raw = next(raw for raw in (plain, plain.replace(b"\n", b"\r\n"))
                   if int(plain[plain.index(b"\3") + 1:][:4], 16) == sum(body(raw)) & 0xffff)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "image.jed").write_bytes(raw)
            other = disassemble(Path(d) / "image.jed")
        assert other == dumped, f"{file.name} {dev.part}: decoders disagree"
        dumped, by = other, "Project Combine"
    return dumped, by


def openfpga_proof(folder, part, report, name="build", top="top"):
    """The decoder and Yosys proof that the OpenFPGA route uses. It does not model every feature used here."""
    if not TOOLS.database or any(n[:3] in ("FSR", "FOE") for n in report["global_nets"]):
        return "not modelled"
    source = folder / f"{name}.v"
    if re.search(r"\b(FDD|CLK_DIV)", source.read_text()):
        return "not modelled"
    pins = {p: port in report["outputs"] for port, p in report["pins"].items()}
    try:
        result = openfpga_verify.verify(part, (folder / name / "design.jed").read_bytes(), pins, report["pins"], [source],
                                        top, TOOLS.yosys, Path(TOOLS.database).read_text(), tristate=report["tristate_pins"])
    except ValueError as exc:
        # It reads the source with Yosys's tribuf alone, which does not follow a z through a case or a nested choice.
        if "internal or multiply driven tri-state" not in str(exc):
            raise
        return "not modelled"
    assert result.startswith(("proved", "bounded", "unproved: timeout")), result
    return result


def full_check(job):
    """Compile, cross-check the decoders, simulate. Returns a report row."""
    label, source, part, clocks, special = job
    with tempfile.TemporaryDirectory(prefix="xc2c ") as d:
        folder, pins = Path(d), pinout(source, part, clocks=clocks, special=special)
        report = compile_design(folder, source, part, pins)
        dev = xc2c.Device(part)
        dumped, by = read_image(dev, folder / "build/design.jed")
        steps = 0
        if TOOLS.iverilog:
            # A latch in the source is only evaluated after its inputs first move.
            steps = simulate(folder, "sim", source, dev, pins, dumped, 12000 if dev.blocks < 20 else 4000,
                             settle=100 if label == "store" else 0, clock=(clocks or ("",))[0])
        proof = openfpga_proof(folder, part, report)
        if TOOLS.keep:
            shutil.copy(folder / "build/design.jed", Path(TOOLS.keep) / f"{label.replace(' ', '_')}.{part}.jed")
        return dict(design=label, part=part, macrocells=report["macrocells"], registers=report["registers"],
                    product_terms=report["product_terms"], fuses=report["fuses"],
                    estimated_mhz=report.get("estimated_mhz", ""), combinations=report["combinations"], decoder=by,
                    steps=steps, openfpga=proof, sha256=report["sha256"])


def constraints(text, names):
    """{port: pin} from the LOC lines of an ISE constraint file. VHDL names have no case."""
    names, pins = {n.lower(): n for n in names}, {}
    for net, index, rest in re.findall(r'^\s*NET\s+"?(\w+)(?:<(\d+)>)?"?\s+([^;#]*)', text, re.M | re.I):
        if m := re.search(r'\bLOC\s*=\s*"?P?(\d+)', rest, re.I):
            name = names.get(f"{net}[{index}]".lower() if index else net.lower())
            assert name, f"{net} is no port"
            pins[name] = "P" + m[1]
    return pins


def published(case, path):
    """A file of the table, from the folder --ise or from its repository."""
    file = Path(TOOLS.ise) / case["design"] / path.rpartition("/")[2]
    if not file.exists():
        url = "https://raw.githubusercontent.com/{repository}/{commit}/".format(**case) + urllib.parse.quote(path)
        file.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as reply:
            file.write_bytes(reply.read())
    return file


def ise_check(case):
    """A published ISE image, and our image on the same pins, both against the design's own source."""
    ucf, top, clock = case["constraints"], case["top"], case["stimulus"]
    file = published(case, case["image"])
    assert hashlib.sha256(file.read_bytes()).hexdigest() == case["sha256"], f"{file} is another file"
    texts = {f.name: f.read_text(errors="replace") for f in (published(case, n) for n in case["sources"].split("|"))}
    bits, note = xc2c.read_jedec(file.read_bytes())
    dev = xc2c.Device(note)
    assert xc2c.encode(dev, *xc2c.decode(dev, bits)) == bits, "the image does not survive decoding and encoding"
    with tempfile.TemporaryDirectory(prefix="xc2c ") as d:
        folder = Path(d)
        run = lambda *args: subprocess.run(args, cwd=folder, check=True, timeout=60, capture_output=True, text=True).stdout
        if next(iter(texts)).endswith(".v"):
            (folder / "in.v").write_text("\n".join(texts.values()))
        else:
            for n, text in texts.items():
                # The global buffer of the Xilinx library is a wire.
                # Yosys has no internal bidirectional port. This one is an output that its own entity reads.
                text = re.sub(r"(Q\s*:\s*)inout\b", r"\1out", text, flags=re.I) if not re.search(rf"entity {top}\b", text) else text
                text = re.sub(r"library\s+UNISIM;|use\s+UNISIM\.\S+;", "", text, flags=re.I)
                text = re.sub(r"\w+\s*:\s*BUFG\s+port map\s*\(\s*O => (\w+),\s*I => (\w+)\s*\);", r"\1 <= \2;", text)
                (folder / Path(n).with_suffix(".vhd").name).write_text(text)
            names = [Path(n).with_suffix(".vhd").name for n in texts]
            (folder / "in.v").write_text(run(TOOLS.ghdl, "--synth", "--std=08", "-fsynopsys", "-frelaxed", "--latches",
                                             "--out=verilog", *names, "-e", top))
        # ISE starts a register at 0 when the source gives no value. Give the reference the same start.
        # setundef would turn z into 0 as well, so tri-states become cells first.
        shutil.copy(xc2c.PRIMITIVES, folder / "prims.v")
        run(TOOLS.yosys, "-q", "-p", f"read_verilog -lib prims.v; read_verilog -sv in.v; hierarchy -check -top {top}; proc; "
            "flatten -noscopeinfo; opt_clean; tribuf; setundef -init -zero; write_verilog -noattr flat.v; write_json flat.json")
        shape = json.loads((folder / "flat.json").read_text())["modules"][top]["ports"]
        if ucf.endswith(".ucf"):
            pins = constraints(published(case, ucf).read_text(errors="replace"),
                               [n + (f"[{i}]" if len(p["bits"]) > 1 else "") for n, p in shape.items() for i in range(len(p["bits"]))])
        else:  # The image does not follow its constraint file. These pins were read out of the image.
            pins = dict(x.split("=") for x in ucf.split())
        # A port that has no pin and no use stays off the chip.
        shape = {n: p for n, p in shape.items() if n in pins or f"{n}[0]" in pins}
        header = ",".join(f"{p['direction']} {f'[{len(p["bits"]) - 1}:0] ' if len(p['bits']) > 1 else ''}{n}"
                          for n, p in shape.items())
        # Yosys leaves out registers that feed back to themselves.
        flat = (folder / "flat.v").read_text()
        flat = re.sub(r"^(  reg (?:\[\d+:0\] )?\S+) ?;$", r"\1 = 0;", flat, flags=re.M)
        source = flat + (
            f"module board({header}); {top} u({','.join(f'.{n}({n})' for n in shape)}); endmodule\n")
        assert set(pins) == {n for _, n in ports(source, "board")}, f"pins {pins}"
        dumped, by = read_image(dev, file)
        rest = dict(steps=20000, top="board", settle=0)
        if clock.startswith("slow "):
            # Long counters: only clock edges, and another input now and then.
            pin, count = "{" + clock[5:] + "}", len([1 for w, _ in ports(source, "board") if w != "output"])
            rest.update(steps=140000, stimulus=f"if(i%5003==5002) begin k=$urandom%{count}; v[k]=~v[k]; end else {pin}=~{pin};")
        elif "=" in clock:
            rest.update(stimulus=clock)
        else:
            rest.update(clock=clock)
        simulate(folder, "ise", source, dev, pins, dumped, **rest)
        toggled, outputs = xp.simulate.toggled, sum(w != "input" for w, _ in ports(source, "board"))
        report = compile_design(folder, source, note, pins, top="board")
        ours, _ = read_image(dev, folder / "build/design.jed")
        simulate(folder, "ours", source, dev, pins, ours, **rest)
    config, products, _ = xc2c.decode(dev, bits)
    # ISE's count: macrocells that drive a pin or are read, and products that are not constant.
    used = {k[1:3] for k, v in config.items() if k[-1] == "MC_ZIA_MUX" and v != "NONE" or k[-1] == "IOB_ZIA_MUX" and v == "REG"
            or k[-1] == "OE_MUX" and v not in ("GND", "IS_GND") and k[1:3] in dev.pads.values()}
    return dict(design=case["design"], part=note, decoder=by, steps=rest["steps"], outputs=outputs, moving=toggled,
                ise_macrocells=len(used), ise_product_terms=sum(map(bool, products.values())),
                macrocells=report["macrocells"], product_terms=report["product_terms"],
                estimated_mhz=report.get("estimated_mhz", ""))


def attempt(job):
    """(job name, seconds, report row or error text). A job is an image or the name of a unit test."""
    start, unit = time.perf_counter(), isinstance(job, str)
    name = job if unit else f"ISE {job['design']}" if isinstance(job, dict) else f"{job[0]} {job[2]}"
    try:
        if unit:
            stream = io.StringIO()
            tests = unittest.defaultTestLoader.loadTestsFromName(job, sys.modules[__name__])
            passed = unittest.TextTestRunner(stream).run(tests).wasSuccessful()
            result = {} if passed else f"FAIL {stream.getvalue()}"
        else:
            result = ise_check(job) if isinstance(job, dict) else full_check(job)
    except Exception as exc:
        result = f"FAIL {name}: {type(exc).__name__}: {str(getattr(exc, 'stderr', None) or exc)[-700:]}"
    return name, time.perf_counter() - start, result


def share(values):
    vars(TOOLS).update(values)


def jobs():
    parts = PARTS if TOOLS.full else SAMPLE
    result = [(label, source, p, clocks, None) for p in parts for label, source, clocks in (
        ("comb", COMB, ()), ("mixed", MIXED, ("clk",)), ("bidir", BIDIR, ("clk",)), ("store", STORE, ("clk", "ck2")),
        ("load", LOAD, ("clk",)), ("float", FLOAT, ()), ("shared", SHARED, ()), ("held", HELD, ("clk",)))
              if len(ports(source)) <= len(xc2c.Device(p).pads)]
    result += [("globals", GLOBALS, p, ("clk", "ck2", "ck3"), dict(gsr="GSR", goe0="GOE0", goe1="GOE3")) for p in parts]
    result += [("every pad", every_pad(len(xc2c.Device(p).pads)), p, ("clk",), None)
               for p in parts]
    result += [("edges", EDGES, p, (), dict(clk="GCLK0", ck2="GCLK2", rdiv="CDR")) for p in parts if xc2c.Device(p).large
               and {xc2c.Device(p).special[n] for n in ("GCLK2", "CDR")} <= set(xc2c.Device(p).pads.values())]
    result += [("hard", HARD, p, c, None) for p in ("XC2C32A-4-VQ44", "XC2C64A-7-VQ100", "XC2C256-7-TQ144")
               for c in ((), ("clk", "ck2"))]
    result += [("wide", wide(w), p, ("clk",), None) for w, p in
               ((16, "XC2C64A-7-VQ44"), (40, "XC2C128-7-VQ100"), (64, "XC2C256-7-PQ208"), (64, "XC2C384-10-FT256"))]
    result += [("full", full(w), p, ("clk",), None) for w, p in
               ((30, "XC2C32A-6-VQ44"), (60, "XC2C64A-7-VQ44"), (120, "XC2C128-7-VQ100"), (240, "XC2C256-7-TQ144"),
                (360, "XC2C384-10-TQ144"), (480, "XC2C512-10-PQ208"))
               # OpenFPGA's proof takes its limit of a minute on the last two.
               if w < 300 or TOOLS.full]
    return [j for j in result if re.search(TOOLS.only, f"{j[0]} {j[2]}")]


class Format(unittest.TestCase):
    def test_every_fuse_has_one_meaning(self):
        sizes = {"XC2C32-6-VQ44": 12274, "XC2C32A-6-VQ44": 12278, "XC2C64-7-VQ44": 25808, "XC2C64A-7-VQ44": 25812,
                 "XC2C128-7-VQ100": 55341, "XC2C256-7-TQ144": 123249, "XC2C384-10-TQ144": 209357, "XC2C512-10-PQ208": 296403}
        for part, size in sizes.items():
            dev = xc2c.Device(part)
            seen = [i for _, where, _ in dev.fields() for i in where]
            for fb in range(dev.blocks):
                for pt in range(56):
                    seen += [dev.literal(fb, pt, im, p) for im in range(40) for p in (True, False)]
                    seen += [dev.member(fb, mc, pt) for mc in range(16)]
            self.assertEqual(sorted(seen), list(range(size)))
            self.assertEqual(dev.count, size)

    def test_catalog(self):
        """The same 100 targets and pins as the OpenFPGA route."""
        with (ROOT / "lib/coolrunner2.tsv").open() as f:
            rows = {f"{r['model']}-{s}-{r['package']}": dict(x.split("=") for x in r["pins"].split(","))
                    for r in csv.DictReader(f, delimiter="\t") for s in r["speeds"].split(",")}
        self.assertEqual((len(PARTS), set(PARTS)), (100, set(rows)))
        for part in PARTS:
            pads = {pin: "IPAD0" if len(a) == 1 else f"FB{a[0] + 1}_{a[1] + 1}" for pin, a in xc2c.Device(part).pads.items()}
            self.assertEqual(pads, rows[part])
        for bad in ("XC2C64A-VQ44", "XC2C32-3-VQ44", "XC2C64A-7-TQ144", "XC2C64A-6-VQ44", "XCR3064XL-10-VQ44", "SLG46620V"):
            with self.assertRaises(ValueError):
                xc2c.Device(bad)

    def test_codec(self):
        """Random legal settings survive encoding and a JEDEC file, and an undefined value is refused."""
        for part in ("XC2C64A-7-VQ44", "XC2C256-7-TQ144"):
            dev, rng, config = xc2c.Device(part), random.Random(4), {}
            for key, where, item in dev.fields():
                config[key] = rng.choice(sorted(item["values"])) if "values" in item else rng.random() < .5
            products = {(fb, pt): {(rng.randrange(40), rng.random() < .5)} for fb in range(dev.blocks) for pt in range(56)}
            sums = {(fb, mc): set(rng.sample(range(56), 5)) for fb in range(dev.blocks) for mc in range(16)}
            bits = xc2c.encode(dev, config, products, sums)
            self.assertEqual(xc2c.decode(dev, bits), (config, products, sums))
            raw = xc2c.write_jedec(dev, bits, "CoolRunner-II")
            self.assertEqual(xc2c.read_jedec(raw), (bits, part))
            bits[:dev.width] = [0] * dev.width
            with self.assertRaisesRegex(ValueError, "undefined value"):
                xc2c.decode(dev, bits)

    def test_pin_settings(self):
        dev = xc2c.Device("XC2C64A-7-VQ44")
        self.assertEqual(xc2c.read_pins("set_io -pullup yes -io_std lvcmos33 a 1 # x\nset_io b[2] P2\n", dev),
                         ({"a": "P1", "b[2]": "P2"}, {"a": {"pullup": "yes", "io_std": "LVCMOS33"}}))
        for bad in ("set_io -io_std SSTL2 a 1", "set_io -drive 8 a 1", "set_io -slew fast -slew slow a 1", "set_io a 1 2",
                    "set_io a 99", "set_io a P4", "set_io a 1\nset_io b 1"):
            with self.assertRaises(ValueError, msg=bad):
                xc2c.read_pins(bad, dev)


class Settings(unittest.TestCase):
    """Electrical settings reach the fuses that both database and OpenFPGA name for them."""
    SOURCE = "module top(input clk,a,b,output reg y,output z); always @(posedge clk) y<=a; assign z=a^b; endmodule"

    def build(self, options, part="XC2C64A-7-VQ100"):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        dev = xc2c.Device(part)
        banks = {}
        for pin, pad in dev.pads.items():
            if pad not in dev.special.values():
                banks.setdefault(dev.banks["%d_%d" % pad], []).append(pin)
        clk = next(p for p, pad in dev.pads.items() if pad == dev.special["GCLK0"])
        pins = dict(clk=clk, a=banks[0][0], y=banks[0][1], b=banks[1][0], z=banks[1][1])
        with tempfile.TemporaryDirectory() as d:
            compile_design(Path(d), self.SOURCE, part, pins, options=options)
            bits = xc2c.read_jedec((Path(d) / "build/design.jed").read_bytes())[0]
        config = xc2c.decode(dev, bits)[0]
        return config, {port: lambda name, pad=dev.pads[pin]: config[("mc", *pad, name)] for port, pin in pins.items()}, dev

    def test_defaults(self):
        config, pin, dev = self.build({})
        self.assertEqual({v for k, v in config.items() if str(k[-1]).endswith("BUF_VOLT")}, {"LOW"})
        self.assertEqual([pin["a"](n) for n in ("IBUF_MODE", "IOB_TERM_ENABLE")], ["PLAIN", False])
        self.assertEqual([pin["y"](n) for n in ("IOB_SLEW", "IOB_TERM_ENABLE", "OE_MUX")], ["FAST", False, "VCC"])
        self.assertEqual(config["global", "TERM_MODE"], "PULLUP")

    def test_requested(self):
        a = "-io_std LVCMOS33 "
        config, pin, dev = self.build(dict(clk=a, a=a + "-pullup yes -schmitt yes", y=a + "-slew slow", b="-io_std LVCMOS15"))
        high = {k[1] for k, v in config.items() if str(k[-1]).endswith("BUF_VOLT") and v == "HIGH"}
        self.assertEqual(high, {"BANK0_IBUF_VOLT", "BANK0_OBUF_VOLT"})
        self.assertEqual([pin["a"](n) for n in ("IBUF_MODE", "IOB_TERM_ENABLE")], ["SCHMITT", True])
        self.assertEqual((pin["y"]("IOB_SLEW"), pin["z"]("IOB_SLEW")), ("SLOW", "FAST"))
        config, pin, dev = self.build(dict(a="-keeper yes"))
        self.assertEqual((config["global", "TERM_MODE"], pin["a"]("IOB_TERM_ENABLE")), ("KEEPER", True))

    def test_refused(self):
        for options, message in ((dict(a="-io_std LVCMOS33"), "mixes"), (dict(a="-slew slow"), "output"),
                                 (dict(a="-pullup yes", b="-keeper yes"), "not both"), (dict(z="-schmitt yes"), "input")):
            with self.assertRaisesRegex(ValueError, message):
                self.build(options)


class Timing(unittest.TestCase):
    """Plain designs show the external parameters of the data sheets, plus the pad delay of 2.5 V or 3.3 V."""
    PLAIN = """module top(input clk,r,input [2:0] a,output y,output reg q,p);
assign y=a[0]&a[1]|~a[1]&a[2]; always @(posedge clk or posedge r) if(r) begin q<=0; p<=0; end
else begin q<=q&a[0]|~a[1]&p; p<=q&a[2]|~q&a[0]; end endmodule"""
    ENABLE = "module top(input oe,a,output y); assign y=oe?a:1'bz; endmodule"

    def report(self, source, part, special):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        with tempfile.TemporaryDirectory() as d:
            return compile_design(Path(d), source, part, pinout(source, part, clocks=(), special=special))

    def test_data_sheet_numbers(self):
        for part in ("XC2C32A-6-VQ44", "XC2C64A-7-VQ44", "XC2C128-7-VQ100", "XC2C256-6-TQ144"):
            with self.subTest(part):
                device, grade, _ = part.split("-")
                row = next(r for r in timing.table() if (r["device"], r["speed"]) == (device, grade))
                sheet, t = row["external"], timing.grade(device, grade)[0]
                pad_in, pad_out = max(t["IN25"], t["IN33"]) / 1000, max(t["OUT25"], t["OUT33"]) / 1000
                report = self.report(self.PLAIN, part, dict(clk="GCLK0", r="GSR"))
                self.assertEqual(report["global_nets"], ["FCLK0", "FSR"])
                got = report["timing"]
                self.assertAlmostEqual(got["clock_to_output"]["ns"], sheet["CO"] / 1000 + pad_in + pad_out, delta=.11)
                # The clock pin has the same extra delay as the data pin.
                self.assertAlmostEqual(got["input_setup"]["ns"], sheet["SU2"] / 1000, delta=.11)
                slowest = max(sheet["PD2"], sheet.get("AO", 0) or t["GSR"] + t["AOI"] + t["OUT"]) / 1000
                self.assertAlmostEqual(got["pin_to_pin"]["ns"], slowest + pad_in + pad_out, delta=.11)
                enabled = self.report(self.ENABLE, part, dict(oe="GOE0"))
                self.assertEqual(enabled["global_nets"], ["FOE0"])
                slowest = max(t["GTS"] + t["EN"], t["IN"] + t["LOGI1"] + t["PDI"] + t["OUT"]) / 1000
                self.assertAlmostEqual(enabled["timing"]["pin_to_pin"]["ns"], slowest + pad_in + pad_out, delta=.11)

    def test_divided_clock(self):
        """No sheet gives the delay of the divider, so nothing after it is called complete."""
        got = self.report(EDGES, "XC2C128-7-TQ144", dict(clk="GCLK0", ck2="GCLK2", rdiv="CDR"))["timing"]
        self.assertTrue(any(re.fullmatch(r"ck2 / \d+", r["clock"]) for r in got["register_to_register"]))
        self.assertIn("delay of the clock divider", got["not_covered"])


class Corruption(unittest.TestCase):
    """verify() must notice a wrong fuse wherever the fuse can matter."""
    def test_mixed(self):
        self.single_fuses(MIXED, "XC2C32A-6-VQ44", ("clk",))

    def test_store(self):
        self.single_fuses(STORE, "XC2C32A-6-VQ44", ("clk", "ck2"))

    def test_load(self):
        self.single_fuses(LOAD, "XC2C32A-6-VQ44", ("clk",))

    def test_globals(self):
        self.single_fuses(GLOBALS, "XC2C64A-7-VQ100", ("clk", "ck2", "ck3"), dict(gsr="GSR", goe0="GOE0", goe1="GOE3"))

    def test_edges(self):
        self.single_fuses(EDGES, "XC2C128-7-TQ144", (), dict(clk="GCLK0", ck2="GCLK2", rdiv="CDR"))

    def single_fuses(self, source, part, clocks, special=None):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        with tempfile.TemporaryDirectory() as d:
            folder, pins, kept, original = Path(d), pinout(source, part, clocks=clocks, special=special), {}, xc2c.verify

            def spy(dev, bits, *rest):
                kept.update(dev=dev, bits=bits, rest=rest)
                return original(dev, bits, *rest)
            xc2c.verify = spy
            try:
                compile_design(folder, source, part, pins)
            finally:
                xc2c.verify = original
            dev, bits, rest = kept["dev"], kept["bits"], kept["rest"]
            config, products, sums = xc2c.decode(dev, bits)
            # Fuses that say something: connected literals and sums, and settings that are not blank.
            live = [dev.literal(*at, *x) for at, row in products.items() for x in row]
            live += [dev.member(*at, pt) for at, row in sums.items() for pt in row]
            live += [i for key, where, _ in dev.fields() if config[key] != dev.blank(key) for i in where]
            live += [where[0] for key, where, _ in dev.fields() if key[0] == "global" and "ENABLE" in key[1]]
            rows = [dev.literal(*at, im, p) for at, row in products.items() if row
                    for im in range(40) for p in (True, False) if bits[dev.literal(*at, im, p)]
                    # A true literal on an unused input is "and 1".
                    and not (p and config["im", at[0], im] == "VCC")]
            missed = []
            for i in live + random.Random(5).sample(rows, min(len(rows), 200)):
                bits[i] ^= 1
                try:
                    original(dev, bits, *rest)
                    missed.append(i)
                except ValueError:
                    pass
                bits[i] ^= 1
            print(f"{part}: {len(live) + 200} single fuses, {len(missed)} accepted")
            self.assertGreater(len(live), 100)
            # Harmless: an empty product is 1 like VCC, the polarity of a net that is off, and one more literal
            # in a product when the others of its sum already cover what it loses.
            fields = {i: key for key, where, _ in dev.fields() for i in where}
            for i in missed:
                if i not in fields:
                    row = next(at for at in products if i in {dev.literal(*at, im, p) for im in range(40) for p in (0, 1)})
                    self.assertTrue(any(row[1] in terms and len(terms) > 1 for at, terms in sums.items() if at[0] == row[0]))
                    continue
                self.assertIn(fields[i][-1], ("OE_MUX", "XOR_MUX", "FSR_INV"))
                if fields[i][-1] == "FSR_INV":
                    self.assertFalse(config["global", "FSR_ENABLE"])
                else:
                    self.assertEqual(config[fields[i]], "VCC")
            # The separate simulation model has to agree that they are.
            for n, i in enumerate(missed if TOOLS.iverilog else ()):
                bits[i] ^= 1
                simulate(folder, f"m{n}", source, dev, pins, dump(dev, bits), settle=100,
                         clock=(clocks or ("clk",))[0])
                bits[i] ^= 1
            original(dev, bits, *rest)


class Rejection(unittest.TestCase):
    TWO = "module top(input a,b,output y); "
    CASES = [
        ("loop", TWO + "assign y=~(y&a)^b; endmodule", {}, None),
        ("undriven", TWO + "wire n; assign y=n^a; endmodule", {}, None),
        ("tied", TWO + "assign y=1'b1; bufif1(y,a,b); endmodule", {}, "constant"),
        ("missing", "module top(input a,b,c,output y); assign y=a^b^c; endmodule", {}, "missing pin for c"),
        ("extra", "module top(input a,output y); assign y=a; endmodule", {}, "does not exist"),
        ("input only", TWO + "assign y=a^b; endmodule", {"y": "P18"}, "input-only"),
        ("ground", TWO + "assign y=a^b; endmodule", {"b": "4"}, "not an I/O"),
        ("jtag", TWO + "assign y=a^b; endmodule", {"b": "P9"}, "is TDI"),
        ("pin", TWO + "assign y=a^b; endmodule", {"b": "P45"}, "no pin"),
        ("twice", TWO + "assign y=a^b; endmodule", {"b": "2"}, "duplicate"),
        ("setting", TWO + "assign y=a^b; endmodule", {"b": "P3\nset_io -drive 8 c P5"}, "unknown setting"),
        ("big", TWO + "reg [47:0] r=0; always @(posedge a) r<={r[46:0],b^r[40]}; assign y=r[47]; endmodule", {}, "macrocells"),
        ("no divider", TWO + "wire c; CLK_DIV2 u(.CLKDV(c),.CLKIN(a)); reg q=0; always @(posedge c) q<=b; assign y=q; endmodule",
         {}, "no clock divider"),
        ("delay", TWO + "wire c; CLK_DIV2SD u(.CLKDV(c),.CLKIN(a)); reg q=0; always @(posedge c) q<=b; assign y=q; endmodule",
         {}, None),
        ("divided data", TWO + "wire c; CLK_DIV2 u(.CLKDV(c),.CLKIN(a)); assign y=c^b; endmodule",
         {"device": "XC2C128-7-VQ100", "a": "P27", "b": "P3", "y": "P6"}, "divided clock"),
        ("divider pin", TWO + "wire c; CLK_DIV2 u(.CLKDV(c),.CLKIN(a)); reg q=0; always @(posedge c) q<=b; assign y=q; endmodule",
         {"device": "XC2C128-7-VQ100", "a": "P22", "b": "P3", "y": "P6"}, "third clock pin"),
        ("divider reset", TWO + "wire c; CLK_DIV2 u(.CLKDV(c),.CLKIN(a)); reg q=0; always @(posedge c) q<=b; assign y=q; endmodule",
         {"device": "XC2C128-7-VQ100", "a": "P27", "b": "P24", "y": "P6"}, "tied to ground"),
        ("slow", TWO + "reg [7:0] r=0; always @(posedge a) r<=r+b; assign y=r[7]; endmodule", {"mhz": "900"}, "timing target"),
    ]

    @staticmethod
    def run_case(case):
        name, source, change, message, yosys = case
        with tempfile.TemporaryDirectory() as d:
            folder, change = Path(d), dict(change)
            part, mhz = change.pop("device", "XC2C32A-6-VQ44"), change.pop("mhz", None)
            (folder / "top.v").write_text(source)
            (folder / "p.pcf").write_text("".join(f"set_io {k} {v}\n" for k, v in {**dict(a="P2", b="P3", y="P5"), **change}.items()))
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/open_xc2c.py"), "--yosys", yosys,
                                   "--device", part, "--top", "top", "--source", folder / "top.v",
                                   "--pcf", folder / "p.pcf", "--out", folder / "out", *(["--mhz", mhz] if mhz else [])],
                                  capture_output=True, text=True, timeout=60)
            left = [f.name for f in folder.glob("out/*") if f.name != "yosys.log"]
            return name, proc.returncode, proc.stderr, left, message

    def test_no_image(self):
        if not TOOLS.yosys:
            self.skipTest("needs --yosys")
        with ThreadPoolExecutor(2) as pool:
            for name, code, error, left, message in pool.map(self.run_case, [(*c, TOOLS.yosys) for c in self.CASES]):
                with self.subTest(name):
                    self.assertEqual((code, left), (1, []), error)
                    self.assertTrue(error.startswith("CoolRunner-II: "), error)
                    if message:
                        self.assertIn(message, error)


def main():
    parser = argparse.ArgumentParser()
    for name, value in vars(TOOLS).items():
        flag = "--" + name.replace("_", "-")
        parser.add_argument(flag, action="store_true") if value is False else parser.add_argument(
            flag, default=value, type=type(value) if isinstance(value, int) else str)
    parser.parse_args(namespace=TOOLS)
    units = [f"{case.__name__}.{name}" for case in (Format, Settings, Timing, Corruption, Rejection)
             for name in unittest.defaultTestLoader.getTestCaseNames(case)] if not TOOLS.only else []
    images = jobs() if TOOLS.yosys else []
    # Longest first, so that no worker is left with a big device at the end.
    images.sort(key=lambda job: -xc2c.Device(job[2]).blocks)
    ise = []
    if TOOLS.ise and TOOLS.ghdl and TOOLS.yosys:
        with (ROOT / "results/open-xc2c/ise.tsv").open(encoding="utf-8") as stream:
            ise = [c for c in csv.DictReader(stream, delimiter="\t") if re.search(TOOLS.only, f"ISE {c['design']}")]
    with Pool(TOOLS.jobs, initializer=share, initargs=(vars(TOOLS),)) as pool:
        done = pool.map(attempt, ise + sorted(units) + images, chunksize=1)
    failed = [r for _, _, r in done if isinstance(r, str)]
    print("\n".join(failed))
    print("slowest: " + ", ".join(f"{name} {t:.0f} s" for name, t, _ in sorted(done, key=lambda d: -d[1])[:6]))
    passed = [r for _, _, r in done if isinstance(r, dict)]
    if units:
        print(f"{passed.count({})}/{len(units)} unit tests passed")
    rows = sorted((r for r in passed if "sha256" in r), key=lambda r: PARTS.index(r["part"]))
    if images:
        print(f"{len(rows)}/{len(images)} images verified on {len({r['part'] for r in rows})} targets, "
              f"{sum(r['combinations'] for r in rows)} combinations, {sum(r['steps'] for r in rows)} simulation steps, "
              f"{sum(r['openfpga'] == 'proved' for r in rows)} proved again by openfpga_verify.py")
    boards = [r for r in passed if "ise_macrocells" in r]
    if ise:
        print(f"{len(boards)}/{len(ise)} ISE images equal to their source, {sum(r['moving'] > 0 for r in boards)} of them with "
              f"moving outputs, all rebuilt here on the same pins")
    for name, table in (("sweep.csv", rows), ("ise.csv", boards)):
        if TOOLS.csv and table and not failed:
            with (Path(TOOLS.csv) / name).open("w", newline="", encoding="utf-8") as stream:
                out = csv.DictWriter(stream, table[0], lineterminator="\n")
                out.writeheader()
                out.writerows(table)
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
