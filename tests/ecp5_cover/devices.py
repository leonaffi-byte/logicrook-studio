#!/usr/bin/env python3
# devices.py <work dir> <phase> [regex]   (WSL) the ECP5 device matrix: every die, package and speed grade that Trellis and nextpnr-ecp5 have.
# Results: <work dir>/devices.tsv, one line per job, appended; a job already in the file is skipped, so a killed run can be restarted.
#   list      prints the matrix, runs nothing
#   pkg       crc8_ecp5 on every die, package and speed grade: nextpnr, ecppack. At the first grade also check.sh and equiv_ecp5.sh: every package of 12k, 25k, 45k, CABGA381 of the others.
#   timer     every die and grade, representative package CABGA381: crc8_ecp5, and on one die of each size + the 5G parts fir_ecp5 and rv32i_ecp5: tools/ecp5_time.py
#             against nextpnr (fmax, critical path, arrival at every endpoint), --speed as built.
#   large     every part at its first grade, CABGA381: fir_ecp5 and rv32i_ecp5 through scripts/build.sh, check.sh and formal_ecp5.sh (rv1_ecp5 on one part of each die size).
#   fill      each die size: multi_rv with enough cores for about half of the die: build, timer, check; formal only with FILL_FORMAL=1.
# Env: MEMGATE (a memgate.sh, called with the MB of a job before it starts), JOBS (default 3). Memory per job (MB): the MEM table, measured in this stream's runs.
import json, os, re, resource, shutil, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

resource.setrlimit(resource.RLIMIT_CORE, (1, 1))	# no crash dumps: a limit of 0 does not stop the WSL crash handler
HERE = os.path.dirname(os.path.realpath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, "..", ".."))
TRELLIS = os.environ.get("TRELLIS", "/root/lattice/prjtrellis")
NP = os.environ.get("NEXTPNR_ECP5", "/opt/lattice-oss/bin/nextpnr-ecp5")
ECPPACK = os.environ.get("ECPPACK", "/opt/lattice-oss/bin/ecppack")
DEV = {"12k": "LFE5U-12F", "25k": "LFE5U-25F", "45k": "LFE5U-45F", "85k": "LFE5U-85F", "um-25k": "LFE5UM-25F", "um-45k": "LFE5UM-45F", "um-85k": "LFE5UM-85F",
       "um5g-25k": "LFE5UM5G-25F", "um5g-45k": "LFE5UM5G-45F", "um5g-85k": "LFE5UM5G-85F"}
MEM = {"12k": 1300, "25k": 1300, "45k": 2500, "85k": 4000}	# timer, check, a small formal: Trellis' routing graph
CORES = {"12k": 2, "25k": 4, "45k": 7, "85k": 12}


def size(dev):
    return dev.split("-")[-1]


def speeds(dev):
    return ["8"] if dev.startswith("um5g") else ["6", "7", "8"]


def packages(dev):
    return sorted(json.load(open(f"{TRELLIS}/database/ECP5/{DEV[dev]}/iodb.json"))["packages"])


W = os.path.realpath(sys.argv[1])
PHASE = sys.argv[2]
RE = re.compile(sys.argv[3] if len(sys.argv) > 3 else ".")
os.makedirs(W, exist_ok=True)
TSV = os.path.join(W, "devices.tsv")
done = set()
if os.path.exists(TSV):
    done = {tuple(l.split("\t")[:5]) for l in open(TSV) if l.strip()}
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
    """runs a command list; (rc, last line of its output)"""
    try:
        p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, errors="replace")
    except subprocess.TimeoutExpired:
        return 124, f"timeout {timeout} s"
    if log:
        open(log, "w").write(p.stdout)
    lines = [l for l in p.stdout.splitlines() if l.strip()]
    return p.returncode, (lines[-1] if lines else "")


def design_dir(name, design, dev, pkg, speed, cores=None):
    """a design dir for one part: sources of designs/<design> with its own design.cfg and pins.lpf. ../../lib: check.sh, synth.sh look for the firmware there"""
    C = os.path.join(W, "j", name)
    shutil.rmtree(C, ignore_errors=True)
    os.makedirs(C)
    lib = os.path.join(W, "lib")
    if not os.path.exists(lib):
        try:
            os.symlink(os.path.join(ROOT, "lib"), lib)
        except FileExistsError:
            pass
    D0 = os.path.join(ROOT, "designs", design)
    cfg = {}
    for f in os.listdir(D0):
        if f not in ("pins.lpf", "design.cfg", "build") and os.path.isfile(os.path.join(D0, f)):
            shutil.copy(os.path.join(D0, f), C)
    text = open(os.path.join(D0, "design.cfg")).read()
    for k, v in (("DEVICE", dev), ("PACKAGE", pkg), ("SPEED", speed)):
        text = re.sub(rf"(?m)^{k}=.*$", f"{k}={v}", text)
    text = re.sub(r"(?m)^DIA_PART=.*$", "", text)
    open(os.path.join(C, "design.cfg"), "w").write(text)
    if cores:
        p = os.path.join(C, "multi_rv2.v")
        s = open(p).read()	# read before open(p, "w") truncates it
        open(p, "w").write(re.sub(r"`define NCORES \d+", f"`define NCORES {cores}", s))
    top = re.search(r"(?m)^TOP=(\S+)", text).group(1)
    clk = re.search(r"(?m)^CLK=(\S+)", text).group(1)
    srcs = re.search(r'(?m)^SRCS="(.*)"', text).group(1)
    rc, l = sh(["yosys", "-q", "-p", f"read_verilog -I../../lib/fw {srcs}; hierarchy -top {top}; proc; write_json ports.json"], cwd=C)
    if rc:
        raise RuntimeError("ports: " + l)
    p = subprocess.run(["python3", f"{ROOT}/scripts/ecp5_pins.py", "ports.json", top, f"{TRELLIS}/database/ECP5/{DEV[dev]}/iodb.json", pkg, clk], cwd=C, stdout=subprocess.PIPE, errors="replace")
    if p.returncode:
        raise RuntimeError("pins")
    open(os.path.join(C, "pins.lpf"), "w").write(p.stdout)
    os.remove(os.path.join(C, "ports.json"))
    return C, top, re.search(r"(?m)^FREQ=(\S+)", text).group(1)


def synth(design, cores=None):
    """one netlist per design: synth_ecp5 does not depend on the part"""
    key = design + (f"_{cores}" if cores else "")
    J = os.path.join(W, "syn", key + ".json")
    with lock:
        ev = EV.setdefault(key, threading.Event())
        first = not getattr(ev, "started", False)
        ev.started = True
    if first:
        if not os.path.exists(J):
            os.makedirs(os.path.dirname(J), exist_ok=True)
            C, _, _ = design_dir("syn_" + key, design, "25k", "CABGA381", "6", cores)
            rc, l = sh(["bash", f"{ROOT}/scripts/synth.sh", C, J + ".tmp", "yosys"], log=J + ".log")
            if rc:
                ev.set()
                raise RuntimeError("synth: " + l)
            os.rename(J + ".tmp", J)
            shutil.rmtree(C)
        ev.set()
    ev.wait()
    return J


EV = {}


def nextpnr(C, J, dev, pkg, speed, freq, seed=1, report=False):
    cmd = [NP, f"--{dev}", "--package", pkg, "--speed", speed, "--lpf", "pins.lpf", "--json", J, "--textcfg", "design.config", "--write", "routed.json", "--seed", str(seed), "--freq", freq,
           "--timing-allow-fail", "--log", "np.log"]
    if report:
        cmd += ["--report", "report.json", "--detailed-timing-report"]
    t = time.time()
    rc, l = sh(cmd, cwd=C)
    t = time.time() - t
    log = open(os.path.join(C, "np.log"), errors="replace").read() if os.path.exists(os.path.join(C, "np.log")) else ""
    fmax = re.findall(r"Max frequency for clock.*?: ([\d.]+) MHz", log)
    if rc:
        err = re.findall(r"(?m)^ERROR: .*$", log)
        return None, t, (err[-1] if err else l)
    rc, l = sh([ECPPACK, "design.config", "design.bit"], cwd=C)
    if rc:
        return None, t, "ecppack: " + l
    return (fmax[-1] if fmax else "NA"), t, ""


def check(C):
    return sh(["bash", f"{ROOT}/scripts/check.sh", C, os.path.join(C, "design.bit"), os.path.join(C, "chk")])[1][:120]


def formal(C, J):
    return sh(["bash", f"{ROOT}/scripts/equiv_ecp5.sh", C, J, os.path.join(C, "routed.json"), os.path.join(C, "design.bit"), os.path.join(C, "eq")])[1][:220]


def timer(C, speed):
    """the timer against nextpnr: fmax, critical path, endpoints. (fmax of the timer, one line)"""
    rc, l = sh(["python3", f"{ROOT}/tools/ecp5_time.py", "--speed", speed, "--config", "design.config", "--json", "t.json", "--stats", "design.bit"], cwd=C, log=os.path.join(C, "t.txt"))
    if rc:
        return "NA", "timer failed: " + l
    r1, a = sh(["python3", f"{ROOT}/tests/ecp5_time/compare.py", "t.json", "np.log", "x"], cwd=C)
    with open(os.path.join(C, "cmp.txt"), "w") as f:
        subprocess.run(["python3", f"{ROOT}/tests/ecp5_time/compare.py", "t.json", "np.log", "x"], cwd=C, stdout=f, stderr=subprocess.STDOUT)
    first = open(os.path.join(C, "cmp.txt")).read().splitlines()
    r2, b = sh(["python3", f"{ROOT}/tests/ecp5_time/endpoints.py", "report.json", "routed.json", "t.json", "x"], cwd=C, log=os.path.join(C, "end.txt"))
    e = open(os.path.join(C, "end.txt")).read().splitlines()
    m = json.load(open(os.path.join(C, "t.json")))
    return m.get("worst_mhz"), f"{'MATCH' if not r1 and not r2 else 'DIFF'}; {first[0] if first else ''}; {e[0] if e else ''}"


def clean(C, keep=()):
    for f in os.listdir(C):
        p = os.path.join(C, f)
        if f not in keep:
            shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)


def job(key, fn):
    if RE.search("/".join(key)) is None or key in done:
        return
    try:
        fn()
    except Exception as e:
        out(*key, "ERROR", repr(e)[:300])


def j_pkg(dev, pkg, speed, first):
    def run():
        key = ("pkg", dev, pkg, speed, "crc8_ecp5")
        J = synth("crc8_ecp5")
        name = f"pkg_{dev}_{pkg}_{speed}"
        C, top, freq = design_dir(name, "crc8_ecp5", dev, pkg, speed)
        gate(800)
        f, t, err = nextpnr(C, J, dev, pkg, speed, freq)
        if f is None:
            out(*key, "NOBUILD", err[:200])
            return
        c = e = "-"
        if first:
            gate(MEM[size(dev)])
            c = check(C)
            e = formal(C, J)
        out(*key, "BUILT", f, f"{t:.0f}s", c, e)
        shutil.rmtree(C)
    return run


def j_timer(dev, pkg, speed, design):
    def run():
        key = ("timer", dev, pkg, speed, design)
        J = synth(design)
        name = f"tm_{dev}_{speed}_{design}"
        C, top, freq = design_dir(name, design, dev, pkg, speed)
        gate(1000)
        f, t, err = nextpnr(C, J, dev, pkg, speed, freq, report=True)
        if f is None:
            out(*key, "NOBUILD", err[:200])
            return
        gate(MEM[size(dev)])
        m, line = timer(C, speed)
        out(*key, f, m, line)
        clean(C, ("cmp.txt", "end.txt", "t.txt", "np.log"))
    return run


def j_large(dev, pkg, speed, design):
    def run():
        key = ("large", dev, pkg, speed, design)
        C, top, freq = design_dir(f"lg_{dev}_{design}", design, dev, pkg, speed)
        extra = 500 if design in ("fir_ecp5", "rv32i_ecp5") else 2500
        gate(MEM[size(dev)] + extra)
        env = dict(os.environ, SEEDN="1", SYN_CACHE="")
        p = subprocess.run(["bash", f"{ROOT}/scripts/build.sh", C, os.path.join(C, "b")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, errors="replace")
        open(os.path.join(C, "build.log"), "w").write(p.stdout)
        if p.returncode:
            out(*key, "NOBUILD", p.stdout.splitlines()[-1][:200] if p.stdout else "")
            return
        fmax = open(os.path.join(C, "b", "best.txt")).read().split("nextpnr=")[-1].split()[0]
        tm = open(os.path.join(C, "b", "timer.txt")).read().strip() if os.path.exists(os.path.join(C, "b", "timer.txt")) else "NA"
        c = sh(["bash", f"{ROOT}/scripts/check.sh", C, os.path.join(C, "b", "design.bit"), os.path.join(C, "chk")])[1][:120]
        e = sh(["bash", f"{ROOT}/scripts/formal_ecp5.sh", C, os.path.join(C, "b")])[1][:220]
        out(*key, "BUILT", fmax, tm, c, e)
        shutil.rmtree(C)
    return run


def j_fill(dev, pkg, speed):
    def run():
        cores = CORES[size(dev)]
        key = ("fill", dev, pkg, speed, f"multi_rv{cores}")
        J = synth("multi_rv2_ecp5", cores)
        C, top, freq = design_dir(f"fill_{dev}", "multi_rv2_ecp5", dev, pkg, speed, cores)
        gate(1000 + 500 * cores)
        f, t, err = nextpnr(C, J, dev, pkg, speed, freq)
        if f is None:
            out(*key, "NOBUILD", err[:200])
            return
        log = open(os.path.join(C, "np.log"), errors="replace").read()
        util = re.findall(r"Info:\s+TRELLIS_COMB:\s+(\d+)/\s*(\d+)\s+(\d+)%", log)
        rc, l = sh(["python3", f"{ROOT}/tools/ecp5_time.py", "--mhz", "--speed", speed, "--config", "design.config", "design.bit"], cwd=C)
        c = "-"
        e = "-"
        gate(MEM[size(dev)] + 500 * cores)
        c = check(C)
		# formal only on request: about 3 GB per CPU pair measured on 25k
        if os.environ.get("FILL_FORMAL"):
            gate(3500 * cores)
            e = formal(C, J)
        out(*key, "BUILT", f, f"{t:.0f}s", f"timer {l}", f"LUT {util[-1] if util else '?'}", c, e)
        clean(C, ("np.log", "design.bit", "design.config"))
    return run


def main():
    jobs = []
    if PHASE == "list":
        n = 0
        for d in DEV:
            print(d, DEV[d], packages(d), speeds(d))
            n += len(packages(d)) * len(speeds(d))
        print(n, "die, package and grade combinations")
        return
    if PHASE == "pkg":
        for d in DEV:
            for p in packages(d):
                for i, s in enumerate(speeds(d)):
                    # check and formal: first grade of each package on the plain dies up to 45k, CABGA381 otherwise: the 85k takes about 4 GB each, and a UM die has the fabric of its plain die
                    jobs.append((("pkg", d, p, s, "crc8_ecp5"), j_pkg(d, p, s, i == 0 and (p == "CABGA381" or (size(d) != "85k" and not d.startswith("um"))))))
    elif PHASE == "timer":
        for d in DEV:
            for s in speeds(d):
                ds = ["crc8_ecp5"]
                if d in ("12k", "25k", "45k", "85k", "um5g-25k", "um5g-45k", "um5g-85k"):
                    ds += ["fir_ecp5", "rv32i_ecp5"]
                for x in ds:
                    jobs.append((("timer", d, "CABGA381", s, x), j_timer(d, "CABGA381", s, x)))
    elif PHASE == "large":
        for d in DEV:
            ds = ["fir_ecp5", "rv32i_ecp5"]
            if d in ("12k", "45k", "85k"):
                ds.append("rv1_ecp5")
            for x in ds:
                jobs.append((("large", d, "CABGA381", speeds(d)[0], x), j_large(d, "CABGA381", speeds(d)[0], x)))
    elif PHASE == "fill":
        for d in ("12k", "25k", "45k", "85k"):
            jobs.append((("fill", d, "CABGA381", "6", f"multi_rv{CORES[d]}"), j_fill(d, "CABGA381", "6")))
    else:
        sys.exit("unknown phase " + PHASE)
    jobs.sort(key=lambda j: (j[0][4] == "rv1_ecp5", MEM[size(j[0][1])]))	# small jobs first: a big one waits for memory and would hold up the rest
    with ThreadPoolExecutor(int(os.environ.get("JOBS", "3"))) as ex:
        for key, fn in jobs:
            ex.submit(job, key, fn)


main()
