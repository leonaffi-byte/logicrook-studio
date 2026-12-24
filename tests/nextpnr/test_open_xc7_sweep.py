"""Run a real XC7VX485T or XQ7VX485T build per package/grade and per clock input site."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_xc7 as flow

EXAMPLE = ROOT / "results/open-xc7"
COMMON_CLOCK = 176


def cases():
    with (flow.LIB / "open_xc7.tsv").open() as f:
        for row in csv.DictReader(f, delimiter="\t"):
            yield row["part"], COMMON_CLOCK
    for region in range(7):
        for offset in (26, 24, 28, 22):
            clock = region * 50 + offset
            if clock != COMMON_CLOCK:
                yield flow.PART.upper(), clock


def run(args, case):
    part, clock = case
    requested, package = flow.target(part)
    sites = dict(en="IOB_X0Y74", clk_p=f"IOB_X1Y{clock}", clk_n=f"IOB_X1Y{clock-1}", led="IOB_X0Y78")
    physical = {site: ball for ball, site in flow.package_sites(package).items()}
    balls = {name: physical[site] for name, site in sites.items()}
    constraints = (EXAMPLE / "counter.xdc").read_text()
    for old, name in [("AV34", "en"), ("E19", "clk_p"), ("E18", "clk_n"), ("AY34", "led")]:
        constraints = constraints.replace(f" {old} [get_ports {name}]", f" {balls[name]} [get_ports {name}]")
    if clock == COMMON_CLOCK and constraints != (EXAMPLE / f"counter-{package.lower()}.xdc").read_text():
        raise ValueError(f"Package example disagrees with the pinned site map for {package}")
    with tempfile.TemporaryDirectory(prefix="xc7-sweep-") as d:
        xdc = Path(d) / "counter.xdc"
        xdc.write_bytes(constraints.encode("ascii"))
        out = Path(d) / "run"
        cmd = [sys.executable, "-I", "-B", flow.__file__, "--device", part, "--top", "top",
               "--source", EXAMPLE / "counter.v", "--xdc", xdc, "--out", out,
               "--toolchain", args.toolchain, "--yosys", args.yosys]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if proc.returncode:
            log = out / "build.log"
            raise RuntimeError(f"{case}: {proc.stdout}\n" + (log.read_text(errors="replace")[-1500:] if log.exists() else ""))
        report = json.loads((out / "readback.json").read_bytes())
        image = (out / "design.bit").read_bytes()
        if (report["part"] != requested or report["sites"] != sites or not report["bits_compared"]
                or not report["estimated_mhz"] >= report["target_mhz"]
                or report["sha256"] != hashlib.sha256(image).hexdigest()):
            raise ValueError(f"Invalid image report for {case}")
        # The requested package/grade changes only the header on a fixed die route.
        sync = image.index(b"\xaa\x99\x55\x66", 0, 512)
        payload = hashlib.sha256(image[sync:]).hexdigest()
        print(part, clock, report["global_clock"], report["bits_compared"], payload[:12], flush=True)
        return dict(part=part, clock_site=sites["clk_p"], **balls, global_clock=report["global_clock"],
                    estimated_mhz=report["estimated_mhz"], bits_compared=report["bits_compared"],
                    bytes=len(image), sha256=report["sha256"], payload_sha256=payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", default=os.getenv("FPGAFLOW_OPEN_V7"))
    parser.add_argument("--yosys", default=os.getenv("OPEN_XC7_YOSYS", "yosys"))
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    if not args.toolchain:
        parser.error("Supply --toolchain or set FPGAFLOW_OPEN_V7")
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(lambda case: run(args, case), cases()))
    if len({r["payload_sha256"] for r in rows if r["clock_site"] == f"IOB_X1Y{COMMON_CLOCK}"}) != 1:
        raise ValueError("The same physical design changed across packages or speed grades")
    if len({r["payload_sha256"] for r in rows}) != len({r["clock_site"] for r in rows}):
        raise ValueError("Changing the physical clock input should change the configuration payload")
    if args.csv:
        with args.csv.open("w", encoding="ascii", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    print(f"PASS {len(rows)} real builds")


if __name__ == "__main__":
    main()
