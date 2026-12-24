"""Route Cyclone V parts directly with nextpnr-mistral and record what was built.

    python scripts/mistral_sweep.py images --router DIR/bin/nextpnr-mistral --synth YOSYS --work NEW --out images.csv
    python scripts/mistral_sweep.py pins   --router ... --synth ... --work NEW --out pins.csv
    python scripts/mistral_sweep.py verify --cli fpgaflow --work NEW --out results/cyclonev/parts.csv

images routes one counter for every order code. Parts with the same image ID
and package must produce identical bytes. pins drives every permitted fabric
I/O of every package layout at once and checks each routed pad. verify runs the
complete LogicRook flow, with routed simulation and formal proof, on one part of
every image group. It avoids board parts, whose pins are limited to the board.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
COUNTER = """module demo(input clk, output reg [3:0] led);
reg [25:0] c = 0;
always @(posedge clk) begin c <= c + 1'b1; led <= c[25:22]; end
endmodule
"""


MIXED = """module demo(input wire clk, input wire rst_n, input wire [3:0] a, input wire [3:0] b,
            output reg [7:0] sum, output reg flag, output wire any);
assign any = |(a ^ b);
always @(posedge clk)
    if (!rst_n) begin sum <= 0; flag <= 0; end
    else begin sum <= sum + {b, a}; flag <= (a > b) ^ sum[7]; end
endmodule
"""
MIXED_PORTS = ["clk", "rst_n", *(f"{n}[{i}]" for n, w in (("a", 4), ("b", 4), ("sum", 8)) for i in range(w)),
               "flag", "any"]


def table(name):
    lines = (ROOT / "lib" / name).read_text(encoding="utf-8").splitlines()
    return list(csv.DictReader((x for x in lines if not x.startswith("#")), delimiter="\t"))


def ring(width):
    # Each output has its own register. Inputs alone would be trimmed.
    return (f"module demo(input clk, input d, output reg [{width-1}:0] q);\n"
            f"always @(posedge clk) q <= {{q[{width-2}:0], d}};\nendmodule\n")


def synth(args, name, source):
    path = args.work / f"{name}.v"
    path.write_text(source)
    out = args.work / f"{name}.json"
    subprocess.run([args.synth, "-q", "-p", f"read_verilog {path.name}; synth_intel_alm -family cyclonev "
                    f"-top demo; write_json {out.name}"], check=True, cwd=args.work, stdout=subprocess.DEVNULL)
    return out


def route(args, part, name, netlist, pins, routed=False):
    qsf = args.work / f"{name}.qsf"
    qsf.write_text("".join(f"set_location_assignment PIN_{p} -to {n}\n" for n, p in pins.items()))
    rbf, dump = args.work / f"{name}.rbf", args.work / f"{name}.routed.json"
    command = [args.router, "--device", part, "--json", netlist, "--qsf", qsf, "--rbf", rbf, "--freq", "50",
               "--seed", "1", "--log", args.work / f"{name}.log", "-q"]
    if routed:
        command += ["--write", dump]
    run = subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=600)
    if run.returncode:
        raise SystemExit(f"{part}: {run.stderr[-600:]}")
    image = rbf.read_bytes()
    rbf.unlink()
    return hashlib.sha256(image).hexdigest(), len(image), dump


def images(args, parts, io):
    netlist = synth(args, "counter", COUNTER)

    def one(p):
        # Spread the pins over the package in a fixed order.
        balls = io[p["die"], p["package"]]
        sites = [balls[i * (len(balls) - 1) // 4] for i in range(5)]
        pins = dict(zip(("clk", "led[0]", "led[1]", "led[2]", "led[3]"), sites))
        digest, size, _ = route(args, p["part"], p["part"], netlist, pins)
        return dict(part=p["part"], idcode=p["idcode"], package=p["package"], bytes=size, sha256=digest)

    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(one, parts))
    groups = {}
    for r in rows:
        groups.setdefault((r["idcode"], r["package"]), set()).add(r["sha256"])
    assert all(len(g) == 1 for g in groups.values()), "Parts of one image group differ"
    assert len({r["sha256"] for r in rows}) == len(groups), "Different image groups share bytes"
    return rows, f"{len(rows)} parts, {len(groups)} distinct images"


def pins(args, parts, io):
    layouts = {(p["die"], p["package"]): p["part"] for p in reversed(parts)}

    def one(item):
        key, part = item
        balls = io[key]
        name = "-".join(key)
        netlist = synth(args, name, ring(len(balls) - 2))
        wanted = {"clk": balls[0], "d": balls[1], **{f"q[{i}]": b for i, b in enumerate(balls[2:])}}
        digest, size, dump = route(args, part, name, netlist, wanted, routed=True)
        cells = next(iter(json.loads(dump.read_bytes())["modules"].values()))["cells"].values()
        pads = [(c["attributes"]["LOC"][4:], c["attributes"]["NEXTPNR_BEL"]) for c in cells
                if c["type"] in ("MISTRAL_IB", "MISTRAL_OB")]
        assert sorted(b for b, _ in pads) == sorted(balls) and len({b for _, b in pads}) == len(balls), key
        dump.unlink()
        return dict(die=key[0], package=key[1], part=part, pins=len(balls), bytes=size, sha256=digest)

    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(one, sorted(layouts.items())))
    return rows, f"{len(rows)} layouts, {sum(r['pins'] for r in rows)} pins on distinct pads"


def verify(args, parts, io):
    boards = {r["device"] for r in table("boards.tsv")}
    groups = {}
    for p in parts:
        if p["part"] not in boards:
            groups.setdefault((p["idcode"], p["package"]), p)
    # Untried rows disable the checks this run is meant to earn. Use a private
    # table with every check enabled. The published flags come from the records.
    devices = table("cyclonev.tsv")
    for row in devices:
        row.update(status="checked", build="yes", check="yes", formal="yes", timer="yes")
    trial = args.work / "devices.tsv"
    trial.write_text("\n".join("\t".join(r) for r in [devices[0].keys(), *(d.values() for d in devices)]) + "\n")
    env = {**os.environ, "FPGAFLOW_TABLE": str(trial)}

    def one(p):
        project = args.work / p["part"]
        project.mkdir()
        balls = io[p["die"], p["package"]]
        n = len(MIXED_PORTS)
        sites = [balls[i * (len(balls) - 1) // (n - 1)] for i in range(n)]
        (project / "demo.v").write_text(MIXED)
        (project / "demo.qsf").write_text("".join(
            f"set_location_assignment PIN_{s} -to {w}\n" for w, s in zip(MIXED_PORTS, sites)))
        (project / "design.cfg").write_text(f"DEVICE={p['part']}\nPACKAGE={p['package']}\nTOP=demo\nFREQ=50\n")
        out = project / "out"
        with (project / "build.log").open("wb") as log:
            run = subprocess.run([args.cli, "build", project, "--rebuild", "--seeds", "1", "-o", out],
                                 stdout=log, stderr=subprocess.STDOUT, env=env, timeout=900)
        assert run.returncode == 0, project / "build.log"
        result = json.loads((out / "flow.json").read_bytes())
        assert result["verdict"] == "Verified" and result["part"] == p["part"], p["part"]
        assert result["check"]["state"] == result["formal"]["state"] == "pass"
        assert "2000 cycles, 0 mismatches" in result["check"]["line"]
        image = (out / "design.rbf").read_bytes()
        assert hashlib.sha256(image).hexdigest() == result["sha256"]
        return dict(part=p["part"], idcode=p["idcode"], package=p["package"], die=p["die"], post_route="pass",
                    formal="pass", target_mhz=50, mhz=result["timing"]["fmax"], bytes=len(image),
                    sha256=result["sha256"])

    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(one, groups.values()))
    return rows, f"{len(rows)} parts verified"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=("images", "pins", "verify"))
    parser.add_argument("--router", type=Path)
    parser.add_argument("--synth", type=Path)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    for name in ("cli",) if args.mode == "verify" else ("router", "synth"):
        if getattr(args, name) is None:
            parser.error(f"{args.mode} needs --{name}")
        setattr(args, name, getattr(args, name).resolve())
    args.work = args.work.resolve()
    args.work.mkdir(parents=True)
    io = {(r["die"], r["package"]): r["pins"].split(",") for r in table("cyclonev_io.tsv") if r["kind"] == "io"}
    rows, summary = {"images": images, "pins": pins, "verify": verify}[args.mode](args, table("cyclonev_parts.tsv"), io)
    with args.out.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(summary)


if __name__ == "__main__":
    main()
