#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Verilog to a Cyclone 10 LP RBF with open tools only. Linux or WSL.

  open_intel.py setup --work DIR [--jobs N]
  open_intel.py build --work DIR --device 10CL016YU256C8G --top TOP
                      --pins PINS.tsv --out FILE.rbf [--attempt N]
                      SOURCE.v [SOURCE.v ...]

The c10lp project supplies the bit database, placer glue, assembler and
decoder. Revisions are pinned in lib/open_intel_lock.tsv. Setup downloads and
builds them in DIR. They are separate GPL-3.0 and ISC programs and are never
copied into this repository. Quartus is never called.

PINS.tsv holds one "port<TAB>pin" line for each port bit, such as
"count[3]<TAB>PIN_T2". lib/open_intel_pins.tsv lists the accepted pins.

The source is first rewritten so that every register starts at 0, as the device
does. Memories and multipliers become plain logic. Placement is then tried in
several fixed areas of the die, up to four at once. The first one that is
certified is kept, and the others are stopped. When a design fits more than one
area, the choice can depend on the load of the computer. The report gives the
number as "attempt", and --attempt builds that one again.

A build succeeds only when all of these pass. No image is written otherwise.
  1. the rewritten design is proven equivalent to the source
  2. upstream strict mode certifies every routing switch
  3. the image decodes completely and the decoded netlist matches synthesis
  4. the synthesized netlist is proven equivalent to the rewritten design
  5. the decoded netlist matches the source in a random simulation
  6. the RBF length and every checked frame CRC are right
"""
import argparse
import csv
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_tristate

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "lib/open_intel_lock.tsv"
PARTS = ROOT / "lib/open_intel_parts.tsv"
PINS = ROOT / "lib/open_intel_pins.tsv"
TOP = "logicrook_c10lp"
CYCLES = 20000
# Writable memory becomes registers and read-only memory becomes logic.
RAM_BITS, ROM_BITS = 128, 4096
# Placement areas (x0,y0,x1,y1, tried in turn when separated by ";") and
# whether clock enables are built as logic. The first is the upstream default.
# The others are areas where the pinned c10lp data certifies most connections.
ATTEMPTS = (
    ("4,5,8,8;5,6,7,7;3,4,9,9;2,3,10,10", False),
    ("5,9,6,11", False), ("4,8,7,11", False), ("8,8,9,10", False),
    ("4,8,7,11", True), ("4,8,9,13", True), ("4,8,9,13", False),
    ("4,5,8,8;5,6,7,7;3,4,9,9;2,3,10,10", True),
)
PARALLEL = 4
ATTEMPT_SECONDS = 600
HEAD_START = 2.5  # seconds for the first area alone
# Yosys 0.70 stores an empty derived dffeas in its JSON. Without this change
# the upstream proof loads that stub instead of the register model.
PROOF = "flow/snetlist.py"
PROOF_OLD = 'load = (f"read_json out/{top}.json; read_verilog'
PROOF_NEW = ('load = (f"read_json out/{top}.json; delete =*paramod*; '
             'read_verilog')


EQUIV = ("design -copy-from gold -as gold gold; "
         "design -copy-from gate -as gate gate; "
         "equiv_make gold gate equiv; hierarchy -top equiv; async2sync; "
         "opt_clean; equiv_simple -seq 10; equiv_induct -seq 10; "
         "equiv_status -assert")


def table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = (line for line in stream if not line.startswith("#"))
        return list(csv.DictReader(rows, delimiter="\t"))


def environment():
    """Strict whole-die mode, with inherited c10lp and Quartus settings off."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("C10LP_", "NPNR_", "QUARTUS"))}
    env["PATH"] = os.pathsep.join(
        part for part in env.get("PATH", "").split(os.pathsep)
        if "quartus" not in part.lower())
    env.update(C10LP_GOALD="1", QUARTUS_BIN="/nonexistent/quartus",
               C10LP_CORPUS="/nonexistent/corpus", NPNR_PAR="2")
    return env


def run(command, cwd=None, log=None, env=None):
    result = subprocess.run([str(item) for item in command], cwd=cwd,
                            env=env or environment(), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log:
        with log.open("a", encoding="utf-8") as stream:
            stream.write(result.stdout)
    if result.returncode:
        raise SystemExit(f"FAILED: {command[0]}\n{result.stdout[-2500:]}")
    return result.stdout


def check_yosys():
    """Older synth_intel releases reject the options c10lp passes."""
    text = run(["yosys", "-V"])
    match = re.match(r"Yosys (\d+)\.(\d+)", text)
    if not match or tuple(map(int, match.groups())) < (0, 66):
        raise SystemExit("Yosys 0.66 or newer is needed, found "
                         + text.strip())


def checkout(path, url, revision):
    if not path.exists():
        run(["git", "clone", "--filter=blob:none", "--no-checkout", url, path])
        run(["git", "-C", path, "checkout", "--detach", revision])
        run(["git", "-C", path, "submodule", "update", "--init",
             "--recursive"])
    head = run(["git", "-C", path, "rev-parse", "HEAD"]).strip()
    if head != revision:
        raise SystemExit(f"{path} is at {head}, expected {revision}")


def setup(args):
    for tool in ("git", "cmake", "ninja", "g++", "make", "yosys", "iverilog"):
        if not shutil.which(tool):
            raise SystemExit(f"Missing tool: {tool}")
    check_yosys()
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    log = work / "setup.log"
    lock = {row["name"]: row for row in table(LOCK)}
    c10lp, pnr = work / "c10lp", work / "nextpnr"
    checkout(c10lp, lock["c10lp"]["url"], lock["c10lp"]["revision"])
    checkout(pnr, lock["nextpnr"]["url"], lock["nextpnr"]["revision"])

    proof = c10lp / PROOF
    text = proof.read_text(encoding="utf-8")
    if PROOF_NEW not in text:
        if text.count(PROOF_OLD) != 1:
            raise SystemExit(f"Unexpected source in {proof}")
        proof.write_text(text.replace(PROOF_OLD, PROOF_NEW), encoding="utf-8")

    link = pnr / "himbaechel/uarch/c10lp"
    if not link.is_symlink():
        run(["git", "-C", pnr, "apply", c10lp / "nextpnr/route-caps.patch"])
        link.symlink_to(c10lp / "nextpnr/uarch")
    listing = pnr / "himbaechel/CMakeLists.txt"
    text = listing.read_text(encoding="utf-8")
    if " c10lp)" not in text:
        text, count = re.subn(r"(?m)^(\s*set\(HIMBAECHEL_UARCHES .*)\)$",
                              r"\1 c10lp)", text)
        if count != 1:
            raise SystemExit("Unexpected nextpnr architecture list")
        listing.write_text(text, encoding="utf-8")

    build = pnr / "build"
    run(["cmake", "-G", "Ninja", "-S", pnr, "-B", build, "-DARCH=himbaechel",
         "-DHIMBAECHEL_UARCH=c10lp", "-DCMAKE_BUILD_TYPE=Release"], log=log)
    run(["ninja", "-C", build, "-j", args.jobs, "nextpnr-himbaechel",
         "bbasm"], log=log)
    run(["make", "baseline"], c10lp, log)
    run(["make", "strict-db"], c10lp, log)
    run([sys.executable, "flow/sdecode.py", "build"], c10lp, log,
        dict(environment(), JOBS=str(args.jobs)))
    print(f"Ready: {work}")


def find_part(name):
    wanted = name.upper()
    for row in table(PARTS):
        if row["code"] == wanted:
            return row
    raise SystemExit(f"Unsupported device: {name}")


def read_pins(path):
    pins = {}
    for number, line in enumerate(path.read_text(encoding="utf-8")
                                  .splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 2:
            raise SystemExit(f"{path}:{number}: expected a port and a pin")
        port, pin = fields[0], fields[1].upper()
        if port in pins:
            raise SystemExit(f"{path}:{number}: port {port} is repeated")
        pins[port] = pin if pin.startswith("PIN_") else "PIN_" + pin
    return pins


def bits_of(value, width):
    """A Yosys JSON parameter as a list of bit characters, lowest first."""
    text = value if isinstance(value, str) else format(value, f"0{width}b")
    return list(reversed(text.zfill(width)))[:width]


def reader(sources):
    return "; ".join(
        f"read_verilog {'-sv ' if path.suffix.lower() == '.sv' else ''}"
        f'"{path}"' for path in sources)


def normalize(sources, top, folder):
    """Rewrite the source for this device and prove the result equivalent.

    Returns the ports and the clock bits. Registers without a start value get
    their reset value or 0. zinit then inverts registers that start at 1.
    """
    raw, ready = folder / "raw.json", folder / "ready.json"
    load = (f"{reader(sources)}; hierarchy -check -top {top}; proc; flatten; "
            "opt_clean; memory_collect")
    run(["yosys", "-q", "-p", f"{load}; write_json {raw}"], folder)
    module = json.loads(raw.read_text(encoding="utf-8"))["modules"][top]
    try:
        # Yosys turns the z of a source into a driven level without a message.
        open_tristate.resolve("yosys", folder, reader(sources).split("; "), top, outputs=False)
    except ValueError as error:
        raise SystemExit(str(error)) from error
    sizes = {True: 0, False: 0}
    for name, cell in module["cells"].items():
        kind, value = cell["type"], cell["parameters"]
        if "latch" in kind or kind == "$sr":
            raise SystemExit(f"Latch {name} is not supported")
        if kind == "$tribuf":
            raise SystemExit("Tri-state outputs are not supported")
        if kind.startswith("$mem"):
            number = {key: int(value[key], 2) for key in
                      ("SIZE", "WIDTH", "WR_PORTS")}
            sizes[number["WR_PORTS"] > 0] += number["SIZE"] * number["WIDTH"]
    if sizes[True] > RAM_BITS:
        raise SystemExit(f"Memory of {sizes[True]} bits is not supported. "
                         f"The limit is {RAM_BITS} bits, built from registers")
    if sizes[False] > ROM_BITS:
        raise SystemExit(f"Memory of {sizes[False]} read-only bits is not "
                         f"supported. The limit is {ROM_BITS} bits")
    plain = f"{load}; memory_map; opt_clean"
    # Upstream would send a multiply operator to a hardware multiplier, which
    # strict mode refuses.
    if any(cell["type"] in ("$mul", "$macc", "$macc_v2")
           for cell in module["cells"].values()):
        plain += "; techmap; opt_clean"
    run(["yosys", "-q", "-p", f"{plain}; write_json {raw}"], folder)
    data = json.loads(raw.read_text(encoding="utf-8"))
    module = data["modules"][top]

    start, clocks = {}, set()
    for net in module["netnames"].values():
        init = net.get("attributes", {}).get("init")
        if init is not None:
            for bit, value in zip(net["bits"], bits_of(init, len(net["bits"]))):
                if value in "01":
                    start[bit] = value
    # Upstream cannot assemble a design without a register.
    if not any("Q" in cell["connections"] for cell in module["cells"].values()):
        raise SystemExit("The design needs a clock and at least one register")
    for name, cell in module["cells"].items():
        links, value = cell["connections"], cell["parameters"]
        if "Q" not in links or not ("CLK" in links or "C" in links):
            continue
        clock = links.get("CLK", links.get("C"))[0]
        falling = (int(str(value["CLK_POLARITY"]), 2) == 0
                   if "CLK_POLARITY" in value
                   else re.match(r"\$_[A-Z]*?DFF[A-Z]*_N", cell["type"]))
        if falling:
            raise SystemExit("Registers on a falling clock edge are not "
                             "supported")
        clocks.add(clock)
        reset = (bits_of(value["ARST_VALUE"], len(links["Q"]))
                 if "ARST_VALUE" in value else ["0"] * len(links["Q"]))
        for bit, level in zip(links["Q"], reset):
            start.setdefault(bit, level if level in "01" else "0")
    for net in module["netnames"].values():
        if any(bit in start for bit in net["bits"]):
            net["attributes"]["init"] = "".join(
                start.get(bit, "x") for bit in reversed(net["bits"]))
    ready.write_text(json.dumps(data), encoding="utf-8")
    result = folder / "normal.v"
    # Simplify first. Otherwise a comparison such as n[0] == 1 later becomes a
    # second name for the register and hides the name the proofs pair by.
    run(["yosys", "-q", "-p", f"read_json {ready}; zinit -all; "
         "opt -nodffe -nosdff; opt_clean; "
         f"write_verilog -noattr {result}"], folder)

    clean = "proc; flatten; opt_clean; splitnets"
    run(["yosys", "-q", "-p",
         f"{plain}; {clean}; rename {top} gold; design -stash gold; "
         f"read_verilog {result}; hierarchy -top {top}; {clean}; "
         f"rename {top} gate; design -stash gate; {EQUIV}"], folder)
    return module["ports"], clocks


def wrapper(ports, pins, top, clocks):
    """Map user port bits to the fixed port names of the upstream flow."""
    known = {row["pin"]: row for row in table(PINS)}
    used, links = {}, []
    expected = set()
    for name, port in ports.items():
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", name):
            raise SystemExit(f"Port name {name} is not supported")
        nets = []
        width = len(port["bits"])
        first = port.get("offset", 0)
        for index in range(first, first + width):
            # Yosys marks single-bit vectors only through their offset.
            bit = name if width == 1 else f"{name}[{index}]"
            expected.add(bit)
            if bit not in pins:
                raise SystemExit(f"No pin for port {bit}")
            row = known.get(pins[bit])
            if row is None:
                raise SystemExit(f"{pins[bit]} is not a supported pin")
            if row["direction"] != port["direction"]:
                raise SystemExit(f"{pins[bit]} is an {row['direction']} pin, "
                                 f"{bit} is {port['direction']}")
            if row["pin"] in used:
                raise SystemExit(f"{row['pin']} is used twice")
            if row["port"] == "K":
                clocks = clocks - {port["bits"][index - first]}
            used[row["pin"]] = row
            nets.append(row["port"])
        if port.get("upto"):
            nets.reverse()
        links.append(f".{name}({{{', '.join(reversed(nets))}}})")
    extra = set(pins) - expected
    if extra:
        raise SystemExit(f"Pins given for unknown ports: {sorted(extra)}")
    if not any(row["direction"] == "output" for row in used.values()):
        raise SystemExit("The design needs one output")
    if "PIN_E2" not in used:
        raise SystemExit("The design needs a clock on PIN_E2")
    if clocks:
        raise SystemExit("Every register needs its clock straight from "
                         "PIN_E2. Use an enable instead of a second clock")
    header = ", ".join(
        f"{row['direction']} wire {row['port']}"
        for row in sorted(used.values(), key=lambda row: row["port"]))
    text = (f"module {TOP}({header});\n  {top} user ({', '.join(links)});\n"
            "endmodule\n")
    return text, {row["port"] for row in used.values()}


def finished(log):
    """The upstream proof line, or None unless every strict check passed."""
    proof = re.search(r"^decompile: (EQUIVALENT .*)$", log, re.M)
    if "STRICT: certified by construction" in log and proof \
            and "STRICT: REFUSED" not in log:
        return proof[1]
    return None


def fit(text, flow, folder, only=None):
    """Try the placement areas side by side. The first certified image wins.

    Which area wins can depend on the load of the computer, so the report
    names it and --attempt repeats that one. The first area starts alone,
    because it is often enough. An area that has routed is being certified,
    which is limited by memory, so the others pause meanwhile."""
    running, results, paused = {}, {}, {}
    waiting = list(range(len(ATTEMPTS))) if only is None else [only]
    start = time.monotonic()

    def signal_all(indices, what):
        for index in indices:
            try:
                os.killpg(running[index][0].pid, what)
            except ProcessLookupError:
                pass
    try:
        while running or waiting:
            now = time.monotonic()
            routed = [index for index in running if
                      (flow / f"out/ypnr_{TOP}_{index}.rbf").exists()]
            if routed:
                fresh = [index for index in running
                         if index not in routed and index not in paused]
                signal_all(fresh, signal.SIGSTOP)
                paused.update(dict.fromkeys(fresh, now))
            else:
                signal_all(paused, signal.SIGCONT)
                for index, since in paused.items():
                    process, log, began = running[index]
                    running[index] = process, log, began + now - since
                paused.clear()
            while waiting and len(running) < PARALLEL and not routed and (
                    not running or now - start > HEAD_START):
                index = waiting.pop(0)
                area, plain_enable = ATTEMPTS[index]
                name = f"{TOP}_{index}"
                source = folder / f"{name}.v"
                source.write_text(text.replace(f"module {TOP}(",
                                               f"module {name}(", 1),
                                  encoding="utf-8")
                # A failed attempt must not leave files for a later step.
                for old in (flow / "out").glob(f"*{name}[._]*"):
                    old.unlink()
                # Give up on a round when six seeds all fail on the same net.
                env = dict(environment(), C10LP_REGIONS=area,
                           C10LP_SEED_EARLY="6")
                if plain_enable:
                    env["C10LP_NO_ENA"] = "1"
                log = folder / f"{name}.log"
                with log.open("w") as stream:
                    running[index] = (subprocess.Popen(
                        [sys.executable, "flow/design.py", source, name,
                         "--strict", "--no-check"], cwd=flow, env=env,
                        stdout=stream, stderr=subprocess.STDOUT,
                        start_new_session=True), log, time.monotonic())
            for index, (process, log, began) in sorted(running.items()):
                if process.poll() is None:
                    if index not in paused and now - began > ATTEMPT_SECONDS:
                        os.killpg(process.pid, signal.SIGKILL)
                    continue
                del running[index]
                paused.pop(index, None)
                output = log.read_text(encoding="utf-8", errors="replace")
                proof = finished(output) if process.returncode == 0 else None
                if proof:
                    return index, proof
                # Its image was refused, so it must not hold up the others.
                (flow / f"out/ypnr_{TOP}_{index}.rbf").unlink(missing_ok=True)
                results[index] = output
            time.sleep(0.1)
        notes = "\n".join(
            f"area {ATTEMPTS[index][0]}: "
            + (output.strip().splitlines() or ["no output"])[-1][:300]
            for index, output in sorted(results.items()))
        raise SystemExit("No strict certificate. The design does not "
                         f"fit the certified routing.\n{notes}")
    finally:
        for process, _log, _began in running.values():
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def prove_source(source, name, netlist, folder, flow):
    """The synthesized cells must match the source, not just the image."""
    # Synthesis can absorb a net and leave its name on an unused wire. Hide
    # those names on both sides. Hiding too much can only fail the proof.
    module = json.loads(netlist.read_text(encoding="utf-8"))["modules"][name]
    driven = {bit for port in module["ports"].values()
              if port["direction"] == "input" for bit in port["bits"]}
    for cell in module["cells"].values():
        for pin in ("q", "combout"):
            driven.update(cell["connections"].get(pin, ()))
    stale = [label for label, net in module["netnames"].items()
             if re.fullmatch(r"[A-Za-z_][\w.]*", label)
             and any(bit not in driven for bit in net["bits"])]
    hide = " ".join(f"w:{label}" for label in stale)
    hide = f"rename -hide {hide}; " if hide else ""
    clean = f"proc; flatten; {hide}opt_clean; splitnets"
    # Same stub as above, removed so the models below are used.
    stub = "delete =*paramod*"
    models = ("read_verilog -overwrite +/intel/cyclone10lp/cells_sim.v; "
              f"read_verilog -overwrite {flow / 'data/dffeas_equiv.v'}")
    run(["yosys", "-q", "-p",
         f"read_verilog {source}; hierarchy -top {name}; {clean}; "
         f"rename {name} gold; design -stash gold; "
         f"read_json {netlist}; {stub}; {models}; hierarchy -top {name}; {clean}; "
         f"rename {name} gate; design -stash gate; "
         f"{EQUIV}"], folder)


def simulate(source, normal, sources, decoded, names, folder):
    """Run the source beside the netlist read back from the RBF.

    A register without a start value is unknown in the source simulation, so
    the image is also compared with the rewritten design, which is never
    unknown. Returns the cycles compared, the cycles that were also compared
    with the source itself, and how often the output was high.
    """
    text = normal.read_text(encoding="utf-8")
    modules = re.findall(r"(?m)^module\s+(\S+?)\s*\(", text)
    changed = folder / "normal_sim.v"
    for module in modules:
        text = re.sub(rf"\b{module}\b(?=\s*\(|\s+user\b)",
                      f"normal_{module}", text)
    changed.write_text(text, encoding="utf-8")
    inputs = sorted(names & {"A", "B", "C", "D"})
    links = ", ".join(f".{name}({name})" for name in inputs + ["K"])
    drive = " ".join(f"if (($random(seed) & 7) == 0) {name} = ~{name};"
                     for name in inputs)
    bench = folder / "bench.v"
    bench.write_text(f"""`timescale 1ns/1ps
module bench;
  reg K = 0; reg A = 0; reg B = 0; reg C = 0; reg D = 0;
  wire want, plain, got;
  integer seed = 32'h10c1016, i, seen = 0, known = 0, high = 0;
  {TOP} rtl({links}, .Q(want));
  normal_{TOP} rewritten({links}, .Q(plain));
  decoded image({links}, .Q(got));
  initial begin
    for (i = 0; i < {CYCLES}; i = i + 1) begin
      {drive}
      #5;
      if (got !== plain || (want !== 1'bx && got !== want)) begin
        $display("MISMATCH %0d", i); $finish;
      end
      if (plain !== 1'bx) begin seen = seen + 1; high = high + plain; end
      if (want !== 1'bx) known = known + 1;
      K = 1; #5; K = 0;
    end
    $display("MATCH %0d %0d %0d", seen, known, high);
    $finish;
  end
endmodule
""", encoding="utf-8")
    program = folder / "bench.vvp"
    run(["iverilog", "-g2012", "-s", "bench", "-o", program, source, changed,
         *sources, decoded, bench], folder)
    result = run(["vvp", "-n", program], folder)
    match = re.search(r"^MATCH (\d+) (\d+) (\d+)$", result, re.M)
    if not match or int(match[1]) != CYCLES:
        raise SystemExit("The image does not match the source in simulation: "
                         + result.strip()[-200:])
    return tuple(map(int, match.groups()))


def crc16(data, value):
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
    return value


def check_rbf(image, part):
    """Check the container without using the upstream assembler."""
    size, frame = int(part["rbf_bytes"]), int(part["frame_bytes"])
    pre, post = 32, 59
    if len(image) != size:
        raise SystemExit(f"RBF is {len(image)} bytes, expected {size}")
    if image[:pre] != b"\xff" * pre or image[-post:] != b"\xff" * post:
        raise SystemExit("RBF padding is wrong")
    if crc16(image[0x21:0x49], 0xFFFF) != int.from_bytes(image[0x49:0x4B],
                                                       "little"):
        raise SystemExit("RBF header has a wrong CRC")
    first, start = int(part["first_crc_frame"]), int(part["crc_start"], 16)
    count = (size - pre - post) // frame
    for index in range(first, count):
        block = image[pre + index * frame:pre + (index + 1) * frame]
        if crc16(block[:-2], start) != int.from_bytes(block[-2:], "little"):
            raise SystemExit(f"RBF frame {index} has a wrong CRC")
    return count - first


def build(args):
    sources = [path.resolve() for path in args.sources]
    out = args.out.resolve()
    # A failed run must not leave an older image behind.
    for stale in (out, out.with_suffix(".json")):
        stale.unlink(missing_ok=True)
    part = find_part(args.device)
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args.top) \
            or args.top == TOP:
        raise SystemExit(f"Module name {args.top} is not supported")
    for path in sources:
        if re.search(r'["\s;]', str(path)):
            raise SystemExit(f"Unsupported character in path: {path}")
        if not path.is_file():
            raise SystemExit(f"Missing source: {path}")
        if "$readmem" in path.read_text(encoding="utf-8"):
            raise SystemExit("Memory initialization is not supported")
    check_yosys()
    flow = args.work.resolve() / "c10lp"
    lock = {row["name"]: row for row in table(LOCK)}
    checkout(flow, lock["c10lp"]["url"], lock["c10lp"]["revision"])
    changed = run(["git", "-C", flow, "diff", "--name-only", "HEAD", "--",
                   "data", "flow", "lib", "mapping", "nextpnr", "yosys"])
    original = run(["git", "-C", flow, "show", f"HEAD:{PROOF}"])
    if changed.split() != [PROOF] or (flow / PROOF).read_text(
            encoding="utf-8") != original.replace(PROOF_OLD, PROOF_NEW):
        raise SystemExit(f"{flow} has local changes. Run setup in a new folder")

    with (args.work / "build.lock").open("w") as guard:
        fcntl.flock(guard, fcntl.LOCK_EX)
        folder = flow / "out/logicrook"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)
        ports, clocks = normalize(sources, args.top, folder)
        text, names = wrapper(ports, read_pins(args.pins), args.top, clocks)
        source, design = folder / "wrapper.v", folder / "design.v"
        source.write_text(text, encoding="utf-8")
        design.write_text(text + (folder / "normal.v").read_text(
            encoding="utf-8"), encoding="utf-8")
        attempt, proof = fit(design.read_text(encoding="utf-8"), flow, folder,
                             args.attempt)
        name = f"{TOP}_{attempt}"
        prove_source(folder / f"{name}.v", name, flow / f"out/{name}.json",
                     folder, flow)
        seen, known, high = simulate(
            source, design, sources, flow / f"out/decoded_{name}.v", names,
            folder)
        image = (flow / f"out/ypnr_{name}.rbf").read_bytes()
        frames = check_rbf(image, part)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(image)
    report = {
        "device": part["code"], "top": args.top, "rbf": out.name,
        "sha256": hashlib.sha256(image).hexdigest(), "bytes": len(image),
        "certificate": "c10lp strict", "crc_frames": frames,
        "decoded_proof": proof,
        "source_proof": "Yosys equiv", "simulated_cycles": seen,
        "source_known_cycles": known, "attempt": attempt,
        "placement_area": ATTEMPTS[attempt][0],
        "simulated_high": high, "timing": "not analyzed",
        "hardware": "not tested",
        "c10lp": lock["c10lp"]["revision"],
        "nextpnr": lock["nextpnr"]["revision"],
    }
    out.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n",
                                        encoding="utf-8")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("setup")
    prepare.add_argument("--work", type=Path, required=True)
    prepare.add_argument("--jobs", type=int, default=8)
    prepare.set_defaults(action=setup)
    make = commands.add_parser("build")
    make.add_argument("--work", type=Path, required=True)
    make.add_argument("--device", required=True)
    make.add_argument("--top", required=True)
    make.add_argument("--pins", type=Path, required=True)
    make.add_argument("--out", type=Path, required=True)
    make.add_argument("--attempt", type=int, choices=range(len(ATTEMPTS)),
                      help="use only this placement area, to repeat a build")
    make.add_argument("sources", type=Path, nargs="+")
    make.set_defaults(action=build)
    args = parser.parse_args()
    args.action(args)


if __name__ == "__main__":
    main()
