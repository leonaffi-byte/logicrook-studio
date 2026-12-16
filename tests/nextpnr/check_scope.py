"""Build matched counters with and without capture and check the complete UART packet."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
BAUD = 115200
BOARDS = {"icestick": ("ICESTORM_LC", "ICESTORM_RAM"),
          "ulx3s": ("TRELLIS_COMB", "DP16KD"),
          "tang9": ("LUT4", "BSRAM"),
          "basys3": ("LUT_SITES", "RAMB18E1")}


def check_serial(src, args, pre, overrun, *, receiver=False):
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        text = (src / "demo.v").read_text().replace(".PRE(64)", f".PRE({pre})")
        if overrun:
            text = text.replace(".arm(arm)", ".arm(arm || counter==5)")
        (p / "demo.v").write_text(text)
        bench = (src / "tb_demo.v").read_text().replace("i-10+16", f"i-10+{(80-pre) % 256}")
        mhz = float((src / "design.cfg").read_text().split("FREQ=")[1].splitlines()[0])
        if receiver:
            # Use the oscillator and the actual divider. Sample the wire at
            # 115200 baud independently, just as an external receiver would.
            assert bench.count("#(.CLKS_PER_BIT(8))") == bench.count("always #5") == 1
            assert bench.count("repeat(4) @(posedge clk)") == 1
            assert bench.count("repeat(8) @(posedge clk)") == 2
            bench = "`timescale 1ns/1ps\n" + bench.replace("#(.CLKS_PER_BIT(8))", "")
            bench = bench.replace("always #5", f"always #{500 / mhz:.3f}")
            bit_ns = 1e9 / BAUD
            bench = bench.replace("repeat(4) @(posedge clk)", f"#{bit_ns / 2:.3f}")
            bench = bench.replace("repeat(8) @(posedge clk)", f"#{bit_ns:.3f}")
            bench = bench.replace("#300000 ", "#30000000 ")
        (p / "tb_demo.v").write_text(bench)
        libraries = [ROOT / "gui/src/engine/artix7/ibufds.v"] if "IBUFDS" in text else []
        subprocess.run([args.iverilog, "-g2012", "-s", "tb_demo", "-o", "sim.vvp",
                        "demo.v", src / "ff_scope.v", *libraries, "tb_demo.v"],
                       cwd=p, check=True, timeout=20)
        run = subprocess.run([args.vvp, "sim.vvp"], cwd=p, check=True, timeout=120,
                             text=True, stdout=subprocess.PIPE)
        assert "PASS" in run.stdout
        packet = bytes(int(line[4:6], 16) for line in run.stdout.splitlines() if line.startswith("FFS:"))
        expected = b"FFS1" + bytes([pre, int(overrun)]) + round(1e6 / mhz).to_bytes(4, "little")
        expected += bytes((80 - pre + i) % 256 for i in range(256))
        checksum = 0
        for byte in expected:
            checksum ^= byte
        assert packet == expected + bytes([checksum])
        return packet


def check_reader(folder, board, packet):
    reader = ROOT / "scripts/read_scope.py"
    def receive(frame, name):
        output = folder / name
        result = subprocess.run([sys.executable, reader, "--check-demo", board, "--raw", "-", output],
                                input=b"junkFFS1" + frame, capture_output=True, timeout=10)
        return result, output

    result, output = receive(packet, "valid.ffs")
    assert result.returncode == 0 and output.read_bytes() == packet, result.stderr
    corrupted = bytearray(packet)
    corrupted[74] ^= 1
    result, output = receive(corrupted, "bad-checksum.ffs")
    assert result.returncode != 0 and not output.exists()
    corrupted[-1] ^= 1  # Valid checksum, wrong sample at the trigger.
    result, output = receive(corrupted, "wrong-sample.ffs")
    assert result.returncode != 0 and b"Sample 64" in result.stderr
    assert output.read_bytes() == corrupted


def check_uart(profile, args):
    board = profile["id"]
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run([args.cli, "boards", "--create", board, src, "scope"],
                       check=True, timeout=30, stdout=subprocess.DEVNULL)
        packet = check_serial(src, args, 64, False, receiver=True)
        check_reader(Path(tmp), board, packet)
        top = (src / "demo.v").read_text()
        divider = int(re.search(r"CLKS_PER_BIT=(\d+)", top)[1])
        mhz = float(profile["mhz"])
        assert divider == int(mhz * 1e6 / BAUD + 0.5)
        assert ("IBUFDS" in top) == (profile["clock_n"] != "-")
        return dict(board=board, mhz=profile["mhz"], clocks_per_bit=divider,
                    receiver_baud=BAUD, packet_bytes=len(packet), rtl="pass",
                    packet_sha256=hashlib.sha256(packet).hexdigest())


def check_routed_packet(out, report, project, packet, args):
    # Repeat the complete transfer against the routed Verilog at the
    # board divider. The normal 2,000-clock comparison ends too early.
    model = out / "post_pnr.v"
    if not args.audit:
        build = Path(report["bitstream"]).parent
        assert (build / "post_pnr.json").read_bytes() == (out / "post_pnr.json").read_bytes()
        shutil.copyfile(build / model.name, model)
    top = (project / "demo.v").read_text()
    divider = int(re.search(r"CLKS_PER_BIT=(\d+)", top)[1])
    assert divider == round(report["timing"]["targets"]["clock"] * 1e6 / 115200)
    bench = (project / "tb_demo.v").read_text()
    assert bench.count("repeat(8)") == 2 and bench.count("repeat(4)") == 1
    assert bench.count("#(.CLKS_PER_BIT(8))") == bench.count("#300000") == 1
    bench = bench.replace("#(.CLKS_PER_BIT(8))", "").replace("repeat(8)", f"repeat({divider})")
    bench = bench.replace("repeat(4)", f"repeat({divider//2})").replace("#300000", f"#{30000*divider}")
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "bench.v").write_text(bench)
        # Mirror the independent ECP5 block RAM model loaded by Studio.
        libraries = []
        if "ECP5_EBR" in model.read_text(encoding="utf-8"):
            libraries.append(ROOT / "lib/ecp5/ebr_sim.v")
        subprocess.run([args.iverilog, "-g2012", "-s", "tb_demo", "-o", "gate.vvp",
                        model, *libraries, "bench.v"], cwd=tmp, check=True, timeout=60)
        run = subprocess.run([args.vvp, "gate.vvp"], cwd=tmp, text=True, check=True,
                             stdout=subprocess.PIPE, timeout=420)
        actual = bytes.fromhex("".join(re.findall(r"^FFS:([0-9a-fA-F]{2})\s*$", run.stdout, re.M)))
        assert actual == packet and "PASS" in run.stdout, project
    return hashlib.sha256(model.read_bytes()).hexdigest()


def compare(board, args):
    folder = args.work.resolve() / board
    logic, ram = BOARDS[board]
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        subprocess.run([args.cli, "boards", "--create", board, src, "scope"], check=True, timeout=30)
        packet = check_serial(src, args, 64, False)
        check_reader(Path(tmp), board, packet)
        check_serial(src, args, 0, True)
        check_serial(src, args, 255, True)
        rows = []
        for kind in ("scope", "reference"):
            project = folder / kind
            if kind == "reference":
                # Keep the clock, power-on reset, counter and constrained outputs.
                top = src / "demo.v"
                top.write_text(top.read_text().split("    ff_scope #(")[0] +
                               "    assign uart_tx=counter[7];\nendmodule\n")
                (src / "ff_scope.v").unlink()
                (src / "tb_demo.v").unlink()
            if args.audit:
                for path in src.iterdir():
                    assert path.read_bytes() == (project / path.name).read_bytes()
            else:
                shutil.copytree(src, project)
                with (folder / f"{kind}.log").open("xb") as log:
                    subprocess.run([args.cli, "build", project, "--seeds", "1", "--rebuild",
                                    "-o", project / "out"], check=False, stdout=log,
                                   stderr=subprocess.STDOUT, timeout=240)
            out = project / "out"
            report = json.loads((out / "flow.json").read_bytes())
            assert report["selected_seed"] == 1 and report["timing"]["state"] == "met"
            assert report["check"]["state"] == "pass" and not report["reused"]
            formal = report["formal"]
            assert formal["state"] == "pass" and report["verdict"] == "Verified"
            gate_hash = ""
            if kind == "scope":
                if board == "tang9":
                    assert "1 matching hard block with equivalent inputs" in formal["line"]
                gate_hash = check_routed_packet(out, report, project, packet, args)
            [image] = [p for p in out.glob("design.*") if p.suffix in (".bin", ".bit", ".fs")]
            assert hashlib.sha256(image.read_bytes()).hexdigest() == report["sha256"]
            used = {r["name"]: r["used"] for r in report["utilization"]}
            rows.append(dict(board=board, kind=kind, device=report["device"],
                             seed=1, clock=report["timing"]["targets"]["clock"],
                             mhz=report["timing"]["fmax"], logic=logic, count=used[logic],
                             bram=ram, blocks=used.get(ram, 0), simulation="pass",
                             formal=formal["state"], sha256=report["sha256"],
                             packet_bytes=len(packet) if gate_hash else 0, gate_sha256=gate_hash))
        if args.audit:
            assert packet == (folder / "capture.ffs").read_bytes()
        else:
            (folder / "capture.ffs").write_bytes(packet)
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--all-uarts", action="store_true",
                        help="Simulate every stock analyzer at its board clock with a 115200 baud receiver. No routing.")
    args = parser.parse_args()
    with ThreadPoolExecutor(args.jobs) as pool:
        if args.all_uarts:
            with (ROOT / "lib/boards.tsv").open(encoding="utf-8") as src:
                profiles = [p for p in csv.DictReader(src, delimiter="\t") if p["uart_tx"] != "-"]
            assert profiles
            rows = list(pool.map(lambda p: check_uart(p, args), profiles))
            result = args.work / "uart.csv"
        else:
            rows = [row for pair in pool.map(lambda b: compare(b, args), BOARDS) for row in pair]
            result = args.work / "scope.csv"
    if args.audit:
        assert list(csv.DictReader(result.read_text().splitlines())) == [
            {k: str(v) for k, v in row.items()} for row in rows]
    else:
        result.parent.mkdir(exist_ok=True, parents=True)
        with result.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    if args.all_uarts:
        print(f"Checked {len(rows)} RTL captures at 115200 baud with board clock dividers")
    else:
        print("Checked 12 RTL captures, 8 routed designs and 4 complete routed UART packets")


if __name__ == "__main__":
    main()
