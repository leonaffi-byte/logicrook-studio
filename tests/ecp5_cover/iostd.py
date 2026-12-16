#!/usr/bin/env python3
# iostd.py <work dir> <build|check> [regex]   (WSL) every I/O type nextpnr knows on every bank: one small design per type and bank with an input, an output and a tristate read-back pad,
# then each direction alone if nextpnr refuses the three together. Each design's text configuration is read back: pad type, bank voltage (VCCIO), and the same for the other two
# tiles. check: also check.sh and equiv_ecp5.sh on one design per type that built. Results: <work dir>/iostd.tsv. Env: MEMGATE, JOBS (default 3), DEVICE (default um-25k), PACKAGE (default CABGA381).
import json, os, re, resource, subprocess, sys, shutil, threading
from concurrent.futures import ThreadPoolExecutor

resource.setrlimit(resource.RLIMIT_CORE, (1, 1))
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
TRELLIS = os.environ.get("TRELLIS", "/root/lattice/prjtrellis")
NP = os.environ.get("NEXTPNR_ECP5", "/opt/lattice-oss/bin/nextpnr-ecp5")
ECPPACK = os.environ.get("ECPPACK", "/opt/lattice-oss/bin/ecppack")
W = os.path.realpath(sys.argv[1])
PHASE = sys.argv[2]
RE = re.compile(sys.argv[3] if len(sys.argv) > 3 else ".")
DEV = os.environ.get("DEVICE", "um-25k")
PKG = os.environ.get("PACKAGE", "CABGA381")
DEVN = {"12k": "LFE5U-12F", "25k": "LFE5U-25F", "45k": "LFE5U-45F", "85k": "LFE5U-85F", "um-25k": "LFE5UM-25F", "um-45k": "LFE5UM-45F", "um-85k": "LFE5UM-85F"}[DEV]
# nextpnr ecp5/iotypes.inc
TYPES = "LVTTL33 LVCMOS33 LVCMOS25 LVCMOS18 LVCMOS15 LVCMOS12 SSTL18_I SSTL18_II SSTL15_I SSTL15_II SSTL135_I SSTL135_II HSUL12 SSTL18D_I SSTL18D_II SSTL15D_I SSTL15D_II SSTL135D_I SSTL135D_II HSUL12D LVCMOS33D LVCMOS25D LVDS BLVDS25 MLVDS25 LVPECL33 SLVS SUBLVDS LVCMOS18D LVCMOS15D LVCMOS12D LVDS25E BLVDS25E MLVDS25E LVPECL33E".split()
VCC = {"LVTTL33": "3V3", "LVCMOS33": "3V3", "LVCMOS25": "2V5", "LVCMOS18": "1V8", "LVCMOS15": "1V5", "LVCMOS12": "1V2", "SSTL18": "1V8", "SSTL15": "1V5", "SSTL135": "1V35", "HSUL12": "1V2",
       "LVCMOS33D": "3V3", "LVCMOS25D": "2V5", "LVCMOS18D": "1V8", "LVCMOS15D": "1V5", "LVCMOS12D": "1V2", "SSTL18D": "1V8", "SSTL15D": "1V5", "SSTL135D": "1V35", "HSUL12D": "1V2",
       "LVDS": "2V5", "BLVDS25": "2V5", "MLVDS25": "2V5", "LVPECL33": "3V3", "SLVS": "1V2", "SUBLVDS": "1V8", "LVDS25E": "2V5", "BLVDS25E": "2V5", "MLVDS25E": "2V5", "LVPECL33E": "3V3"}
V = {"in": ("input a", "assign y0 = a;"), "out": ("input a", "assign y = a;"), }
os.makedirs(W, exist_ok=True)
TSV = os.path.join(W, "iostd.tsv")
lock = threading.Lock()
db = json.load(open(f"{TRELLIS}/database/ECP5/{DEVN}/iodb.json"))
meta = {(m["row"], m["col"], m["pio"]): m for m in db["pio_metadata"]}
pins = {}
for pin, d in db["packages"][PKG].items():
    m = meta.get((d["row"], d["col"], d["pio"]))
    if m and m.get("bank", -1) >= 0:
        pins.setdefault(m["bank"], []).append((pin, d["pio"], d["row"], d["col"], m.get("function", "")))


def out(*row):
    with lock:
        open(TSV, "a").write("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in row) + "\n")
        print(*row, sep=" | ", flush=True)


def gate(mb):
    g = os.environ.get("MEMGATE")
    if g:
        subprocess.run(["bash", g, str(mb)])


def sites(bank, n):
    """n true (A or C) pads with an ordinary function in a bank"""
    p = [x for x in pins[bank] if x[1] in "AC" and not x[4]] or [x for x in pins[bank] if x[1] in "AC"]
    return p[:n]


def design(C, typ, bank, dirs):
    """a design with the pads of the wanted directions, all of type <typ> in <bank>"""
    D = os.path.join(C, "d")
    shutil.rmtree(C, ignore_errors=True)
    os.makedirs(D)
    ports, body, lp = ["input clk"], [], []
    s = sites(bank, len(dirs) * 2)
    other = next(b for b in pins if b != bank)
    ck = sites(other, 1)[0][0]
    lp.append(f'LOCATE COMP "clk" SITE "{ck}";\nIOBUF PORT "clk" IO_TYPE={"LVCMOS33"};')
    used = []
    for i, d in enumerate(dirs):
        if d == "in":
            ports += ["input a", "output reg qa"]
            body.append("\tinitial qa = 0;\n\talways @(posedge clk) qa <= a;")
            used.append("a")
        elif d == "out":
            ports += ["output reg y"]
            body.append("\tinitial y = 0;\n\talways @(posedge clk) y <= ~y;")
            used.append("y")
        else:
            ports += ["inout b", "output reg qb"]
            body.append("\treg dr = 0, oe = 0;\n\tinitial qb = 0;\n\tassign b = oe ? dr : 1'bz;\n\talways @(posedge clk) begin dr <= ~dr; oe <= dr ^ oe; qb <= b; end")
            used.append("b")
    for k, u in enumerate(used):
        lp.append(f'LOCATE COMP "{u}" SITE "{s[k][0]}";\nIOBUF PORT "{u}" IO_TYPE={typ};')
    rest = [x for x in pins[other] if x[0] != ck]
    for k, u in enumerate(x for x in ("qa", "qb") if any(p.endswith(" " + x) for p in ports)):
        lp.append(f'LOCATE COMP "{u}" SITE "{rest[k][0]}";\nIOBUF PORT "{u}" IO_TYPE=LVCMOS33;')
    open(os.path.join(D, "t.v"), "w").write(f"module top({', '.join(ports)});\n" + "\n".join(body) + "\nendmodule\n")
    open(os.path.join(D, "pins.lpf"), "w").write("\n".join(lp) + "\n")
    open(os.path.join(D, "design.cfg"), "w").write(f'TOP=top\nFREQ=25\nSRCS="t.v"\nCLK=clk\nFAMILY=ecp5\nDEVICE={DEV}\nPACKAGE={PKG}\nSPEED=6\nCHECK_RST=1\n')
    return D, used, s


def build(C, typ, bank, dirs):
    D, used, s = design(C, typ, bank, dirs)
    B = os.path.join(C, "b")
    os.makedirs(B)
    S = os.path.join(B, "syn.json")
    p = subprocess.run(["bash", f"{ROOT}/scripts/synth.sh", D, S, "yosys"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
    if p.returncode:
        return None, "yosys: " + p.stdout.strip().splitlines()[-1][:160]
    p = subprocess.run([NP, f"--{DEV}", "--package", PKG, "--speed", "6", "--lpf", f"{D}/pins.lpf", "--json", S, "--textcfg", "design.config", "--write", "routed.json", "--seed", "1", "--freq", "25", "--timing-allow-fail", "--log", "np.log"],
                       cwd=B, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
    log = open(os.path.join(B, "np.log"), errors="replace").read() if os.path.exists(os.path.join(B, "np.log")) else ""
    if p.returncode:
        e = re.findall(r"(?m)^ERROR: .*$", log)
        return None, (e[-1] if e else f"rc {p.returncode}")[:170]
    p = subprocess.run([ECPPACK, "design.config", "design.bit"], cwd=B, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
    if p.returncode:
        return None, "ecppack: " + p.stdout.strip().splitlines()[-1][:160]
    return (D, B, S), ""


def read_back(B, typ, dirs):
    """what the text configuration holds: pad types, voltages"""
    text = open(os.path.join(B, "design.config")).read()
    base = re.findall(r"enum: PIO[A-D]\.BASE_TYPE (\w+_" + re.escape(typ) + r")\b", text)
    vcc = sorted(set(re.findall(r"enum: BANK\.VCCIO (\w+)", text)))
    return sorted(set(base)), vcc


def one(args):
    typ, bank = args
    name = f"{typ}_{bank}"
    C = os.path.join(W, name)
    gate(600)
    res = {}
    r, e = build(C, typ, bank, ("in", "out", "tri"))
    if r:
        res = {"in+out+tri": ("BUILT", read_back(r[1], typ, 0))}
    else:
        res["in+out+tri"] = ("REFUSED", e)
        for d in ("in", "out", "tri"):
            r2, e2 = build(C + "_" + d, typ, bank, (d,))
            res[d] = ("BUILT", read_back(r2[1], typ, 0)) if r2 else ("REFUSED", e2)
            if r2:
                r = r2
            elif os.path.exists(C + "_" + d):
                shutil.rmtree(C + "_" + d, ignore_errors=True)
    for k, v in res.items():
        out(typ, bank, k, v[0], v[1] if v[0] == "REFUSED" else f"types {' '.join(v[1][0])}; VCCIO {' '.join(v[1][1])}; expected {VCC.get(typ.split('_')[0], '?')}")
    return typ, bank, r


def proof(item):
    typ, bank, r = item
    D, B, S = r
    gate(1300)
    c = subprocess.run(["bash", f"{ROOT}/scripts/check.sh", D, f"{B}/design.bit", f"{B}/chk"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace").stdout.strip().splitlines()[-1][:200]
    e = subprocess.run(["bash", f"{ROOT}/scripts/equiv_ecp5.sh", D, S, f"{B}/routed.json", f"{B}/design.bit", f"{B}/eq"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace").stdout.strip().splitlines()[-1][:220]
    out(typ, bank, "proof", c, e)


def main():
    jobs = [(t, b) for t in TYPES for b in sorted(pins) if RE.search(f"{t}_{b}")]
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as ex:
        results = list(ex.map(one, jobs))
    if PHASE == "check":
        first = {}
        for typ, bank, r in results:
            if r and typ not in first:
                first[typ] = (typ, bank, r)
        with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as ex:
            list(ex.map(proof, first.values()))
    # disk: the designs other than the proven ones
    for typ, bank, r in results:
        for sfx in ("", "_in", "_out", "_tri"):
            p = os.path.join(W, f"{typ}_{bank}{sfx}", "b")
            for f in ("routed.json", "syn.json", "np.log"):
                if PHASE != "check" and os.path.exists(os.path.join(p, f)):
                    os.remove(os.path.join(p, f))


main()
