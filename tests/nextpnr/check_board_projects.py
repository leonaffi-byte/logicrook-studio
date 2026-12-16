#!/usr/bin/env python3
"""Exercise the same presets Studio uses. Does not access or program a board."""
import argparse
import csv
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def check_panels(cli):
    expected = {"generic": "simulation only"}
    for name in ("boards", "virtual_boards"):
        with (ROOT / f"lib/{name}.tsv").open(encoding="utf-8") as src:
            for row in csv.DictReader(src, delimiter="\t"):
                kind = "simulation only" if name == "virtual_boards" else "preset"
                if row["flow"] in ("gatemate", "cyclonev"):
                    kind = "preview"
                expected[row["id"]] = kind
    listing = subprocess.check_output([cli, "boards", "--virtual"], timeout=30).decode()
    data = listing.splitlines()[2:]
    if len(data) != len(expected) or {line.split()[0] for line in data} != expected.keys():
        raise ValueError("Virtual board inventory differs from Studio")
    with tempfile.TemporaryDirectory(prefix="virtual-check-") as tmp:
        for line in data:
            key = line.split()[0]
            if not line.endswith(expected[key]):
                raise ValueError(f"Wrong hardware status for {key}")
            if expected[key] == "simulation only":
                dest = Path(tmp) / key
                result = subprocess.run([cli, "boards", "--create", key, dest],
                                        capture_output=True, timeout=30)
                if result.returncode != 2 or b"simulation only" not in result.stderr or dest.exists():
                    raise ValueError(f"Hardware guard failed for {key}")
    print(len(data), "virtual panels including the generic FPGA")


def cases():
    with (ROOT / "lib/boards.tsv").open(encoding="utf-8") as stream:
        for b in csv.DictReader(stream, delimiter="\t"):
            if b["flow"] in ("gatemate", "cyclonev"):
                # Separate RTL and bitstream evidence in check_preview_boards.py.
                continue
            yield b, "blinky"
            if b["uart_tx"] != "-":
                yield b, "uart"


def verify(board, template, project):
    out = project / "out"
    result = json.loads((out / "flow.json").read_bytes())
    target = board["device"]
    cfg = dict(s.split("=", 1) for s in (project / "design.cfg").read_text().splitlines() if "=" in s)
    if (cfg["DEVICE"] != target or cfg["PACKAGE"] != board["package"]
            or result["package"].lower() != board["package"].lower()
            or not target.lower().startswith(result["device"].lower())
            or (":" in target and result["part"] != target.split(":")[1])
            or float(cfg["FREQ"]) != float(board["mhz"])
            or abs(result["timing"]["targets"]["clock"] - float(board["mhz"])) > .001):
        raise ValueError(f"Target drift for {project}")
    if (result["verdict"] != "Verified" or result["timing"]["state"] != "met"
            or result["check"]["state"] != "pass" or result["formal"]["state"] != "pass"
            or any(result.get(f) for f in ("reused", "implementation_reused", "verification_reused"))
            or result["selected_seed"] != 1):
        raise ValueError(f"Unverified or reused implementation in {project}")
    [image] = [p for p in out.glob("design.*") if p.suffix in (".bit", ".bin", ".fs")]
    if hashlib.sha256(image.read_bytes()).hexdigest() != result["sha256"]:
        raise ValueError(f"Incorrect bitstream hash for {project}")
    [constraints] = [p for p in project.glob("demo.*") if p.suffix in (".cst", ".lpf", ".pcf", ".pdc", ".xdc")]
    return dict(id=board["id"], template=template, device=result["device"], part=result["part"],
                package=result["package"], clock=board["mhz"], estimated_mhz=result["timing"]["fmax"],
                simulation="pass", formal="pass", pins=hashlib.sha256(constraints.read_bytes()).hexdigest(),
                image=result["sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--language", default="verilog", choices=("verilog", "systemverilog", "vhdl"))
    parser.add_argument("--boards", nargs="+", help="Limit the run to specific profile IDs")
    args = parser.parse_args()
    selected = list(cases())
    if args.boards:
        unknown = set(args.boards) - {b["id"] for b, _ in selected}
        if unknown:
            parser.error("Unknown profile IDs: " + ", ".join(sorted(unknown)))
        selected = [(b, t) for b, t in selected if b["id"] in args.boards]
    cli = args.cli.resolve()
    check_panels(cli)
    work = args.work.resolve()

    def exercise(case):
        b, template = case
        project = work / b["id"] / template
        if args.audit:
            # Check that the current CLI would build the same sources, not just
            # that the historical evidence and the old run agree with each other.
            with tempfile.TemporaryDirectory(prefix="board-audit-") as tmp:
                clone = Path(tmp) / "copy"
                subprocess.run([cli, "boards", "--create", b["id"], clone, template, args.language],
                               check=True, stdout=subprocess.DEVNULL, timeout=30)
                for generated in clone.iterdir():
                    if generated.read_bytes() != (project / generated.name).read_bytes():
                        raise ValueError(f"Template changed for {project / generated.name}")
        else:
            project.parent.mkdir(parents=True, exist_ok=True)
            with project.with_suffix(".log").open("xb") as log:
                for cmd in ([cli, "boards", "--create", b["id"], project, template, args.language],
                            [cli, "build", project, "--seeds", "1", "--rebuild", "-o", project / "out"]):
                    subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=300)
        return verify(b, template, project)

    with ThreadPoolExecutor(args.jobs) as pool:
        records = list(pool.map(exercise, selected))
    output = work / "builds.csv"
    if args.audit:
        if list(csv.DictReader(output.read_text().splitlines())) != [
                {k: str(v) for k, v in row.items()} for row in records]:
            raise ValueError("Build records changed")
    else:
        with output.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=records[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    print(len(records), "verified implementations")


if __name__ == "__main__":
    main()
