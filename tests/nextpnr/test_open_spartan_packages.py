"""Check target pins and reproduce all additional Spartan package builds."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import csv
import hashlib
import json
import os
import tempfile
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_open_experimental_spartan import ROOT, SAMPLES, default_toolchain, run_driver
sys.path.insert(0, str(ROOT / "scripts"))
import open_experimental_spartan as sp

# Each row specifies identical physical sites on one die, in Silinx package coordinates.
# Example assignments only. Never program these images onto a board.
SITES = {
    "xc3s100e": "B8 A7 A10 A13 A3 B1 B2 B3 B6 B7 B9",
    "xc3s250e": "B8 A7 A10 A13 A3 B1 B2 B3 B6 B7 B9",
    "xc3s500e": "B8 A10 A16 B10 B16 B3 C1 C2 C3 C7 C9",
    "xc3s1200e": "B8 A10 A16 B10 B16 B3 A13 A14 A4 A6 A7",
    "xc6slx4": "V10 A10 A14 A15 A16 A2 A3 A9 B14 B16 B2",
    "xc6slx9": "V10 A10 A14 A15 A16 A2 A3 A9 B14 B16 B2",
    "xc6slx16": "V10 A10 A14 A15 A16 A2 A3 A9 B14 B16 B2",
    "xc6slx45": "L15 N4 A10 U18 M14 N14 L14 M13 D4 P16 N12",
}
PORTS = ["clk", "rst", "en", *(f"led<{i}>" for i in range(8))]


def cases():
    for code, (model, _, device, pkg, speed) in sp.load_supported_parts().items():
        reference, count, pins = sp.package_mapping(model, pkg)
        if pins:
            die = "xc" + device[2:]
            inverse = {data["router_pin"]: pin for pin, data in pins.items()}
            balls = [inverse[p] for p in SITES[die].split()]
            yield code, die, reference, count, pins, balls, speed


def constraints(balls):
    return ("# Software test only. Never program this example onto a board.\n" +
            "".join(f'NET "{net}" LOC = "{pin}";\n' for net, pin in zip(PORTS, balls, strict=True)) +
            'NET "clk" PERIOD = 20 ns;\n')


def build(case, work, toolchain, seeds=1):
    code, _, _, _, _, balls, _ = case
    box = work / code
    box.mkdir()
    ucf = box / "test.ucf"
    ucf.write_text(constraints(balls), encoding="ascii")
    out = box / "out"
    proc = run_driver("--toolchain", str(toolchain), "--device", code,
                      "--source", str(SAMPLES / "top.v"), "--source", str(SAMPLES / "counter_core.v"),
                      "--top", "top", "--ucf", str(ucf), "--seeds", str(seeds), "--prom-bin", "--out", str(out))
    if proc.returncode:
        raise ValueError(f"{code} {proc.stdout} {proc.stderr}")
    return audit(case, out)


def audit(case, out):
    code, die, reference, count, pins, balls, speed = case
    info = json.loads((out / "result.json").read_bytes())
    image = (out / "design.bit").read_bytes()
    header, start = sp.parse_xilinx_bit_header(image)
    mapping = info["package_mapping"]
    xdl = (out / "routed.xdl").read_text()
    placed = dict(re.findall(r'inst "([^"]+)" "(?:IBUF|IOB)",placed \S+ (\w+)', xdl))
    assert placed == dict(zip(PORTS, SITES[die].split(), strict=True))
    router_die = sp.DERIVED_ROUTER_DEVICE.get(die, die)
    assert mapping["router_part"] == f"{router_die}-{reference}-{speed}".upper()
    assert mapping["ports"] == {p: dict(pin=b, **pins[b]) for p, b in zip(PORTS, balls)}
    assert mapping["available"] == len(pins) and mapping["bonded"] == count
    assert header["b"] == (die[2:] + code.split("-")[1].lower())
    assert info["idcode"] == f"0x{sp.EXPECTED_IDCODES[die]:08x}"
    assert info["part"] == code and info["timing_met"] and info["exported"]
    assert info["startup_clk"] == "Cclk" and info["ucf_check"]["assigned_pins"] == len(PORTS)
    assert len(info["crc_checks"]) == 2 and all(c["computed"] == c["expected"] for c in info["crc_checks"])
    assert (out / "design.bin").read_bytes() == image[start:]
    assert re.findall(r'LOC = "(\w+)"', (out / "router.ucf").read_text()) == SITES[die].split()
    assert hashlib.sha256(image).hexdigest() == info["bitstream_sha256"]
    return dict(part=code, router=mapping["router_part"], available=len(pins), bonded=count,
                assigned=" ".join(balls), header=header["b"], idcode=info["idcode"],
                timing_met=info["timing_met"], period_ns=info["timing"]["min_period_ns"],
                checked_crcs=len(info["crc_checks"]), bytes=len(image), sha256=info["bitstream_sha256"],
                payload_sha256=hashlib.sha256(image[start:]).hexdigest())


class MappedPackages(unittest.TestCase):
    def test_all_bonds_and_images(self):
        targets = {c[0]: c for c in cases()}
        self.assertEqual(len(targets), 69)
        with (ROOT / "results/open-spartan/packages.csv").open(encoding="ascii") as stream:
            records = list(csv.DictReader(stream))
        self.assertEqual(len(records), len(targets))
        self.assertEqual({r["part"] for r in records}, targets.keys())
        payloads = {}
        for row in records:
            code, die, ref, total, pins, balls, speed = targets[row["part"]]
            router_die = sp.DERIVED_ROUTER_DEVICE.get(die, die)
            self.assertEqual(row["router"], f"{router_die}-{ref}-{speed}".upper())
            self.assertEqual((int(row["available"]), int(row["bonded"])), (len(pins), total))
            self.assertLessEqual(len(pins), total)
            for field in ("site", "router_pin"):
                self.assertEqual(len({d[field] for d in pins.values()}), len(pins))
            self.assertEqual(row["assigned"].split(), balls)
            self.assertEqual(row["header"], die[2:] + code.split("-")[1].lower())
            self.assertEqual(int(row["idcode"], 16), sp.EXPECTED_IDCODES[die])
            self.assertEqual(row["checked_crcs"], "2")
            self.assertEqual(row["timing_met"], "True")
            self.assertTrue(0 < float(row["period_ns"]) <= 20)
            for field in ("sha256", "payload_sha256"):
                self.assertRegex(row[field], "^[0-9a-f]{64}$")
            # Compare PROM payloads for the same die and grade at identical sites.
            key = die, speed
            self.assertEqual(payloads.setdefault(key, row["payload_sha256"]), row["payload_sha256"])
            sample = SAMPLES / ("_".join(code.lower().split("-")[:2]) + ".ucf")
            if sample.is_file():
                self.assertEqual(sample.read_text(), constraints(balls))

    @unittest.skipUnless(os.getenv("FPGAFLOW_SPARTAN_TEST"), "set FPGAFLOW_SPARTAN_TEST for a Silinx run")
    def test_unavailable_pin_cannot_fall_through_to_router(self):
        code, die, _, _, pins, balls, _ = next(c for c in cases() if c[0] == "XC6SLX9-CPG196-2")
        # A real CSG324 pad with no matching ball name in CPG196.
        balls[0] = next(b for b in SITES[die].split() if b not in pins)
        with tempfile.TemporaryDirectory() as tmp:
            ucf = Path(tmp) / "bad.ucf"
            out = Path(tmp) / "out"
            ucf.write_text(constraints(balls), encoding="ascii")
            proc = run_driver("--toolchain", os.environ["FPGAFLOW_SPARTAN_TEST"], "--device", code,
                              "--source", str(SAMPLES / "top.v"), "--source", str(SAMPLES / "counter_core.v"),
                              "--top", "top", "--ucf", str(ucf), "--seeds", "1", "--out", str(out))
            self.assertEqual(proc.returncode, 1)
            self.assertIn("No verified route for pin", proc.stderr)
            self.assertFalse((out / "design.bit").exists())

    def test_reject_unknown_speed_and_package(self):
        for code in ("XA6SLX9-CSG225-2Q", "XA3S250E-CP132-4", "XC3S500E-CP132-5", "XC6SLX45-TQG144-3"):
            with self.assertRaises(sp.Refused):
                sp.resolve_device(code)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=default_toolchain())
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--part", action="append")
    args = parser.parse_args()
    args.work.mkdir(parents=True)
    todo = [c for c in cases() if not args.part or c[0] in args.part]
    if not todo or (args.part and len(todo) != len(args.part)):
        parser.error("Unknown or duplicate mapped part")
    def checked(case):
        try:
            return build(case, args.work, args.toolchain)
        except Exception as exc:
            print("FAILED", case[0], repr(exc), file=sys.stderr, flush=True)
            return None
    with ThreadPoolExecutor(args.jobs) as pool, args.csv.open("x", newline="", encoding="ascii") as stream:
        writer, count = None, 0
        for row in pool.map(checked, todo):
            if not row:
                continue
            if writer is None:
                writer = csv.DictWriter(stream, fieldnames=row, lineterminator="\n")
                writer.writeheader()
            writer.writerow(row)
            stream.flush()
            count += 1
            print(count, row["part"], flush=True)
        if count != len(todo):
            raise SystemExit(f"Only {count}/{len(todo)} builds passed")
