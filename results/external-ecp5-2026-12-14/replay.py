"""Replay the Windows ECP5 comparison with pinned RTL. Python 3.10+."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = json.loads((HERE / "manifest.json").read_bytes())
DESIGNS = MANIFEST["designs"]
FLOWS = ("current", "before", "stock")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(name, dest, tc):
    """Fetch upstream RTL, create synthetic constraints and check every input."""
    design = DESIGNS[name]
    dest.mkdir()
    for path, expected in design["files"].items():
        url = f"https://raw.githubusercontent.com/{design['repo']}/{design['revision']}/{path}"
        with urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Source mismatch for {url}")
        (dest / Path(path).name).write_bytes(data)

    top, clock = design["top"], design["clock"]
    dev, pkg = design["device"], design["package"]
    # Only for these four pinned Verilog port lists. The LPF digest checks the result.
    source = dest / (top + ".v")
    if not source.exists():
        source = next(dest.glob(top + "*.v"))
    text = re.sub(r"//[^\n]*", "", source.read_text(encoding="utf8"))
    start = re.search(r"\bmodule\s+" + top + r"\b", text).start()
    ports = text[start:text.index(");", start)]
    bits = []
    pattern = r"\b(?:input|output)\s+(?:(?:reg|wire)\s+)?(?:\[\s*(\d+)\s*:\s*0\s*\]\s*)?(\w+)"
    for msb, port in re.findall(pattern, ports):
        if msb:
            bits.extend(f"{port}[{i}]" for i in range(int(msb) + 1))
        else:
            bits.append(port)
    bits.remove(clock)
    db = tc / f"share/trellis/database/ECP5/LFE5U-{dev}F/iodb.json"
    io = json.loads(db.read_bytes())
    pads = io["packages"][pkg]

    def site(pad):
        return pad["row"], pad["col"], pad["pio"]

    functions = {site(p): p.get("function", "") for p in io["pio_metadata"]}
    pclk = min(p for p, pad in pads.items() if "PCLK" in functions.get(site(pad), ""))
    others = sorted((p for p in pads if p != pclk),
                    key=lambda p: (bool(functions.get(site(pads[p]))), hashlib.sha256(p.encode()).hexdigest()))
    lines = [f'LOCATE COMP "{port}" SITE "{pin}";\nIOBUF PORT "{port}" IO_TYPE=LVCMOS33;\n'
             for port, pin in zip([clock] + bits, [pclk] + others)]
    (dest / "pins.lpf").write_bytes("".join(lines).encode())
    sources = " ".join(sorted(f.name for f in dest.glob("*.v")))
    config = (f'TOP={top}\nFREQ=50\nSRCS="{sources}"\nCLK={clock}\nFAMILY=ecp5\n'
              f'DEVICE={dev}k\nPACKAGE={pkg}\nSPEED=6\nDIA_PART=LFE5U-{dev}F-6BG{pkg[5:]}C\n')
    (dest / "design.cfg").write_bytes(config.encode())
    for filename, key in [("design.cfg", "config_sha256"), ("pins.lpf", "pins_sha256")]:
        if digest(dest / filename) != design[key]:
            raise ValueError(f"Input mismatch for {name}/{filename}")


def environment(work, tc, stock):
    env = dict(os.environ, TEMP=str(work), TMP=str(work), TMPDIR=str(work))
    for key in ("YOSYS_DATDIR", "ABC", "FPGAFLOW_TOOLCHAIN", "NEXTPNR_CHIPDB_PATH",
                "FPGAFLOW_COMPACT_JSON", "FPGAFLOW_NO_CACHE"):
        env.pop(key, None)
    if stock:
        system = Path(os.environ["SystemRoot"])
        env["PATH"] = os.pathsep.join(map(str, [tc / "bin", tc / "lib", system / "System32", system]))
        env["YOSYSHQ_ROOT"] = str(tc) + os.sep
        short = ctypes.create_unicode_buffer(4096)
        if ctypes.windll.kernel32.GetShortPathNameW(str(work), short, len(short)):
            env.update(TEMP=short.value, TMP=short.value, TMPDIR=short.value)
    else:
        env["FPGAFLOW_TOOLCHAIN"] = str(tc)
    return env


def run(cmd, cwd, env, log, cpu):
    with log.open("wb") as output, subprocess.Popen(
        cmd, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT
    ) as process:
        if cpu is not None:
            kernel = ctypes.windll.kernel32
            handle = ctypes.c_void_p(int(process._handle))
            if not kernel.SetProcessAffinityMask(handle, ctypes.c_size_t(1 << cpu)):
                raise ctypes.WinError()
        return process.wait()


def stock_build(src, design, tc, work, logs, cpu):
    env = environment(work, tc, True)
    shutil.copytree(src, work / "src")
    shutil.copyfile(src / "pins.lpf", work / "pins.lpf")
    sources = " ".join("src/" + f.name for f in sorted(src.glob("*.v")))
    top = design["top"]
    script = (f"read_verilog -Isrc -Ifw {sources}; hierarchy -top {top}; "
              f"synth_ecp5 -top {top} -json synth.json")
    commands = [
        ("synth.log", [tc / "bin/yosys.exe", "-q", "-p", script]),
        ("s1.log", [tc / "bin/nextpnr-ecp5.exe", f"--{design['device']}k",
                    "--package", design["package"], "--speed", "6", "--json", "synth.json",
                    "--lpf", "pins.lpf", "--textcfg", "design.config", "--freq", "50",
                    "--seed", "1", "--timing-allow-fail", "--write", "post_pnr.json"]),
        ("pack.log", [tc / "bin/ecppack.exe", "--db", tc / "share/trellis/database",
                      "--compress", "--input", "design.config", "--bit", "design.bit"])
    ]
    start = time.perf_counter()
    for filename, cmd in commands:
        rc = run(cmd, work, env, logs / filename, cpu)
        if rc:
            raise RuntimeError(f"{filename} exited with {rc}")
    return work, time.perf_counter() - start


def native_build(src, mode, exe, tc, work, logs, cpu):
    env = environment(work, tc, False)
    cmd = [exe, "build", src, "--seeds", "1", "--no-check"]
    if mode == "current":
        cmd.append("--rebuild")
    rc = run(cmd, ROOT, env, logs / "build.log", cpu)
    [build] = (work / "fpgaflow_runs").glob("build_*")
    for filename in ("synth.log", "s1.log", "pack.log", "flow.json"):
        if (build / filename).is_file():
            shutil.copyfile(build / filename, logs / filename)
    report = json.loads((build / "flow.json").read_bytes())
    if report["build"] != "ok" or rc != (1 if report["timing"]["state"] == "missed" else 3):
        raise RuntimeError(f"Build exited with {rc}, see build.log")
    if any(report.get(key) for key in ("reused", "implementation_reused", "synthesis_reused", "reused_seeds")):
        raise ValueError("Unexpected cache hit")
    [seed] = report["seeds"]
    if seed["seed"] != 1 or seed["rc"] != "0" or report["sha256"] != digest(build / "design.bit"):
        raise ValueError("Seed or bitstream mismatch")
    if (build / "pins.lpf").read_text().strip() != (src / "pins.lpf").read_text().strip():
        raise ValueError("Pin constraint mismatch")
    return build, report["elapsed_s"]


def metrics(logs, bitstream, seconds):
    report = (logs / "s1.log").read_text(errors="replace")
    clocks = re.findall(r"Max frequency for clock (.*?): ([0-9.]+) MHz", report)
    if len({name for name, value in clocks}) != 1 or "Routing complete." not in report:
        raise ValueError("Expected a single routed clock")
    mhz = float(clocks[-1][1])
    counts = dict(re.findall(r"Info:\s+(\w+):\s+(\d+)\s*/\s*\d+", report))
    if not counts.get("TRELLIS_COMB") or not bitstream.stat().st_size:
        raise ValueError("Missing device utilization or empty bitstream")
    return {
        "status": "met" if mhz >= 50 else "missed",
        "seconds": round(seconds, 4),
        "mhz": mhz,
        "comb": int(counts["TRELLIS_COMB"]),
        "ff": int(counts["TRELLIS_FF"]),
        "ram": int(counts.get("DP16KD", 0)),
        "dsp": int(counts.get("MULT18X18D", 0)),
        "io": int(counts["TRELLIS_IO"]),
        "sa_seconds": float(re.search(r"SA placement time ([\d.]+)s", report)[1]),
        "router_seconds": float(re.search(r"Router1 time ([\d.]+)s", report)[1]),
        "bytes": bitstream.stat().st_size,
        "bitstream_sha256": digest(bitstream),
    }


def measure(output, name, mode, trial, cpu, exe, tc):
    logs = output / f"run{trial}" / name / mode
    logs.mkdir(parents=True)
    src = output / name
    row = dict(project=name, flow=mode, trial=trial, cpu=cpu)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        work = Path(tmp)
        try:
            if mode == "stock":
                build, seconds = stock_build(src, DESIGNS[name], tc, work, logs, cpu)
            else:
                build, seconds = native_build(src, mode, exe, tc, work, logs, cpu)
            row.update(metrics(logs, build / "design.bit", seconds))
            shutil.copyfile(build / "design.bit", logs / "design.bit")
        except (OSError, ValueError, RuntimeError, KeyError) as error:
            row.update(status="error", error=str(error))
    print(name, mode, trial, row["status"], row.get("seconds", row.get("error")), flush=True)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, default=ROOT / "gui/target/speed-review/baseline.exe")
    parser.add_argument("--before-tools", type=Path, default=ROOT / "toolchain")
    parser.add_argument("--current", type=Path, default=ROOT / "gui/target/release/fpgaflow.exe")
    parser.add_argument("--current-tools", type=Path, default=ROOT / "gui/target/release/toolchain")
    parser.add_argument("--oss", type=Path, required=True, help="Extracted oss-cad-suite directory")
    parser.add_argument("--output", type=Path, required=True, help="New work directory for logs and results")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--cpus", nargs=3, type=int, help="Three separate Windows logical CPUs")
    parser.add_argument("--projects", nargs="+", choices=DESIGNS, default=[n for n in DESIGNS if n != "core_jpeg"])
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    if os.name != "nt" or args.rounds < 1:
        parser.error("Use Windows with a positive number of trials")
    if args.cpus and (len(set(args.cpus)) != 3 or min(args.cpus) < 0 or max(args.cpus) >= os.cpu_count()):
        parser.error("Choose three distinct CPU indices on this machine")
    tools = {
        "before": (args.before.resolve(), args.before_tools.resolve()),
        "current": (args.current.resolve(), args.current_tools.resolve()),
        "stock": (None, args.oss.resolve()),
    }
    for mode, (app, tc) in tools.items():
        for file, expected in MANIFEST["tools"][mode].items():
            path = app if file == "cli" else tc / "bin" / file
            if digest(path) != expected:
                raise ValueError(f"Tool mismatch for {mode} at {path}")
    output = args.output.resolve()
    output.mkdir(parents=True)
    for name in args.projects:
        prepare(name, output / name, args.current_tools.resolve())
    if args.prepare_only:
        return
    fields = ("project flow trial cpu status seconds mhz comb ff ram dsp io sa_seconds "
              "router_seconds bytes bitstream_sha256 error").split()
    errors = 0
    with (output / "runs.csv").open("w", newline="", encoding="utf8") as handle, \
            ThreadPoolExecutor(max_workers=3 if args.cpus else 1) as pool:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for trial in range(1, args.rounds + 1):
            for name in args.projects:
                jobs = []
                for i, mode in enumerate(FLOWS):
                    cpu = args.cpus[(i + trial - 1) % 3] if args.cpus else None
                    jobs.append(pool.submit(measure, output, name, mode, trial, cpu, *tools[mode]))
                for job in jobs:
                    row = job.result()
                    writer.writerow(row)
                    errors += row["status"] == "error"
                    handle.flush()
    if errors:
        raise SystemExit(f"{errors} builds failed, see runs.csv")


if __name__ == "__main__":
    main()
