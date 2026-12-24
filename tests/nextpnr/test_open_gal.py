"""Offline GAL tests. --sweep performs real Yosys builds and optional Galette cross-checks."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "results/open-gal"
sys.path.insert(0, str(ROOT / "scripts"))
import open_gal as gal
import open_gal_pins as gal_pins

GALETTE_LAYOUTS = frozenset({"GAL16V8", "GAL20V8", "GAL22V10", "GAL20RA10"})


def _find_yosys():
    for candidate in (
        ROOT.parent.parent / "toolchain/bin/fpgaflow-synth.exe",
        ROOT.parent.parent / "toolchain/bin/fpgaflow-synth",
        ROOT / "bin/fpgaflow-synth.exe",
        ROOT / "bin/fpgaflow-synth",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


YOSYS = _find_yosys()


class TestGal(unittest.TestCase):
    def test_readback(self):
        for name in sorted(set(gal.parts().values())):
            l = gal.Layout(name)
            pin = l.outputs[0]
            fits = {pin: (False, ((3,),))}
            bits = gal.encode(l, fits, set(), "LOGIROOK")
            self.assertEqual(len(bits), l.count)
            raw = gal.jedec(l, "test", bits)
            self.assertEqual(gal.decode(raw, l), bits)
            gal.verify(l, bits, {pin: 2}, set(), {3: 2}, 3)
            bad = list(bits)
            bad[l.rows * l.width] ^= 1
            changed = gal.jedec(l, "test", bad)
            with self.assertRaisesRegex(ValueError, "readback"):
                gal.verify(l, gal.decode(changed, l), {pin: 2}, set(), {3: 2}, 3)
            with self.assertRaisesRegex(ValueError, "checksum"):
                gal.decode(raw.replace(b"G0", b"G1"), l)
            if l.vp8:
                bad_ac2 = list(bits)
                bad_ac2[-1] ^= 1
                with self.assertRaisesRegex(ValueError, "AC2"):
                    gal.verify(l, bad_ac2, {pin: 2}, set(), {3: 2}, 3)

    def test_layout_counts_and_palce22v10_prefix(self):
        expected = {
            "GAL16V8": 2194,
            "GAL20V8": 2706,
            "GAL16VP8": 2202,
            "GAL20VP8": 2714,
            "GAL22V10": 5892,
            "PALCE22V10": 5828,
            "GAL18V10": 3540,
            "GAL26CV12": 6432,
            "GAL20RA10": 3274,
            "GAL20XV10": 1671,
        }
        self.assertEqual(set(gal.parts().values()), set(expected))
        for name, count in expected.items():
            self.assertEqual(gal.Layout(name).count, count)
        # PALCE22V10 (5,828 fuses) matches fuses 0..5827 of GAL22V10 (5,892 fuses) bit-for-bit.
        l_gal = gal.Layout("GAL22V10")
        l_palce = gal.Layout("PALCE22V10")
        fits = {23: (False, ((3, -4), (-3, 4))), 22: (True, ((3, 4),))}
        regs = {23}
        g_bits = gal.encode(l_gal, fits, regs, "LOGIROOK", {22: (5,)})
        p_bits = gal.encode(l_palce, fits, regs, "LOGIROOK", {22: (5,)})
        self.assertEqual(len(g_bits), 5892)
        self.assertEqual(len(p_bits), 5828)
        self.assertEqual(p_bits, g_bits[:5828])

    def test_minimize(self):
        rng = random.Random(42)
        for n in range(1, 6):
            full = (1 << (1 << n)) - 1
            for _ in range(50):
                truth = rng.randint(0, full)
                inv, terms = gal.cover(truth, list(range(1, n + 1)), full)
                for i in range(1 << n):
                    result = any(all(bool(i & (1 << (abs(v) - 1))) == (v > 0) for v in t)
                                 for t in terms)
                    self.assertEqual(result ^ inv, bool(truth & (1 << i)))
        self.assertEqual(gal.cover(254, [1, 2, 3], 255), (True, ((-1, -2, -3),)))
        self.assertEqual(gal.cover(254, [1, 2, 3], 255, polarities=(False,))[0], False)

    def test_ascending_and_offset_ports(self):
        ports = {"a": dict(direction="input", bits=[2, 3], offset=4, upto=1),
                 "y": dict(direction="output", bits=[2, 3], offset=1)}
        truth, _, signals, _ = gal.mapped(dict(ports=ports, cells={}),
            {"a[4]": 2, "a[5]": 3, "y[1]": 18, "y[2]": 19}, gal.Layout("GAL16V8"))
        self.assertEqual(truth, {18: signals[3], 19: signals[2]})
        self.assertEqual(signals, {2: 10, 3: 12})

    def test_inverted_fit_when_positive_cover_exceeds_cutoff(self):
        # The positive cover needs 2**9 products, the complement only nine.
        full = (1 << (1 << 18)) - 1
        mask = full
        for n in range(0, 18, 2):
            step = 1 << n
            group = (1 << (3 * step)) - 1
            while step < (1 << 16):
                group |= group << (step * 4)
                step *= 2
            mask &= group
        inverted, terms = gal.cover(mask, list(range(1, 19)), full)
        self.assertTrue(inverted)
        self.assertEqual(len(terms), 9)

    def test_invalid_pins(self):
        for s in ("set_io x 2\nset_io y P2", "set_io y 2\nset_io y 3", "set_io x 0", "pin a 1"):
            with self.assertRaises(ValueError):
                gal.read_pins(s)
        l = gal.Layout("GAL16V8")
        module = dict(ports={"a": dict(direction="input", bits=[2]),
                             "y": dict(direction="output", bits=[2])}, cells={})
        for pins in ({"a": 1}, {"a": 10, "y": 19}, {"a": 3, "y": 2}, {"a": 4, "y": 19, "x": 5}):
            with self.assertRaises(ValueError):
                gal.mapped(module, pins, l)
        # Center-power layouts must reject their true VCC/GND pins and accept non-power pins.
        for name, bad_pins, good_in, good_out in (
            ("GAL16VP8", (5, 15), 20, 14),
            ("GAL20VP8", (6, 18), 24, 17),
            ("GAL18V10", (10, 20), 8, 9),
            ("GAL26CV12", (7, 21), 28, 20),
        ):
            ly = gal.Layout(name)
            for bad in bad_pins:
                with self.assertRaises(ValueError, msg=(name, bad)):
                    gal.mapped(module, {"a": bad, "y": good_out}, ly)
            truth, _, signals, _ = gal.mapped(module, {"a": good_in, "y": good_out}, ly)
            self.assertEqual(truth, {good_out: signals[good_in]})

    def test_product_limit(self):
        with self.assertRaisesRegex(ValueError, "product terms"):
            gal.encode(gal.Layout("GAL20RA10"), {23: (False, ((3,),)*5)}, set(), "LOGIROOK")
        with self.assertRaisesRegex(ValueError, "product terms"):
            gal.encode(gal.Layout("GAL18V10"), {19: (False, ((3,),)*9)}, set(), "LOGIROOK")
        # Pins 14 and 15 on GAL18V10 have 10 product terms.
        bits = gal.encode(gal.Layout("GAL18V10"), {15: (False, ((3,),)*10)}, set(), "LOGIROOK")
        self.assertEqual(len(bits), 3540)

    def test_plcc28_and_package_pin_mapping(self):
        expected_28 = {
            2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6,
            9: 7, 10: 8, 11: 9, 12: 10, 13: 11, 14: 12,
            16: 13, 17: 14, 18: 15, 19: 16, 20: 17, 21: 18,
            23: 19, 24: 20, 25: 21, 26: 22, 27: 23, 28: 24,
        }
        for pkg in ("PLCC28", "SSOP28", "LCC28"):
            self.assertTrue(gal_pins.is_28pin_package(pkg))
            logical, pin_map = gal_pins.normalize_pins({f"p{k}": k for k in expected_28}, pkg, 24)
            self.assertEqual(logical, {f"p{k}": v for k, v in expected_28.items()})
            self.assertEqual(pin_map["p2"], {"physical": 2, "logical": 1})
            self.assertEqual(pin_map["p27"], {"physical": 27, "logical": 23})
            for phys, dip in expected_28.items():
                self.assertEqual(gal_pins.physical_pin(dip, pkg), phys)
            for bad in (0, 1, 8, 15, 22, 29):
                with self.assertRaisesRegex(ValueError, "NC, reserved, or out of range"):
                    gal_pins.normalize_pins({"a": bad}, pkg, 24)
            # Physical pins 14 (GND) and 28 (VCC) map to DIP 12 and 24 and fail mapped().
            module = dict(ports={"a": dict(direction="input", bits=[2]),
                                 "y": dict(direction="output", bits=[2])}, cells={})
            for power_pin in (14, 28):
                norm, _ = gal_pins.normalize_pins({"a": power_pin, "y": 27}, pkg, 24)
                with self.assertRaises(ValueError):
                    gal.mapped(module, norm, gal.Layout("GAL22V10"))
        # Native 28-pin packages (DIP28 and 1:1 PLCC28 for GAL26CV12) map pins 1..28 1:1.
        self.assertFalse(gal_pins.is_28pin_package("DIP28"))
        self.assertFalse(gal_pins.is_28pin_package("PLCC28", 28))
        for pkg in ("DIP28", "PLCC28"):
            logical, _ = gal_pins.normalize_pins({"a": 1, "b": 8, "c": 22, "y": 15}, pkg, 28)
            self.assertEqual(logical, {"a": 1, "b": 8, "c": 22, "y": 15})
            self.assertEqual(gal_pins.physical_pin(28, pkg, 28), 28)
            with self.assertRaises(ValueError):
                gal_pins.normalize_pins({"a": 29}, pkg, 28)
        # GAL20VP8 PLCC28 power pins are physical 7 (logical 6 VCC) and 21 (logical 18 GND).
        module = dict(ports={"a": dict(direction="input", bits=[2]),
                             "y": dict(direction="output", bits=[2])}, cells={})
        for power_pin in (7, 21):
            norm, _ = gal_pins.normalize_pins({"a": power_pin, "y": 26}, "PLCC28", 24)
            with self.assertRaises(ValueError):
                gal.mapped(module, norm, gal.Layout("GAL20VP8"))
        for pkg in ("DIP20", "SOIC20", "TSSOP20", "PLCC20", "CERDIP20", "LCC20"):
            self.assertFalse(gal_pins.is_28pin_package(pkg))
            logical, _ = gal_pins.normalize_pins({"a": 3, "y": 19}, pkg, 20)
            self.assertEqual(logical, {"a": 3, "y": 19})
            with self.assertRaises(ValueError):
                gal_pins.normalize_pins({"a": 21}, pkg, 20)
            with self.assertRaises(ValueError):
                gal_pins.normalize_pins({"a": 3}, pkg, 24)
        for pkg in ("DIP24", "SOIC24", "TSSOP24", "CERDIP24"):
            self.assertFalse(gal_pins.is_28pin_package(pkg))
            logical, _ = gal_pins.normalize_pins({"a": 3, "y": 23}, pkg, 24)
            self.assertEqual(logical, {"a": 3, "y": 23})
            with self.assertRaises(ValueError):
                gal_pins.normalize_pins({"a": 25}, pkg, 24)
            with self.assertRaises(ValueError):
                gal_pins.normalize_pins({"a": 3}, pkg, 20)

    def test_dedicated_power_down_pin4(self):
        detailed = gal.parts(with_package=True)
        zd_parts = [code for code in detailed if gal_pins.is_dedicated_pd(code)]
        self.assertEqual(len(zd_parts), 14)
        for code, (layout_name, package) in detailed.items():
            expected_pins = gal.Layout(layout_name).pins
            phys_pin4 = gal_pins.physical_pin(4, package, expected_pins)
            phys_pin5 = gal_pins.physical_pin(5, package, expected_pins)
            if gal_pins.is_dedicated_pd(code):
                self.assertEqual(gal_pins.reserved_logical_pins(code), {4})
                with self.assertRaisesRegex(ValueError, "dedicated power-down"):
                    gal_pins.normalize_pins({"b": phys_pin4}, package, expected_pins, part=code)
                with self.assertRaisesRegex(ValueError, "dedicated power-down"):
                    gal_pins.validate_part_pins(code, {"b": 4}, package)
                logical, _ = gal_pins.normalize_pins({"b": phys_pin5}, package, expected_pins, part=code)
                self.assertEqual(logical, {"b": 5})
            else:
                self.assertEqual(gal_pins.reserved_logical_pins(code), set())
                logical, _ = gal_pins.normalize_pins({"b": phys_pin4}, package, expected_pins, part=code)
                self.assertEqual(logical, {"b": 4})
        # End-to-end build() must reject standard PCFs (which use logical pin 4) on *ZD parts.
        for code, pcf_name in (
            ("GAL16V8ZD-12QP", "16v8.pcf"),
            ("GAL16LV8ZD-15QJ", "16v8.pcf"),
            ("GAL20V8ZD-12QP", "20v8.pcf"),
            ("GAL20V8ZD-12QJ", "20v8-plcc28.pcf"),
            ("GAL20LV8ZD-15QJ", "20v8-plcc28.pcf"),
            ("GAL22LV10ZD-15QJ", "22v10-plcc28.pcf"),
        ):
            with tempfile.TemporaryDirectory() as d:
                out = Path(d) / "out"
                with self.assertRaisesRegex(ValueError, "dedicated power-down"):
                    gal.build(SimpleNamespace(
                        device=code, top="top", source=[DATA / "top.v"],
                        pcf=DATA / pcf_name, yosys="yosys-unused", out=out,
                    ))
                self.assertFalse(out.exists())

    def test_catalog_packages_and_sample_pcfs(self):
        plain = gal.parts()
        detailed = gal.parts(with_package=True)
        self.assertEqual(set(plain), set(detailed))
        self.assertGreaterEqual(len(detailed), 700)
        for code, (layout_name, package) in detailed.items():
            self.assertEqual(plain[code], layout_name)
            self.assertIn(package, gal_pins.PACKAGES)
            expected_pins = gal.Layout(layout_name).pins
            if not (package == "PLCC28" and expected_pins == 28):
                self.assertEqual(gal_pins.PACKAGES[package][0], expected_pins)
            pcf = sweep_pcf(code, layout_name, package)
            raw = gal.read_pins(pcf.read_text(encoding="utf-8-sig"))
            logical, _ = gal_pins.normalize_pins(raw, package, expected_pins, part=code)
            if gal_pins.is_dedicated_pd(code):
                self.assertNotIn(4, logical.values())
        # Every 24-pin-layout PLCC-28 sample PCF must normalize to the exact same logical pins as its DIP PCF.
        for stem in ("20v8", "22v10", "ce22v10", "20vp8", "20ra10", "20xv10", "20v8-zd"):
            dip_pins = gal.read_pins((DATA / f"{stem}.pcf").read_text(encoding="utf-8-sig"))
            plcc_raw = gal.read_pins((DATA / f"{stem}-plcc28.pcf").read_text(encoding="utf-8-sig"))
            plcc_norm, _ = gal_pins.normalize_pins(plcc_raw, "PLCC28", 24)
            self.assertNotEqual(plcc_raw, dip_pins)
            self.assertEqual(plcc_norm, dip_pins)
        # Native 28-pin GAL26CV12 PLCC-28 PCF maps 1:1 with DIP-28.
        dip28 = gal.read_pins((DATA / "26cv12.pcf").read_text(encoding="utf-8-sig"))
        plcc28_28 = gal.read_pins((DATA / "26cv12-plcc28.pcf").read_text(encoding="utf-8-sig"))
        self.assertEqual(gal_pins.normalize_pins(plcc28_28, "PLCC28", 28)[0], dip28)
        # Every dedicated-PD (*ZD) PCF must avoid logical pin 4.
        for name, pkg, pins_n in (
            ("16v8-zd.pcf", "DIP20", 20),
            ("20v8-zd.pcf", "DIP24", 24),
            ("20v8-zd-plcc28.pcf", "PLCC28", 24),
            ("22v10-zd-plcc28.pcf", "PLCC28", 24),
        ):
            raw = gal.read_pins((DATA / name).read_text(encoding="utf-8-sig"))
            norm, _ = gal_pins.normalize_pins(raw, pkg, pins_n)
            self.assertNotIn(4, norm.values())

    @unittest.skipUnless(YOSYS, "Yosys binary not found")
    def test_real_builds_new_layouts_and_features(self):
        def run_build(part, verilog, pcf_text):
            with tempfile.TemporaryDirectory() as d:
                tmp = Path(d)
                src = tmp / "top.v"
                pcf = tmp / "pins.pcf"
                out = tmp / "out"
                src.write_text(verilog, encoding="ascii")
                pcf.write_text(pcf_text, encoding="ascii")
                report = gal.build(SimpleNamespace(
                    device=part, top="top", source=[src], pcf=pcf, yosys=YOSYS, out=out,
                ))
                jed = (out / "design.jed").read_bytes()
                return report, gal.decode(jed, gal.Layout(report["layout"]))

        # 1. PALCE22V10 (5,828 fuses) matches GAL22V10 (5,892 fuses) on fuses 0..5827.
        v_cnt = (DATA / "top.v").read_text(encoding="ascii")
        r_gal, b_gal = run_build("GAL22V10D-10LP", v_cnt, (DATA / "22v10.pcf").read_text())
        r_pal_dip, b_pal_dip = run_build("PALCE22V10H-10PC", v_cnt, (DATA / "ce22v10.pcf").read_text())
        r_pal_plcc, b_pal_plcc = run_build("PALCE22V10H-5JC/5", v_cnt, (DATA / "ce22v10-plcc28.pcf").read_text())
        self.assertEqual(r_pal_dip["fuses"], 5828)
        self.assertEqual(b_pal_dip, b_gal[:5828])
        self.assertEqual(b_pal_plcc, b_pal_dip)

        # 2. GAL16VP8 / GAL20VP8 center-power inputs (pin 20 / pin 24) and OE pin in comb mode.
        v_comb = "module top(input a, b, c, output y); assign y = (a & b) ^ c; endmodule\n"
        r16p, b16p = run_build("GAL16VP8B-15LP", v_comb, "set_io a 20\nset_io b 10\nset_io c 1\nset_io y 14\n")
        self.assertEqual(r16p["fuses"], 2202)
        self.assertEqual(b16p[-8:], [1] * 8)
        r20p_dip, b20p_dip = run_build("GAL20VP8B-15LP", v_comb, "set_io a 24\nset_io b 12\nset_io c 1\nset_io y 17\n")
        r20p_plcc, b20p_plcc = run_build("GAL20VP8B-15LJ", v_comb, "set_io a 28\nset_io b 14\nset_io c 2\nset_io y 20\n")
        self.assertEqual(r20p_dip["fuses"], 2714)
        self.assertEqual(b20p_dip[-8:], [1] * 8)
        self.assertEqual(b20p_plcc, b20p_dip)

        # 3. GAL18V10 (pin 9 OLMC + 10-PT pin 15) and GAL26CV12 (pin 28 input + DIP28/PLCC28).
        r18, b18 = run_build("GAL18V10B-10LP", v_comb, "set_io a 1\nset_io b 8\nset_io c 18\nset_io y 9\n")
        self.assertEqual(r18["fuses"], 3540)
        self.assertEqual(len(b18), 3540)
        r26_dip, b26_dip = run_build("GAL26CV12B-10LP", v_comb, "set_io a 28\nset_io b 14\nset_io c 16\nset_io y 20\n")
        r26_plcc, b26_plcc = run_build("GAL26CLV12D-5LJ", v_comb, "set_io a 28\nset_io b 14\nset_io c 16\nset_io y 20\n")
        self.assertEqual(r26_dip["fuses"], 6432)
        self.assertEqual(b26_plcc, b26_dip)

        # 4. V8/VP8 Simple Mode: 4-input parity needs 8 product terms in both polarities!
        v_par4 = "module top(input a, b, c, d, output y); assign y = a ^ b ^ c ^ d; endmodule\n"
        for part, pcf_s in (
            ("ATF16V8B-15PU", "set_io a 2\nset_io b 3\nset_io c 4\nset_io d 19\nset_io y 15\n"),
            ("GAL20V8B-10LP", "set_io a 2\nset_io b 3\nset_io c 4\nset_io d 22\nset_io y 18\n"),
            ("GAL16VP8B-15LP", "set_io a 20\nset_io b 2\nset_io c 3\nset_io d 19\nset_io y 14\n"),
            ("GAL20VP8B-15LP", "set_io a 24\nset_io b 2\nset_io c 3\nset_io d 22\nset_io y 17\n"),
        ):
            rep, bits = run_build(part, v_par4, pcf_s)
            ly = gal.Layout(rep["layout"])
            tail = bits[-74:-8] if ly.vp8 else bits[-66:]
            self.assertEqual(tail[-2:], [1, 0], part)  # SYN=1, AC0=0 (Simple Mode)
            self.assertEqual(list(rep["terms"].values()), [8])

        # Negative: 8-PT parity with tri-state OE cannot use Simple Mode and must fail.
        v_par4_oe = "module top(input a, b, c, d, e, output y); assign y = e ? (a ^ b ^ c ^ d) : 1'bz; endmodule\n"
        with self.assertRaisesRegex(ValueError, "product terms"):
            run_build("ATF16V8B-15PU", v_par4_oe, "set_io a 2\nset_io b 3\nset_io c 4\nset_io d 5\nset_io e 6\nset_io y 15\n")
        # Negative: outer pin 19 as input + center pin 15 as input on GAL16V8 is illegal.
        with self.assertRaisesRegex(ValueError, "simple mode"):
            run_build("ATF16V8B-15PU", v_comb, "set_io a 19\nset_io b 15\nset_io c 2\nset_io y 18\n")

        # 5. Bidirectional (inout) pins across V8, VP8, 22V10, PALCE22V10, 18V10, 26CV12, 20RA10.
        v_io = ("module top(input a, oe, inout bidir, output y);\n"
                "assign bidir = oe ? a : 1'bz;\n"
                "assign y = bidir ^ a;\n"
                "endmodule\n")
        for part, pcf_s in (
            ("ATF16V8B-15PU", "set_io a 2\nset_io oe 3\nset_io bidir 18\nset_io y 19\n"),
            ("GAL16VP8B-15LP", "set_io a 2\nset_io oe 3\nset_io bidir 18\nset_io y 19\n"),
            ("GAL20VP8B-15LP", "set_io a 2\nset_io oe 3\nset_io bidir 21\nset_io y 22\n"),
            ("PALCE22V10H-10PC", "set_io a 2\nset_io oe 3\nset_io bidir 23\nset_io y 22\n"),
            ("GAL18V10B-10LP", "set_io a 2\nset_io oe 3\nset_io bidir 9\nset_io y 19\n"),
            ("GAL26CV12B-10LP", "set_io a 2\nset_io oe 3\nset_io bidir 15\nset_io y 27\n"),
            ("GAL20RA10B-10LP", "set_io a 2\nset_io oe 3\nset_io bidir 23\nset_io y 22\n"),
        ):
            rep, _ = run_build(part, v_io, pcf_s)
            self.assertTrue(rep["output_enables"], part)
        # Negative: outer pin 19 cannot be inout in GAL16V8 complex mode.
        with self.assertRaises(ValueError):
            run_build("ATF16V8B-15PU", v_io, "set_io a 2\nset_io oe 3\nset_io bidir 19\nset_io y 18\n")

        # 5b. Registered V8/VP8 using unused OLMC pin as extra input, and rejecting OE pin as input.
        v_reg_in = "module top(input clk, d, output reg q); always @(posedge clk) q <= d; endmodule\n"
        rep_r16, _ = run_build("ATF16V8B-15PU", v_reg_in, "set_io clk 1\nset_io d 13\nset_io q 19\n")
        self.assertEqual(rep_r16["registers"], [19])
        for part, bad_oe_pin, out_pin in (
            ("ATF16V8B-15PU", 11, 19),
            ("GAL20V8B-10LP", 13, 22),
            ("GAL16VP8B-15LP", 10, 19),
            ("GAL20VP8B-15LP", 12, 22),
        ):
            with self.assertRaises(ValueError, msg=(part, bad_oe_pin)):
                run_build(part, v_reg_in, f"set_io clk 1\nset_io d {bad_oe_pin}\nset_io q {out_pin}\n")

        # 6. Global Asynchronous Reset (AR) on 22V10, PALCE22V10, GAL18V10, GAL26CV12.
        v_ar = ("module top(input clk, arst, d, output reg q0, output reg q1);\n"
                "always @(posedge clk or posedge arst) begin\n"
                "  if (arst) begin q0 <= 1'b0; q1 <= 1'b1; end\n"
                "  else begin q0 <= d; q1 <= ~d; end\n"
                "end\nendmodule\n")
        for part, pcf_s in (
            ("ATF22V10C-10PU", "set_io clk 1\nset_io arst 2\nset_io d 3\nset_io q0 23\nset_io q1 22\n"),
            ("PALCE22V10H-10PC", "set_io clk 1\nset_io arst 2\nset_io d 3\nset_io q0 23\nset_io q1 22\n"),
            ("GAL18V10B-10LP", "set_io clk 1\nset_io arst 2\nset_io d 3\nset_io q0 19\nset_io q1 9\n"),
            ("GAL26CV12B-10LP", "set_io clk 1\nset_io arst 2\nset_io d 3\nset_io q0 27\nset_io q1 15\n"),
        ):
            rep, bits = run_build(part, v_ar, pcf_s)
            ly = gal.Layout(rep["layout"])
            # Row 0 (AR) must be programmed (non-zero).
            self.assertTrue(any(bits[:ly.width]), part)
            # Negative: corrupting AR row must fail verify().
            bad_ar = list(bits)
            bad_ar[0:ly.width] = [0] * ly.width
            with self.assertRaisesRegex(ValueError, "asynchronous reset"):
                gal.verify(ly, bad_ar, {}, set(), {}, 1, ar_val=1)
        # Negative: mixed async/non-async registers on 22V10 must fail.
        v_mixed_ar = ("module top(input clk, arst, d, output reg q0, output reg q1);\n"
                      "always @(posedge clk or posedge arst) if (arst) q0 <= 1'b0; else q0 <= d;\n"
                      "always @(posedge clk) q1 <= d;\nendmodule\n")
        with self.assertRaisesRegex(ValueError, "globally"):
            run_build("ATF22V10C-10PU", v_mixed_ar, "set_io clk 1\nset_io arst 2\nset_io d 3\nset_io q0 23\nset_io q1 22\n")
        # Negative: async reset on V8/VP8 is unsupported.
        with self.assertRaisesRegex(ValueError, "unsupported"):
            run_build("GAL16VP8B-15LP", v_ar, "set_io clk 1\nset_io arst 2\nset_io d 3\nset_io q0 19\nset_io q1 18\n")

        # 7. GAL20RA10 independent rising/falling clocks and per-pin async reset/preset.
        v_ra = ("module top(input clk1, clk2, ar, ap_n, d, output reg q0, output reg q1);\n"
                "always @(posedge clk1 or posedge ar) if (ar) q0 <= 1'b0; else q0 <= d;\n"
                "always @(negedge clk2 or negedge ap_n) if (!ap_n) q1 <= 1'b1; else q1 <= ~d;\n"
                "endmodule\n")
        rep_ra, bits_ra = run_build(
            "GAL20RA10B-10LP", v_ra,
            "set_io clk1 2\nset_io clk2 3\nset_io ar 4\nset_io ap_n 5\nset_io d 6\nset_io q0 23\nset_io q1 22\n",
        )
        self.assertEqual(rep_ra["fuses"], 3274)
        self.assertEqual(rep_ra["registers"], [22, 23])
        # Verify q0 (block 0, pin 23) has AP row (row 3) programmed and AR row (row 2) zero,
        # while q1 (block 1, pin 22) has AR row (row 10) programmed and AP row (row 11) zero.
        self.assertFalse(any(bits_ra[2 * 40:3 * 40]))
        self.assertTrue(any(bits_ra[3 * 40:4 * 40]))
        self.assertTrue(any(bits_ra[10 * 40:11 * 40]))
        self.assertFalse(any(bits_ra[11 * 40:12 * 40]))

        # 8. GAL20XV10: standard combinational/registered + 2+2 XOR registered counter + PLCC28.
        v_xv = ("module top(input clk, en, a, b, output reg [2:0] q, output y);\n"
                "always @(posedge clk) if (en) q <= q + 3'd1;\n"
                "assign y = (a & b) | (~a & q[0]);\nendmodule\n")
        pcf_xv_dip = "set_io clk 1\nset_io en 2\nset_io a 3\nset_io b 4\nset_io q[0] 23\nset_io q[1] 22\nset_io q[2] 21\nset_io y 14\n"
        pcf_xv_plcc = "set_io clk 2\nset_io en 3\nset_io a 4\nset_io b 5\nset_io q[0] 27\nset_io q[1] 26\nset_io q[2] 25\nset_io y 17\n"
        rep_xv, bits_xv = run_build("GAL20XV10B-15LP", v_xv, pcf_xv_dip)
        rep_xv_p, bits_xv_p = run_build("GAL20XV10B-15LJ", v_xv, pcf_xv_plcc)
        self.assertEqual(rep_xv["fuses"], 1671)
        self.assertEqual(bits_xv, bits_xv_p)
        self.assertIn("estimated_mhz", rep_xv)

        # 9. Synchronous Preset (SP) on 22V10: fits 9+/16-term function into 8-term pin 23!
        v_sp = ("module top(input clk, s0, s1, a, b, c, d, output reg q);\n"
                "always @(posedge clk) if (s0 & s1) q <= 1'b1; else q <= a ^ b ^ c ^ d;\nendmodule\n")
        rep_sp, bits_sp = run_build(
            "GAL22V10D-10LP", v_sp,
            "set_io clk 1\nset_io s0 2\nset_io s1 7\nset_io a 3\nset_io b 4\nset_io c 5\nset_io d 6\nset_io q 23\n",
        )
        ly22 = gal.Layout("GAL22V10")
        # SP is row 131 (last AND-array row before S0/S1).
        self.assertTrue(any(bits_sp[131 * ly22.width:132 * ly22.width]))

        # 10. Explicit register initial values: 0 & 1 on 22V10; 1 ok / 0 refused on V8 & 20RA10.
        v_init0 = "module top(input clk, d, output reg q = 1'b0); always @(posedge clk) q <= d; endmodule\n"
        v_init1 = "module top(input clk, d, output reg q = 1'b1); always @(posedge clk) q <= d; endmodule\n"
        rep_i0, _ = run_build("GAL22V10D-10LP", v_init0, "set_io clk 1\nset_io d 2\nset_io q 23\n")
        rep_i1, _ = run_build("GAL22V10D-10LP", v_init1, "set_io clk 1\nset_io d 2\nset_io q 23\n")
        self.assertEqual(rep_i0["registers"], [23])
        self.assertEqual(rep_i1["registers"], [23])
        # No reg-to-reg path -> estimated_mhz MUST be omitted even though clocked & sourced.
        self.assertNotIn("estimated_mhz", rep_i0)
        self.assertTrue(rep_i0["timing"]["available"])
        # V8 powers up output HIGH (1): init=1 passes, init=0 fails cleanly.
        run_build("GAL16V8D-10LP", v_init1, "set_io clk 1\nset_io d 2\nset_io q 19\n")
        with self.assertRaisesRegex(ValueError, "powers up"):
            run_build("GAL16V8D-10LP", v_init0, "set_io clk 1\nset_io d 2\nset_io q 19\n")

        # 11. Per-output >22-variable truth-table cap on GAL26CV12 (24 inputs, <=12 per output).
        in_ports = ", ".join(f"i{k}" for k in range(24))
        v_wide = (f"module top(input {in_ports}, output y0, output y1);\n"
                  "assign y0 = (i0 & i1) | (i2 & i3) | (i4 & i5) | (i6 & i7) | (i8 & i9) | (i10 & i11);\n"
                  "assign y1 = (i12 & i13) | (i14 & i15) | (i16 & i17) | (i18 & i19) | (i20 & i21) | (i22 & i23);\n"
                  "endmodule\n")
        ly26 = gal.Layout("GAL26CV12")
        in26 = [p for p in sorted(ly26.inputs | set(ly26.outputs)) if p not in (7, 21, 27, 26)][:24]
        pcf_wide = "".join(f"set_io i{k} {p}\n" for k, p in enumerate(in26)) + "set_io y0 27\nset_io y1 26\n"
        rep_w, _ = run_build("GAL26CV12B-10LP", v_wide, pcf_wide)
        self.assertEqual(rep_w["fuses"], 6432)

        # 12. Timing: sourced grade has timing+estimated_mhz on reg-to-reg; unsourced /883 reports available=False.
        rep_cnt, _ = run_build("GAL16V8D-10LP", v_cnt, (DATA / "16v8.pcf").read_text())
        self.assertTrue(rep_cnt["timing"]["available"])
        self.assertIn("estimated_mhz", rep_cnt)
        rep_mil, _ = run_build("ATF22V10B-10GM/883", v_cnt, (DATA / "22v10.pcf").read_text())
        self.assertFalse(rep_mil["timing"]["available"])
        self.assertNotIn("estimated_mhz", rep_mil)


def sweep_pcf(code, layout_name, package):
    stem = layout_name[3:].lower()
    if gal_pins.is_dedicated_pd(code):
        stem += "-zd"
    if gal_pins.is_28pin_package(package):
        stem += "-plcc28"
    return DATA / f"{stem}.pcf"


def _build_one(item, yosys_path, galette_path):
    code, (name, package) = item
    pcf = sweep_pcf(code, name, package)
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d) / "out"
        result = gal.build(SimpleNamespace(device=code, top="top", source=[DATA / "top.v"],
                           yosys=yosys_path, pcf=pcf, out=dest))
        if result["package"] != package:
            raise ValueError(f"{code}: reported package {result['package']} != {package}")
        layout = gal.Layout(name)
        if gal_pins.is_28pin_package(package, layout.pins) and result["pins"] == result["logical_pins"]:
            raise ValueError(f"{code}: expected distinct physical and logical pin maps for {package}")
        gal_pins.validate_part_pins(code, result["logical_pins"], package)
        actual = gal.decode((dest / "design.jed").read_bytes(), layout)
        status = "readback"
        if galette_path is not None and name in GALETTE_LAYOUTS:
            # Galette writes beside its source. Use a distinct stem to rule out stale output.
            (dest / "design.pld").rename(dest / "reference.pld")
            subprocess.run([galette_path, "reference.pld"], cwd=dest, check=True, timeout=10)
            reference = gal.decode((dest / "reference.jed").read_bytes(), layout)
            if actual != reference:
                raise ValueError(f"{code} differs from Galette")
            status = "match"
        return (code, name, package, actual, result["combinations"], status, result["sha256"])


def sweep(args):
    items = list(gal.parts(with_package=True).items())
    yosys_path = args.yosys.resolve()
    galette_path = args.galette.resolve() if args.galette else None
    prior_matches = {}
    if galette_path is None and args.sweep.exists():
        with args.sweep.open() as f:
            for r in csv.DictReader(f):
                if r.get("galette") == "match":
                    prior_matches[r["part"]] = (r["layout"], r["sha256"])
    rows = []
    baseline_fuses = {}
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        results = list(pool.map(lambda it: _build_one(it, yosys_path, galette_path), items))
    matched_baselines = set()
    for code, name, package, actual, combinations, status, sha256 in results:
        key = (name, gal_pins.is_dedicated_pd(code))
        if key in baseline_fuses and actual != baseline_fuses[key]:
            raise ValueError(f"{code} ({package}) fuse map differs from {key} baseline")
        baseline_fuses[key] = actual
        if status != "match" and code in prior_matches:
            prev_layout, prev_sha = prior_matches[code]
            if prev_layout == name and prev_sha == sha256:
                status = "match"
                matched_baselines.add(key)
        rows.append([code, name, package, len(actual), combinations, status, sha256])
    # Verify PALCE22V10 baseline matches GAL22V10 fuses 0..5827 bit-for-bit.
    if ("PALCE22V10", False) in baseline_fuses and ("GAL22V10", False) in baseline_fuses:
        if baseline_fuses[("PALCE22V10", False)] != baseline_fuses[("GAL22V10", False)][:5828]:
            raise ValueError("PALCE22V10 baseline differs from GAL22V10 fuses 0..5827")
    # New parts sharing a Galette-matched layout baseline have identical fuses to the matched baseline.
    for row in rows:
        code, name = row[0], row[1]
        key = (name, gal_pins.is_dedicated_pd(code))
        if row[5] != "match" and key in matched_baselines:
            row[5] = "match"
        elif row[5] != "match" and name == "PALCE22V10" and ("GAL22V10", False) in matched_baselines:
            row[5] = "prefix-match"
    with args.sweep.open("w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["part", "layout", "package", "fuses", "combinations", "galette", "sha256"])
        out.writerows(rows)
    counts = {}
    for r in rows:
        counts[r[5]] = counts.get(r[5], 0) + 1
    print(len(rows), "images built and verified:", counts)


if __name__ == "__main__":
    if "--sweep" in sys.argv:
        p = argparse.ArgumentParser()
        p.add_argument("--sweep", type=Path, required=True)
        p.add_argument("--yosys", type=Path, required=True)
        p.add_argument("--galette", type=Path)
        p.add_argument("--jobs", type=int, default=6)
        sweep(p.parse_args())
    else:
        unittest.main()
