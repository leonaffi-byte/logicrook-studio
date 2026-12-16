#!/usr/bin/env python3
# prims.py <work dir> <phase> [regex]   (WSL) the ECP5 primitive matrix: tests/ecp5_cover/prims/<case>.v, one primitive or group of them by direct instance. Each row says: does it build,
# does it pack (which bel, from nextpnr's utilisation), does it decompile, does it have a model, does the functional check pass, does the formal check pass, does a planted fault get caught.
#   build: Yosys + nextpnr + ecppack only, no memory-hungry step. all: also check.sh and equiv_ecp5.sh. planted: the planted faults listed in cases.txt of this directory.
# In a case file: "// pin: <port bit> <site> [io type]" constrains a pin, "// device: <dev> <package>" picks the part (default 25k CABGA256). Everything else: scripts/ecp5_pins.py order.
# Results: <work dir>/prims.tsv, one line per case and phase, appended. A case already in the file is done again only with REDO=1. Env: MEMGATE, JOBS (default 2).
import json, os, re, resource, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

resource.setrlimit(resource.RLIMIT_CORE, (1, 1))	# no crash dumps: a limit of 0 does not stop the WSL crash handler
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
TRELLIS = os.environ.get("TRELLIS", "/root/lattice/prjtrellis")
NP = os.environ.get("NEXTPNR_ECP5", "/opt/lattice-oss/bin/nextpnr-ecp5")
ECPPACK = os.environ.get("ECPPACK", "/opt/lattice-oss/bin/ecppack")
DEVN = {"12k": "LFE5U-12F", "25k": "LFE5U-25F", "45k": "LFE5U-45F", "85k": "LFE5U-85F", "um-25k": "LFE5UM-25F", "um-45k": "LFE5UM-45F", "um-85k": "LFE5UM-85F",
        "um5g-25k": "LFE5UM5G-25F", "um5g-45k": "LFE5UM5G-45F", "um5g-85k": "LFE5UM5G-85F"}
W = os.path.realpath(sys.argv[1])
PHASE = sys.argv[2]
RE = re.compile(sys.argv[3] if len(sys.argv) > 3 else ".")
os.makedirs(W, exist_ok=True)
TSV = os.path.join(W, "prims.tsv")
lock = threading.Lock()


def out(*row):
    with lock:
        open(TSV, "a").write("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in row) + "\n")
        print(*row, sep=" | ", flush=True)


def gate(mb):
    g = os.environ.get("MEMGATE")
    if g:
        subprocess.run(["bash", g, str(mb)])


def sh(cmd, cwd=None, log=None, timeout=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, errors="replace")
    except subprocess.TimeoutExpired:
        return 124, f"timeout {timeout} s"
    if log:
        open(log, "w").write(p.stdout)
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    return p.returncode, (lines[-1] if lines else "")


def prepare(name):
    """design dir of a case: returns (dir, build dir, device, package)"""
    src = os.path.join(HERE, "prims", name + ".v")
    text = open(src).read()
    m = re.search(r"(?m)^// device: (\S+) (\S+)", text)
    if not m and "device: um-25k" in text:
        dev, pkg = "um-25k", "CABGA381"
    else:
        dev, pkg = (m.group(1), m.group(2)) if m else ("25k", "CABGA256")
    C = os.path.join(W, name)
    D = os.path.join(C, "d")
    shutil.rmtree(C, ignore_errors=True)
    os.makedirs(D)
    shutil.copy(src, D)
    speed = "8" if dev.startswith("um5g") else "6"
    open(os.path.join(D, "design.cfg"), "w").write(f'TOP=top\nFREQ=25\nSRCS="{name}.v"\nCLK=clk\nFAMILY=ecp5\nDEVICE={dev}\nPACKAGE={pkg}\nSPEED={speed}\nCHECK_RST=1\n')
    sh(["yosys", "-q", "-p", f"read_verilog {name}.v; hierarchy -top top; proc; write_json ports.json"], cwd=D, log=os.path.join(C, "ports.log"))
    iodb = f"{TRELLIS}/database/ECP5/{DEVN[dev]}/iodb.json"
    fixed = {}
    for p in re.finditer(r"(?m)^// pin:[ 	]+(\S+)[ 	]+(\S+)(?:[ 	]+(\S+))?", text):
        fixed[p.group(1)] = (p.group(2), p.group(3) or "LVCMOS33")
    pio = json.load(open(iodb))["packages"][pkg]
    key = lambda p: (re.sub(r"\d+", "", p), int(re.sub(r"\D", "", p) or 0))
    free = [p for p in sorted(pio, key=key) if p not in {v[0] for v in fixed.values()}]
    if not os.path.exists(os.path.join(D, "ports.json")):
        raise RuntimeError("ports: " + open(os.path.join(C, "ports.log")).read()[-200:])
    ports = json.load(open(os.path.join(D, "ports.json")))["modules"]["top"]["ports"]
    bits = []
    for n, p in ports.items():
        bits += [n if len(p["bits"]) == 1 else f"{n}[{i}]" for i in range(len(p["bits"]))]
    lpf = []
    for b in sorted(bits, key=lambda x: x != "clk"):
        site, typ = fixed.get(b, (None, "LVCMOS33"))
        if site is None:
            site = free.pop(0)
        lpf.append(f'LOCATE COMP "{b}" SITE "{site}";\nIOBUF PORT "{b}" IO_TYPE={typ};')
    open(os.path.join(D, "pins.lpf"), "w").write("\n".join(lpf) + "\n")
    os.remove(os.path.join(D, "ports.json"))
    return C, D, dev, pkg


def build(name):
    C, D, dev, pkg = prepare(name)
    B = os.path.join(C, "b")
    os.makedirs(B)
    S = os.path.join(B, "syn.json")
    t = time.time()
    rc, l = sh(["bash", f"{ROOT}/scripts/synth.sh", D, S, "yosys"], log=os.path.join(C, "synth.log"))
    if rc:
        y = open(os.path.join(C, "synth.log"), errors="replace").read()
        err = re.findall(r"(?m)^ERROR: .*$", y)
        return C, D, B, S, ("YOSYS FAIL", (err[-1] if err else l)[:220], "")
    speed = "8" if dev.startswith("um5g") else "6"
    rc, l = sh([NP, f"--{dev}", "--package", pkg, "--speed", speed, "--lpf", f"{D}/pins.lpf", "--json", S, "--textcfg", "design.config", "--write", "routed.json", "--seed", "1", "--freq", "25", "--timing-allow-fail", "--log", "np.log"], cwd=B)
    log = open(os.path.join(B, "np.log"), errors="replace").read() if os.path.exists(os.path.join(B, "np.log")) else ""
    if rc:
        err = re.findall(r"(?m)^ERROR: .*$", log)
        return C, D, B, S, ("NEXTPNR FAIL", (err[-1] if err else f"rc {rc}: {l}")[:220], "")
    rc, l = sh([ECPPACK, "design.config", "design.bit"], cwd=B)
    if rc:
        return C, D, B, S, ("ECPPACK FAIL", l[:220], "")
    util = re.findall(r"Info:\s+(\w+):\s+(\d+)/\s*\d+", log)
    u = {k: v for k, v in dict(util).items() if v != "0" and k not in ("TRELLIS_IO", "TRELLIS_COMB", "TRELLIS_FF", "TRELLIS_RAMW")}
    warn = [x for x in re.findall(r"(?m)^Warning: (.*)$", log) if "unconstrained" not in x and "Max frequency" not in x]
    return C, D, B, S, ("BUILT", " ".join(f"{k}={v}" for k, v in u.items()), (warn[0][:120] if warn else ""))


def one(name):
    t0 = time.time()
    gate(800)
    try:
        C, D, B, S, st = build(name)
    except Exception as e:
        out(name, PHASE, "HARNESS ERROR", repr(e)[:200])
        return
    if st[0] != "BUILT" or PHASE == "build":
        out(name, PHASE, *st)
        return
    gate(1300)
    c = sh(["bash", f"{ROOT}/scripts/check.sh", D, f"{B}/design.bit", f"{C}/chk"])[1][:220]
    gate(1300)
    e = sh(["bash", f"{ROOT}/scripts/equiv_ecp5.sh", D, S, f"{B}/routed.json", f"{B}/design.bit", f"{C}/eq"])[1][:320]
    out(name, PHASE, *st, c, e, f"{time.time() - t0:.0f}s")


def planted(job):
    """a planted error in the bitstream of an already built case (phase all): the text configuration changed (scripts/mutate_ecp5.py), or a pin swapped in the netlist before place and route
    (net:<cell type>:<pin>:<pin>[:n]: an error the configuration cannot express because no such arc exists). Compared with the correct design and netlist. Both checks should fail."""
    name, kind = job
    C = os.path.join(W, name)
    D, B = os.path.join(C, "d"), os.path.join(C, "b")
    M = os.path.join(C, "m_" + re.sub(r"\W", "_", kind))
    if not os.path.exists(f"{B}/design.bit"):
        return out(name, "planted", kind, "NOT BUILT")
    shutil.rmtree(M, ignore_errors=True)
    os.makedirs(M)
    routed = f"{B}/routed.json"
    gate(1300)
    if kind.startswith("net:"):
        rc, note = sh(["python3", os.path.join(HERE, "netmut.py"), f"{B}/syn.json", f"{M}/syn.json"] + kind.split(":")[1:])
        if rc:
            return out(name, "planted", kind, "NO MUTATION", note[:160])
        dev, pkg = design_part(D)
        speed = "8" if dev.startswith("um5g") else "6"
        rc, l = sh([NP, f"--{dev}", "--package", pkg, "--speed", speed, "--lpf", f"{D}/pins.lpf", "--json", f"{M}/syn.json", "--textcfg", "design.config", "--write", "routed.json", "--seed", "1", "--freq", "25", "--timing-allow-fail", "--log", "np.log"], cwd=M)
        if rc:
            return out(name, "planted", kind, "NEXTPNR FAIL", note[:100], l[:100])
        routed = f"{M}/routed.json"
    else:
        rc, note = sh(["python3", f"{ROOT}/scripts/mutate_ecp5.py", f"{B}/design.config", f"{M}/design.config", kind])
        if rc:
            return out(name, "planted", kind, "NO MUTATION", note[:160])
    rc, l = sh([ECPPACK, f"{M}/design.config", f"{M}/design.bit"])
    if rc:
        return out(name, "planted", kind, "DOES NOT PACK", note[:100], l[:100])
    c = sh(["bash", f"{ROOT}/scripts/check.sh", D, f"{M}/design.bit", f"{M}/chk"])[1][:170]
    gate(1300)
    e = sh(["bash", f"{ROOT}/scripts/equiv_ecp5.sh", D, f"{B}/syn.json", routed, f"{M}/design.bit", f"{M}/eq"])[1][:240]
    out(name, "planted", kind, note[:110], c, e)
    shutil.rmtree(M, ignore_errors=True)


def design_part(D):
    t = open(os.path.join(D, "design.cfg")).read()
    return re.search(r"DEVICE=(\S+)", t).group(1), re.search(r"PACKAGE=(\S+)", t).group(1)


def main():
    cases = sorted(f[:-2] for f in os.listdir(os.path.join(HERE, "prims")) if f.endswith(".v"))
    cases = [c for c in cases if RE.search(c)]
    if PHASE == "planted":
        jobs = []
        for line in open(os.path.join(HERE, "planted.txt")):
            t = line.split("#")[0].split()
            if t and RE.search(t[0]):
                jobs += [(t[0], k) for k in t[1:]]
        with ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as ex:
            list(ex.map(planted, jobs))
        return
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "2"))) as ex:
        list(ex.map(one, cases))


main()
