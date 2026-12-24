#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Replay the extra MachXO3LF orders using the installed native tools."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "results/open-lattice/machxo.csv"
ORDERS = ROOT / "lib/open_lattice_machxo.tsv"
PINS = ROOT / "lib/open_lattice_machxo_pins.tsv"
FIELDS = "device die package part simulation formal timing bytes sha256 router idcode".split()
SOURCE = """module count(input clk, output led);
    reg [4:0] ctr = 0;
    always @(posedge clk) ctr <= ctr + 1;
    assign led = ctr[4];
endmodule
"""


def rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream, delimiter="\t" if path.suffix == ".tsv" else ","))


def run(cli, item, pin_map=PINS, fixed=None):
    part = item["part"]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        out = work / "out"
        (work / "count.v").write_text(SOURCE)
        env = dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        pin_args = ["--auto-pins"]
        if fixed:
            pin_args = [work / "test.lpf"]
            pin_args[0].write_text("".join(
                f'LOCATE COMP "{port}" SITE "{ball}";\nIOBUF PORT "{port}" IO_TYPE=LVCMOS33;\n'
                for port, ball in zip(("clk", "led"), fixed)))
        result = subprocess.run(
            [cli, "build", work / "count.v", *pin_args, "--top", "count", "--device", part,
             "--freq", "50", "--seeds", "1", "--rebuild", "-o", out],
            env=env, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError(f"{part}\n{result.stdout[-1400:]}\n{result.stderr[-800:]}")
        report = json.loads((out / "flow.json").read_text())
        assert report["part"] == part and report["device"] == item["device"]
        assert report["package"] == item["package"] and not report["reused"]
        assert report["check"]["state"] == report["formal"]["state"] == "pass"
        assert report["timing"]["state"] == "met"
        data = (out / "design.bit").read_bytes()
        xo3d = item["die"].startswith("LCMXO3D-")
        start = b"LSCC" if xo3d else b""
        assert data.startswith(start + b"\xff\0Part: " + part.encode() + b"\0")
        lead = bytes.fromhex("bdb3" + "ff" * (18 if xo3d else 2) + "3b000000e2000000")
        pos = data.index(lead) + len(lead)
        assert int.from_bytes(data[pos:pos+4], "big") == int(item["idcode"], 16)
        assert sha256(data).hexdigest() == report["sha256"]
        config = (out / "design.config").read_text().splitlines()
        assert f".device {item['die']}" in config and f".comment Part: {part}" in config
        pads = {p["pin"]: p for p in (rows(pin_map) if pin_map else ())
                if p["die"] == item["die"] and p["package"] == item["package"]}
        if fixed or pads:
            locations = dict(re.findall(r'LOCATE COMP "([^"]+)" SITE "([^"]+)";',
                                        (out / "pins.lpf").read_text()))
            assert set(locations) == {"clk", "led"}
            cells = json.loads((out / "post_pnr.json").read_text())["modules"]["top"]["cells"]
            for port, pin in locations.items():
                att = cells[port + "$tr_io"]["attributes"]
                if fixed:
                    assert pin == dict(zip(("clk", "led"), fixed))[port]
                if pads:
                    assert att["LOC"] == pads[pin]["router_pin"]
                    assert att["NEXTPNR_BEL"] == pads[pin]["bel"]
                else:
                    assert str(att["LOC"]).strip() == pin, (part, att["LOC"], pin)
        print("pass", part, flush=True)
        return dict(item, simulation="pass", formal="pass", timing="met", bytes=len(data),
                    sha256=report["sha256"])



def check_package(cli, group, orders=ORDERS, pin_map=PINS):
    die, package = group
    order = next(r for r in rows(orders) if (r["die"], r["package"]) == group)
    pads = [p for p in rows(pin_map) if (p["die"], p["package"]) == group]
    names = ["clk", "d"] + [f"y{i}" for i in range(len(pads) - 2)]
    source = ("module check(input clk, input d," + ",".join("output " + x for x in names[2:])
              + "); reg q = 0; always @(posedge clk) q <= d;\n"
              + "".join(f"assign {x} = q;\n" for x in names[2:]) + "endmodule\n")
    constraints = "".join(f'LOCATE COMP "{port}" SITE "{p["pin"]}";\n'
                          f'IOBUF PORT "{port}" IO_TYPE=LVCMOS33;\n'
                          for port, p in zip(names, pads))
    with tempfile.TemporaryDirectory() as tmp:
        w = Path(tmp)
        (w / "check.v").write_text(source)
        (w / "check.lpf").write_text(constraints)
        cmd = [cli, "build", w / "check.v", w / "check.lpf", "--device", order["part"],
               "--top", "check", "--seeds", "1", "--rebuild", "-o", w / "out"]
        result = subprocess.run(cmd, env=dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp),
                                capture_output=True, text=True, errors="replace", timeout=180)
        if result.returncode:
            raise RuntimeError(f"{group}\n{result.stdout[-1500:]}\n{result.stderr[-800:]}")
        out = w / "out"
        report = json.loads((out / "flow.json").read_text())
        assert report["check"]["state"] == report["formal"]["state"] == "pass"
        cells = json.loads((out / "post_pnr.json").read_text())["modules"]["top"]["cells"]
        for port, pad in zip(names, pads):
            att = cells[port + "$tr_io"]["attributes"]
            assert (att["LOC"], att["NEXTPNR_BEL"]) == (pad["router_pin"], pad["bel"])
        print("pass", die, package, len(names), "pins", flush=True)
        return die, package, order["part"], len(names), report["sha256"]



def refusals(cli):
    good = 'LOCATE COMP "clk" SITE "38";\nLOCATE COMP "led" SITE "39";\n'
    regular = "LCMXO3LF-640E-5TG100I"
    for name, part, text in [
            ("unknown_pad", regular, good.replace("38", "999")),
            ("duplicate", regular, good.replace("38", "39")),
            ("incomplete", regular, good.splitlines()[0]),
            ("inconsistent_die", "LCMXO3LF-1300C-5TG100I", good),
            ("multiple_sites", regular, good.replace(";\nLOCATE", "; LOCATE"))]:
        with tempfile.TemporaryDirectory() as tmp:
            w = Path(tmp)
            (w / "count.v").write_text(SOURCE)
            (w / "test.lpf").write_text(text)
            process = subprocess.run(
                [cli, "build", w / "count.v", w / "test.lpf", "--device", part,
                 "--top", "count", "--rebuild", "-o", w / "out"],
                env=dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp),
                capture_output=True, timeout=120)
            assert process.returncode and not (w / "out/design.bit").exists(), name
            print("refused", name)


class MachXO(unittest.TestCase):
    def test_orders(self):
        orders, tested = rows(ORDERS), rows(EVIDENCE)
        self.assertEqual(len(orders), 59)
        self.assertEqual(len({row["part"] for row in orders}), 59)
        self.assertEqual(len(orders), len(tested))
        for row, trial in zip(orders, tested):
            self.assertEqual(row, {k: trial[k] for k in row})
            self.assertEqual(trial["formal"], "pass")
            self.assertEqual(trial["simulation"], "pass")
            self.assertEqual(trial["timing"], "met")
            self.assertRegex(trial["sha256"], r"^[a-f0-9]{64}$")
            self.assertGreater(int(trial["bytes"]), 1000)
            self.assertNotRegex(row["part"], r"1300C-\d(MG132|TG100)")

    def test_distinct_sites(self):
        pins = rows(PINS)
        self.assertEqual(len(pins), 391)
        sweeps = rows(EVIDENCE.with_name("machxo_pins.csv"))
        actual = {(s["die"], s["package"]): int(s["pins"]) for s in sweeps}
        expected = {}
        for p in pins:
            key = p["die"], p["package"]
            expected[key] = expected.get(key, 0) + 1
        self.assertEqual(actual, expected)
        for key in ("pin", "router_pin", "site", "bel"):
            self.assertEqual(len(pins), len({(p["die"], p["package"], p[key]) for p in pins}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--cli", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--pins-output", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    args, rest = parser.parse_known_args()
    if args.cli:
        refusals(args.cli.resolve())
    if args.cli and args.pins_output:
        groups = sorted({(p["die"], p["package"]) for p in rows(PINS)})
        with ThreadPoolExecutor(args.jobs) as pool:
            checks = list(pool.map(lambda group: check_package(args.cli.resolve(), group), groups))
        with args.pins_output.open("w", newline="") as stream:
            writer = csv.writer(stream, lineterminator="\n")
            writer.writerow(("die", "package", "part", "pins", "sha256"))
            writer.writerows(checks)
    if args.cli and (args.output or not args.pins_output):
        with ThreadPoolExecutor(args.jobs) as pool:
            trials = list(pool.map(lambda item: run(args.cli.resolve(), item), rows(ORDERS)))
        if args.output:
            with args.output.open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(trials)
    unittest.main(argv=[__file__, *rest])
