"""Offline EP4CE22F17 guards and required real Yosys / open P&R + SAT integration tests."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import open_ep4 as ep4

SAMPLE = ROOT / "results/open-ep4"
KIT = Path(os.environ.get("OPEN_EP4_KIT", Path(os.environ.get("LOCALAPPDATA", "")) / "LogicRook/open-ep4"))


def find_yosys():
    if os.environ.get("OPEN_EP4_YOSYS"):
        return Path(os.environ["OPEN_EP4_YOSYS"])
    # The checkout may lie two folders below a development tree that has the tools.
    for base in (ROOT, ROOT / "../.."):
        for rel in ("gui/target/release/toolchain/bin", "toolchain/bin"):
            for name in ("fpgaflow-synth.exe", "fpgaflow-synth"):
                cand = base / rel / name
                if cand.is_file():
                    return cand
    found = shutil.which("yosys")
    return Path(found) if found else ROOT / "toolchain/bin/fpgaflow-synth.exe"


YOSYS = find_yosys()


class TestOpenEP4(unittest.TestCase):
    def test_parts_table(self):
        tsv = ROOT / "lib/open_ep4.tsv"
        self.assertTrue(tsv.is_file(), "missing lib/open_ep4.tsv")
        header = tsv.read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(header, "device\tpart")
        parts = ep4.load_parts(tsv)
        expected = {
            "EP4CE22F17A7": "EP4CE22",
            "EP4CE22F17C6": "EP4CE22",
            "EP4CE22F17C7": "EP4CE22",
            "EP4CE22F17C8": "EP4CE22",
            "EP4CE22F17I7": "EP4CE22",
        }
        self.assertEqual(parts, expected)
        for unsupported in ("EP4CE22", "EP4CE22F17C8L", "EP4CE22F17C9L", "EP4CE22F17I8L",
                            "EP4CE22E22C6", "EP4CE22U14I7", "EP4CE22F17C6X"):
            self.assertNotIn(unsupported, parts)

    def test_pins(self):
        ep4.validate_pins(SAMPLE / "pins.tsv")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "pins.tsv"
            for data in (
                "clk R8",
                "clk R8\nled R8",
                "clk R8\nled A15\nx B1",
                "clk R8\nled A15\nled A15",
                "clk R8\nled A15\nrx D11\nrx2 D12",
                "clk R8\nled A15\nsw M1",
                "clk R8\nled A15\nsw M1\nrx D12",
                "clk R8\nled A15\ng0 C11\nrx D12",
            ):
                f.write_text(data, encoding="utf-8")
                with self.assertRaises(ValueError):
                    ep4.validate_pins(f)

    def test_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "kit.tgz"
            f.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ep4.unpack(f, Path(tmp))

    def test_guard(self):
        ff = {"type": "$_DFF_P_", "connections": {"C": [2], "D": [4], "Q": [3]}}
        net = {"ports": {"clk": {"direction": "input", "bits": [2]}, "led": {"direction": "output", "bits": [3]}},
               "netnames": {}, "cells": {"ff": ff}}
        ports = ep4.bind_ports(net, {"clk": "R8", "led": "A15"})
        route = dict(inputs=[], outputs=["A15"], absorbed={"A15": "ff"}, inverted_pins=[], chains=[],
                     les=[{"id": 0, "lut": "ff_rt", "ff": "ff"}], placement={"0": [38, 31, 2]})
        ep4.check_logic(net, ports)
        ep4.validate_route(net, ports, route, {})
        for change in (dict(absorbed={}), dict(placement={"0": [38, 32, 2]}), dict(inputs=["X1"]),
                       dict(inverted_pins=["A15"]), dict(placement={"0": [38, 29, 2]})):
            with self.assertRaises(ValueError):
                ep4.validate_route(net, ports, dict(route, **change), {})
        # Direct input feeding an output FF is supported via a 0-cycle combinational buffer at the input slot.
        _, in_info = ep4.check_logic(net, {"R8": 2, "A15": 3, "M1": 4})
        self.assertEqual(in_info["M1"]["mode"], "comb")
        # Explicitly inverted LED output (~q) uses pad inversion; inverted GPIO (~q) uses a 0-cycle comb LUT.
        inv_lut = {"type": "$lut", "parameters": {"WIDTH": "1", "LUT": "01"},
                   "connections": {"A": [3], "Y": [5]}}
        inv_net = {"ports": {"clk": {"direction": "input", "bits": [2]}, "led": {"direction": "output", "bits": [5]}},
                   "netnames": {}, "cells": {"ff": ff, "inv": inv_lut}}
        out_info, _ = ep4.check_logic(inv_net, {"R8": 2, "A15": 5})
        self.assertEqual(out_info["A15"]["mode"], "reg")
        self.assertTrue(out_info["A15"]["explicit_inv"] and out_info["A15"]["pad_inv"])
        gpio_out, _ = ep4.check_logic(inv_net, {"R8": 2, "C11": 5})
        self.assertEqual(gpio_out["C11"]["mode"], "comb")
        self.assertEqual(gpio_out["C11"]["absorb_lut"], "inv")
        self.assertFalse(gpio_out["C11"]["pad_inv"])
        # Multi-input combinational outputs, shared registers, and constants use 0-cycle comb outputs.
        xor_lut = {"type": "$lut", "parameters": {"WIDTH": "10", "LUT": "0110"},
                   "connections": {"A": [3, 4], "Y": [5]}}
        comb_net = {"ports": {"clk": {"direction": "input", "bits": [2]}, "led": {"direction": "output", "bits": [5]}},
                    "netnames": {}, "cells": {"ff": ff, "x": xor_lut}}
        comb_out, _ = ep4.check_logic(comb_net, {"R8": 2, "A15": 5})
        self.assertEqual(comb_out["A15"]["mode"], "comb")
        self.assertEqual(comb_out["A15"]["absorb_lut"], "x")
        comb_route = dict(inputs=[], outputs=["A15"], absorbed={}, comb_outputs={"A15": "x"},
                          inverted_pins=[], chains=[],
                          les=[{"id": 0, "lut": "ff_rt", "ff": "ff"}, {"id": 1, "lut": "x", "ff": None}],
                          placement={"0": [38, 31, 4], "1": [38, 31, 2]})
        ep4.validate_route(comb_net, {"R8": 2, "A15": 5}, comb_route, {})
        for bad_comb in (dict(comb_outputs={}), dict(comb_outputs={"A15": "wrong"}),
                         dict(placement={"0": [38, 31, 2], "1": [38, 31, 4]})):
            with self.assertRaises(ValueError):
                ep4.validate_route(comb_net, {"R8": 2, "A15": 5}, dict(comb_route, **bad_comb), {})
        shared_out, _ = ep4.check_logic(net, {"R8": 2, "A15": 3, "A13": 3, "B13": "1"})
        self.assertEqual(shared_out["A15"]["mode"], "reg")
        self.assertEqual(shared_out["A13"]["mode"], "comb")
        self.assertEqual(shared_out["B13"]["mode"], "comb")
        # Unused declared data inputs are allowed and marked mode='unused'.
        _, unused_in = ep4.check_logic(net, {"R8": 2, "A15": 3, "M1": 99})
        self.assertEqual(unused_in["M1"]["mode"], "unused")
        # Undriven output nets, clock-as-data, and clock-to-output are rejected.
        for invalid in ({"R8": 2, "A15": 4}, {"R8": 4, "A15": 3}, {"R8": 2, "A15": 2}):
            with self.assertRaises(ValueError):
                ep4.check_logic(net, invalid)

    def test_pin_groups_and_indices(self):
        for name, group in [
            ("leds", "out31"),
            ("gpio", "gpio32"),
            ("switches", "all"),
            ("gpio_d12", "gpioin_D12"),
            ("gpio_e10", "gpioin_E10"),
            ("gpio_e11", "gpioin_E11"),
            ("d11_led0", "d11_a15"),
            ("d11_leds", "d11_out31"),
            ("all_gpio", "all_gpio"),
            ("all_gpio_d11", "all_gpio_d11"),
            ("all_gpio_d12", "all_gpio_d12"),
            ("e10_leds", "e10_out31"),
            ("e11_led0", "e11_a15"),
        ]:
            self.assertEqual(ep4.validate_pins(SAMPLE / (name + ".tsv"))[1], group)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "p.tsv"
            for gin in ("D11", "D12", "E10", "E11"):
                tag = gin.lower()
                f.write_text(f"clk R8\nrx {gin}\nsw M1\n" + "\n".join(
                    f"l[{i}] {p}" for i, p in enumerate("A15 A13 B13 A11 D1 F3 B1 L3".split())), encoding="utf-8")
                self.assertEqual(ep4.validate_pins(f)[1], f"all_{tag}")
                f.write_text(f"clk R8\nrx {gin}\nl0 A15\ng0 C11\ng1 B11\ng2 A12\ng3 B12\n", encoding="utf-8")
                self.assertEqual(ep4.validate_pins(f)[1], f"{tag}_gpio32n")
        net = {"ports": {"pins": {"offset": 2, "upto": 1, "direction": "output", "bits": [10, 11]}}}
        pins = {"pins[2]": "A15", "pins[3]": "A13"}
        self.assertEqual(ep4.bind_ports(net, pins), {"A15": 11, "A13": 10})
        for bad in ({"pins[2]": "A15"}, dict(pins, extra="B1"), dict(pins, **{"pins[3]": "J15"})):
            with self.assertRaises(ValueError):
                ep4.bind_ports(net, bad)

    def test_real(self):
        if not os.environ.get("OPEN_EP4_KIT") and not os.environ.get("OPEN_EP4_YOSYS"):
            if not (KIT / "kit.tgz").is_file() or not YOSYS.is_file():
                self.skipTest(f"needs pinned EP4 kit ({KIT / 'kit.tgz'}) and Yosys ({YOSYS})")
        self.assertTrue((KIT / "kit.tgz").is_file(), f"missing pinned kit at {KIT / 'kit.tgz'}")
        self.assertTrue(YOSYS.is_file(), f"missing Yosys binary at {YOSYS}")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            child = tmp / "core.sv"
            child.write_text("module core(input logic clk,output logic led); logic [2:0] c=0; "
                             "always_ff @(posedge clk) c<=c+1'b1; assign led=c[2]; endmodule\n", encoding="utf-8")
            source = tmp / "counter.v"
            source.write_text("module design_top(input clk,output led); core sub(clk,led); endmodule\n", encoding="utf-8")
            cases = [
                ("top", "EP4CE22F17C6", [SAMPLE / "top.v"], "pins", "top"),
                ("multifile", "EP4CE22F17C6", [child, source], "pins", "design_top"),
                ("counter", "EP4CE22F17C6", [SAMPLE / "counter.v"], "leds", "top"),
                ("switches", "EP4CE22F17C6", [SAMPLE / "switches.v"], "switches", "sw"),
                ("gpio", "EP4CE22F17C6", [SAMPLE / "gpio.v"], "gpio", "top"),
                ("ring", "EP4CE22F17C6", [SAMPLE / "ring.v"], "pins", "top"),
                ("shift", "EP4CE22F17C6", [SAMPLE / "shift.v"], "pins", "top"),
                ("wide", "EP4CE22F17I7", [SAMPLE / "wide.v"], "leds", "top"),
                ("ring80", "EP4CE22F17C7", [SAMPLE / "ring80.v"], "pins", "top"),
                ("direct_sw", "EP4CE22F17C8", [SAMPLE / "direct_sw.v"], "switches", "sw"),
                ("gpio_d12", "EP4CE22F17A7", [SAMPLE / "gpio_rx.v"], "gpio_d12", "top"),
                ("gpio_e10", "EP4CE22F17C7", [SAMPLE / "gpio_rx.v"], "gpio_e10", "top"),
                ("gpio_e11", "EP4CE22F17C8", [SAMPLE / "gpio_rx.v"], "gpio_e11", "top"),
                ("comb_out", "EP4CE22F17C6", [SAMPLE / "comb_out.v"], "switches", "sw"),
                ("comb_seq", "EP4CE22F17C7", [SAMPLE / "comb_seq.v"], "gpio", "top"),
                ("d11_led0", "EP4CE22F17A7", [SAMPLE / "d11_led0.v"], "d11_led0", "top"),
                ("d11_leds", "EP4CE22F17I7", [SAMPLE / "d11_leds.v"], "d11_leds", "top"),
                ("all_gpio", "EP4CE22F17C8", [SAMPLE / "all_gpio.v"], "all_gpio", "top"),
                ("all_gpio_d11", "EP4CE22F17C6", [SAMPLE / "all_gpio_d11.v"], "all_gpio_d11", "top"),
                ("all_gpio_d12", "EP4CE22F17A7", [SAMPLE / "all_gpio_d11.v"], "all_gpio_d12", "top"),
                ("e10_leds", "EP4CE22F17C7", [SAMPLE / "d11_leds.v"], "e10_leds", "top"),
                ("e11_led0", "EP4CE22F17C8", [SAMPLE / "d11_led0.v"], "e11_led0", "top"),
                ("unused_in", "EP4CE22F17A7", [SAMPLE / "unused_in.v"], "switches", "sw"),
                ("comb_wide", "EP4CE22F17C6", [SAMPLE / "comb_wide.v"], "all_gpio_d12", "top"),
                ("cnt64", "EP4CE22F17C6", [SAMPLE / "cnt64.v"], "leds", "top"),
                ("ring152", "EP4CE22F17C7", [SAMPLE / "ring152.v"], "pins", "top"),
                ("ring160", "EP4CE22F17I7", [SAMPLE / "ring160.v"], "pins", "top"),
            ]

            def run(case):
                name, device, sources, pins, top = case
                out = tmp / ("test " + name)
                cmd = [sys.executable, "-I", ROOT / "scripts/open_ep4.py", "--device", device,
                       "--top", top, "--out", out, "--pins", SAMPLE / (pins + ".tsv"),
                       "--toolchain", KIT, "--yosys", YOSYS]
                for src in sources:
                    cmd.extend(["--source", src])
                result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
                self.assertEqual(result.returncode, 0, (name, result.stdout.decode(errors="replace")))
                data = (out / "design.rbf").read_bytes()
                self.assertEqual(len(data), 718569)
                report = json.loads((out / "summary.json").read_bytes())
                self.assertEqual(report["device"], device)
                self.assertEqual(ep4.digest(data), report["sha256"])
                self.assertEqual(report["register_step"], "SAT passed")
                print(name, json.dumps(report), flush=True)
                return name, report

            with ThreadPoolExecutor(4) as pool:
                reports = dict(pool.map(run, cases))

            self.assertEqual(len({r["sha256"] for r in reports.values()}), len(cases))
            self.assertEqual(reports["top"]["sha256"],
                             "fa65415c7f6ea6010b142855111fd20460662d5c3e6ca9aa55b10b9980357595")
            self.assertEqual(reports["counter"]["carry_chains"], 1)
            self.assertLess(reports["counter"]["logic_elements"], reports["counter"]["lut_only_count"])
            self.assertEqual(reports["shift"]["labs"], [30, 31, 32])
            self.assertEqual(reports["ring"]["logic_elements"], 48)

            # Multi-column (>3 LAB / >48 LE) builds on board-proven clock trees.
            self.assertEqual(reports["wide"]["logic_elements"], 56)
            self.assertGreaterEqual(len(reports["wide"]["lab_sites"]), 4)
            self.assertGreaterEqual(len({x for x, _ in reports["wide"]["lab_sites"]}), 2)
            self.assertTrue(reports["wide"]["clock_tree_proven"])

            self.assertGreaterEqual(reports["ring80"]["logic_elements"], 80)
            self.assertGreaterEqual(len(reports["ring80"]["lab_sites"]), 5)
            self.assertGreaterEqual(len({x for x, _ in reports["ring80"]["lab_sites"]}), 2)
            self.assertTrue(reports["ring80"]["clock_tree_proven"])
            ring80_pnr = json.loads((tmp / "test ring80/pnr.json").read_bytes())
            self.assertEqual(sum(1 for le in ring80_pnr["les"] if le["ff"]), 80)

            # Direct combinational inputs (0 input delay registers) + all 8 LEDs inverted via pad bits.
            sw_pnr = json.loads((tmp / "test direct_sw/pnr.json").read_bytes())
            self.assertEqual(len(sw_pnr["inverted_pins"]), 8)
            self.assertEqual(sum(1 for le in sw_pnr["les"] if le["ff"]), 8)

            # New GPIO input pin groups.
            self.assertEqual(reports["gpio_d12"]["bundle"], "gpioin_D12")
            self.assertEqual(reports["gpio_e10"]["bundle"], "gpioin_E10")
            self.assertEqual(reports["gpio_e11"]["bundle"], "gpioin_E11")

            # Pure combinational 0-register design with 8 combinational outputs (LUTs, pass-through, constants).
            comb_pnr = json.loads((tmp / "test comb_out/pnr.json").read_bytes())
            self.assertEqual(sum(1 for le in comb_pnr["les"] if le["ff"]), 0)
            self.assertEqual(len(reports["comb_out"]["comb_outputs"]), 8)

            # Mixed registered + pad-inverted LED + combinational LEDs/GPIOs + shared FF.
            self.assertEqual(len(reports["comb_seq"]["comb_outputs"]), 10)
            comb_seq_pnr = json.loads((tmp / "test comb_seq/pnr.json").read_bytes())
            self.assertEqual(comb_seq_pnr["inverted_pins"], ["A13"])
            self.assertEqual(sum(1 for le in comb_seq_pnr["les"] if le["ff"]), 6)

            # New zero-conflict composite D11 and switches+GPIO pin groups (up to 20 pins).
            self.assertEqual(reports["d11_led0"]["bundle"], "d11_a15")
            self.assertEqual(reports["d11_led0"]["comb_outputs"], ["A15"])
            self.assertEqual(reports["d11_leds"]["bundle"], "d11_out31")
            self.assertEqual(reports["all_gpio"]["bundle"], "all_gpio")
            self.assertEqual(len(reports["all_gpio"]["pins"]), 19)
            self.assertEqual(reports["all_gpio_d11"]["bundle"], "all_gpio_d11")
            self.assertEqual(len(reports["all_gpio_d11"]["pins"]), 20)

            # New D12/E10/E11 composite pin groups, unused inputs, large combinational, and 10..12 LAB builds.
            self.assertEqual(reports["all_gpio_d12"]["bundle"], "all_gpio_d12")
            self.assertEqual(len(reports["all_gpio_d12"]["pins"]), 20)
            self.assertEqual(reports["e10_leds"]["bundle"], "e10_out31")
            self.assertEqual(reports["e11_led0"]["bundle"], "e11_a15")
            self.assertEqual(reports["unused_in"]["unused_inputs"], ["B9", "E1", "M15", "T8"])
            comb_wide_pnr = json.loads((tmp / "test comb_wide/pnr.json").read_bytes())
            self.assertEqual(sum(1 for le in comb_wide_pnr["les"] if le["ff"]), 0)
            self.assertEqual(len(reports["comb_wide"]["comb_outputs"]), 12)
            self.assertGreaterEqual(reports["comb_wide"]["lut_only_count"], 14)
            self.assertGreaterEqual(reports["comb_wide"]["logic_elements"], 21)
            self.assertEqual(len(reports["comb_wide"]["lab_sites"]), 3)
            self.assertGreaterEqual(reports["cnt64"]["lut_only_count"], 80)
            self.assertGreaterEqual(reports["cnt64"]["logic_elements"], 80)
            self.assertGreaterEqual(len(reports["cnt64"]["lab_sites"]), 6)
            cnt64_pnr = json.loads((tmp / "test cnt64/pnr.json").read_bytes())
            self.assertEqual(sum(1 for le in cnt64_pnr["les"] if le["ff"]), 64)
            self.assertEqual(reports["ring152"]["logic_elements"], 152)
            self.assertEqual(len(reports["ring152"]["lab_sites"]), 10)
            ring152_pnr = json.loads((tmp / "test ring152/pnr.json").read_bytes())
            self.assertEqual(sum(1 for le in ring152_pnr["les"] if le["ff"]), 152)
            self.assertEqual(reports["ring160"]["logic_elements"], 160)
            self.assertGreaterEqual(len(reports["ring160"]["lab_sites"]), 10)
            ring160_pnr = json.loads((tmp / "test ring160/pnr.json").read_bytes())
            self.assertEqual(sum(1 for le in ring160_pnr["les"] if le["ff"]), 160)

            # Reject unsupported 1.0V ("L") and non-F17 parts via CLI without exporting design.rbf.
            for bad_dev in ("EP4CE22F17C8L", "EP4CE22E22C6", "EP4CE22"):
                bad_out = tmp / ("bad_" + bad_dev)
                res = subprocess.run([
                    sys.executable, "-I", ROOT / "scripts/open_ep4.py", "--device", bad_dev,
                    "--top", "top", "--out", bad_out, "--pins", SAMPLE / "pins.tsv",
                    "--toolchain", KIT, "--yosys", YOSYS, "--source", SAMPLE / "top.v",
                ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
                self.assertNotEqual(res.returncode, 0)
                self.assertFalse((bad_out / "design.rbf").exists())

            # Negative SAT control 1: flip all bits of one mapped register's lookup table.
            miter = (tmp / "test top/miter.v").read_text(encoding="utf-8")
            faulty = miter.replace("wire z0 = ", "wire z0 = ~(")
            line = next(s for s in faulty.splitlines() if s.startswith("wire z0 = "))
            (tmp / "fault.v").write_text(faulty.replace(line, line[:-1] + ");"), encoding="utf-8")
            p = subprocess.run([YOSYS.resolve(), "-p", "read_verilog fault.v; prep -top miter; sat -prove bad 0"],
                               cwd=tmp, capture_output=True, check=True)
            self.assertIn(b"model found: FAIL", p.stdout)

            # Negative SAT control 2: corrupt pad inversion bit on direct_sw's miter.
            sw_miter = (tmp / "test direct_sw/miter.v").read_text(encoding="utf-8")
            (tmp / "fault_inv.v").write_text(sw_miter.replace("^ 1'b1)", "^ 1'b0)", 1), encoding="utf-8")
            p2 = subprocess.run([YOSYS.resolve(), "-p", "read_verilog fault_inv.v; prep -top miter; sat -prove bad 0"],
                                cwd=tmp, capture_output=True, check=True)
            self.assertIn(b"model found: FAIL", p2.stdout)

            # Negative SAT control 3: corrupt one combinational output LUT in comb_out's miter.
            comb_miter = (tmp / "test comb_out/miter.v").read_text(encoding="utf-8")
            c_line = next(s for s in comb_miter.splitlines() if s.startswith("wire z"))
            (tmp / "fault_comb.v").write_text(
                comb_miter.replace(c_line, c_line.replace(" = ", " = ~(")[:-1] + ");", 1), encoding="utf-8")
            p3 = subprocess.run([YOSYS.resolve(), "-p", "read_verilog fault_comb.v; prep -top miter; sat -prove bad 0"],
                                cwd=tmp, capture_output=True, check=True)
            self.assertIn(b"model found: FAIL", p3.stdout)

            # Negative RBF readback control 4: clear a frame-+8 C2BUF bit on a comb output and repair CRC.
            with tempfile.TemporaryDirectory() as rtmp:
                rroot = Path(rtmp)
                ep4.unpack(KIT / "kit.tgz", rroot)
                base = ep4.prepare(rroot)
                shutil.copy(tmp / "test comb_out/prov.json", rroot / "work/prov.json")
                rb = type(base).load(tmp / "test comb_out/design.rbf")
                c_route = json.loads((tmp / "test comb_out/pnr.json").read_bytes())
                c_grp = ep4.read(rroot, "fuzz/io_paths_all.json")
                c_loc = {int(i): tuple(s) for i, s in c_route["placement"].items()}
                # Flip frame-+8 C2BUF bit of A15 at (38, 31, 2) and repair CRCs.
                grid = ep4.read(rroot, "fuzz/lab_grid.json")
                from rlabel import relbyte
                c2_pos = (grid["col"]["38"] + 8, *relbyte(*grid["row"]["31"], ep4.OFFSETS[1]))
                rb.set_bit(*c2_pos, 0)
                rb.fix_crcs()
                with self.assertRaisesRegex(ValueError, "unexplained configuration changes"):
                    ep4.verify_image(rroot, type(base)(base.d), rb, c_route, c_grp, c_loc)
                # Even if prov.json is forged to omit C2BUF=1, direct RBF readback still catches it.
                prov = ep4.read(rroot, "work/prov.json")
                prov[",".join(map(str, c2_pos))] = [0, "C2BUF"]
                (rroot / "work/prov.json").write_text(json.dumps(prov), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "missing C2BUF bit"):
                    ep4.verify_image(rroot, type(base)(base.d), rb, c_route, c_grp, c_loc)


if __name__ == "__main__":
    unittest.main()
