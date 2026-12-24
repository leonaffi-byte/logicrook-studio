"""ATF15xx regression and optional external max7000dump equation comparison."""
import argparse
import csv
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "results/open-atf15"
sys.path.insert(0, str(ROOT / "scripts"))
import open_atf15 as atf
from open_atf1508 import equation
import open_gal as gal
import open_spld_timing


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


def _run_decoder(tool, file, package):
    tool_s = str(tool)
    if tool_s.startswith("wsl:"):
        _, distro, bin_path = tool_s.split(":", 2)
        s = str(Path(file).resolve())
        wsl_path = "/mnt/" + s[0].lower() + s[2:].replace("\\", "/")
        cmd = ["wsl", "-d", distro, "--", bin_path, "decode", wsl_path, "--package", package]
    else:
        cmd = [tool_s, "decode", str(file), "--package", package]
    return subprocess.run(cmd, timeout=30, capture_output=True, text=True, check=True).stdout


class Fuses(unittest.TestCase):
    def test_exact_codes(self):
        catalog = atf.parts()
        self.assertEqual(len(catalog), 114)
        pkgs_1502 = {pkg for dev, pkg in catalog.values() if dev.startswith("ATF1502")}
        pkgs_1504 = {pkg for dev, pkg in catalog.values() if dev.startswith("ATF1504")}
        self.assertEqual(pkgs_1502, {"PLCC44", "TQFP44"})
        self.assertEqual(pkgs_1504, {"PLCC44", "TQFP44", "PLCC68", "PLCC84", "PQFP100", "TQFP100"})
        for name in ("ATF1504AS", "ATF1508AS-10JU84", "ATF1502AS-10JU84",
                     "ATF1502BE-10JU44", "ATF1504BE-10JU44"):
            with self.assertRaises(ValueError):
                atf.Layout(name)

    def test_reserved(self):
        for code in atf.parts():
            layout = atf.Layout(code)
            self.assertTrue(layout.clocks)
            self.assertIsNotNone(layout.clr_pin)
            for signal in ("TCK", "TDI", "TDO", "TMS"):
                self.assertNotIn(layout.db["specials"][signal], layout.pads.values())
            self.assertNotIn("M46", layout.pads.values())

    def test_single_fuse_corruption(self):
        for code in ("ATF1502AS-10JU44", "ATF1504AS-10JU44", "ATF1504AS-10JC68", "ATF1504AS-10QC100"):
            layout = atf.Layout(code)
            pad = {v: k for k, v in layout.pads.items()}
            in_pin = pad["C2"]
            out_pin = min(p for p in layout.outputs if p not in layout.clocks and p != layout.clr_pin)
            bits, _ = atf.encode(layout, {out_pin: (False, ((in_pin,),))}, set(), {})
            def check():
                decoded = gal.decode(gal.jedec(layout, code, bits), layout)
                atf.verify(layout, decoded, {out_pin: 2}, set(), {in_pin: 2}, 3, {})
            check()
            d = layout.db
            mc = d["macrocells"][layout.outputs[out_pin]]
            lo, hi = mc["pterm_ranges"]["PT1"]
            route = next(s["mux"] for s in d["switches"].values()
                         if atf.get(bits, s["mux"]) == "C2_PAD")
            for pos in (bits.index(0, lo, hi), route["fuses"][0], mc["oe_mux"]["fuses"][0],
                        mc["xor_invert"]["fuses"][0], d["config"]["arming_switch"]["fuses"][0]):
                bits[pos] ^= 1
                with self.assertRaises(ValueError):
                    check()
                bits[pos] ^= 1

    def test_async_and_pt4_fuse_corruption(self):
        layout = atf.Layout("ATF1502AS-10JU44")
        pad = {v: k for k, v in layout.pads.items()}
        r_pin, e1_pin, c2_pin = pad["R"], pad["E1"], pad["C2"]
        q1, q2 = 4, 5
        # Variables: r_pin (bit 0), e1_pin (bit 1), c2_pin (bit 2), q1 (bit 3), q2 (bit 4)
        full = (1 << 32) - 1
        signals = {}
        for i, p in enumerate((r_pin, e1_pin, c2_pin, q1, q2)):
            step = 1 << i
            pat = ((1 << step) - 1) << step
            span = 2 * step
            while span < 32:
                pat |= pat << span
                span *= 2
            signals[p] = pat
        layout.gclr_invert = True
        layout.gclr_pins = {q1}
        self.assertTrue(atf.assign_goe(layout, q2, signals[e1_pin], signals, full))
        layout.assign_clocks({q1: (pad["C1"], False)})
        # q1: GCLR + PT3 ar on c2_pin; q2: PT4 clk on e1_pin + PT5 preset on c2_pin + GOE on e1_pin.
        signals[pad["C1"]] = 0  # only used for clock pad check, not data
        fits = {q1: (False, ((q1,),)), q2: (False, ((q2,),))}
        pt3_resets = {q1: (c2_pin,)}
        pt4_clocks = {q2: (e1_pin,)}
        pt5_presets = {q2: (c2_pin,)}
        resets = {q1: (signals[r_pin] ^ full) | signals[c2_pin]}
        presets = {q2: signals[c2_pin]}
        enables = {q2: signals[e1_pin]}
        pt4_masks = {q2: signals[e1_pin]}
        bits, _ = atf.encode(layout, fits, {q1, q2}, {},
                             pt3_resets=pt3_resets, pt4_clocks=pt4_clocks, pt5_presets=pt5_presets)
        def check():
            decoded = gal.decode(gal.jedec(layout, "ATF1502AS-10JU44", bits), layout)
            atf.verify(layout, decoded, {q1: signals[q1], q2: signals[q2]}, {q1, q2},
                       signals, full, enables, resets=resets, presets=presets, pt4_clock_masks=pt4_masks)
        check()
        d = layout.db
        mc1 = d["macrocells"][layout.outputs[q1]]
        mc2 = d["macrocells"][layout.outputs[q2]]
        goe_name = layout.goe_select[q2]
        for pos in (d["globals"]["GCLR"]["invert"]["fuses"][0],
                    mc1["gclr_mux"]["fuses"][0],
                    mc1["pt3_mux"]["fuses"][0],
                    mc2["pt4_mux"]["fuses"][0],
                    mc2["pt4_func"]["fuses"][0],
                    mc2["pt5_mux"]["fuses"][0],
                    mc2["pt5_func"]["fuses"][0],
                    d["globals"][goe_name]["invert"]["fuses"][0]):
            bits[pos] ^= 1
            with self.assertRaises(ValueError):
                check()
            bits[pos] ^= 1

    def test_clock_limit(self):
        layout = atf.Layout("ATF1502AS-10JU44")
        with self.assertRaisesRegex(ValueError, "at most three"):
            layout.assign_clocks({4: (2, False), 5: (2, True), 6: (43, False), 8: (43, True)})

    def test_hidden_enable_is_not_a_comb_loop(self):
        layout = atf.Layout("ATF1502AS-10JU44")
        layout.hidden.add(6)
        fits = {6: (False, ((2,),)), 4: (False, ((2,),))}
        atf.expand(layout, {6: 10, 4: 10}, {2: 10, 6: 12}, 15, fits, {4: (6,)}, {2, 4}, {6})
        self.assertEqual(layout.helper_order, [])

    def test_rebalance_hidden_solves_block_overflow(self):
        # On ATF1504AS PLCC84, overload Block A with >40 distinct sources by putting
        # fixed macrocells in Block A + hidden helpers also initially in Block A,
        # and verify rebalance_hidden moves hidden helpers to other blocks so routing succeeds.
        layout = atf.Layout("ATF1504AS-10JU84")
        blk_a = [p for p in sorted(layout.outputs) if layout.block_of(p) == "A"]
        non_a_inputs = [p for p in sorted(layout.inputs) if p not in blk_a][:45]
        # 1 fixed output in Block A using 25 inputs; 1 hidden helper initially in Block A using 20 other inputs (total 45 > 40).
        fixed_out = blk_a[0]
        hidden_pin = blk_a[1]
        layout.hidden.add(hidden_pin)
        layout.helper_order.append(hidden_pin)
        used = {fixed_out} | set(non_a_inputs)
        fits = {
            fixed_out: (False, (tuple(non_a_inputs[:25]),)),
            hidden_pin: (False, (tuple(non_a_inputs[25:45]),)),
        }
        truth = {fixed_out: 1, hidden_pin: 1}
        signals = {p: 1 for p in non_a_inputs}
        signals[hidden_pin] = 1
        self.assertFalse(atf._can_route_all(layout, fits, set(), {}, {}, {}, {}))
        fits, regs, oe, ar, ck, as_, truth, signals, _, _, _ = atf.rebalance_hidden(
            layout, fits, set(), {}, {}, {}, {}, truth, signals, used, {}, {}, {}
        )
        self.assertTrue(atf._can_route_all(layout, fits, regs, oe, ar, ck, as_))
        moved, = layout.hidden
        self.assertNotEqual(layout.block_of(moved), "A")
        bits, usage = atf.encode(layout, fits, regs, oe)
        self.assertEqual(len(bits), layout.count)
        self.assertLessEqual(usage["A"], 40)

    def test_capacity_and_routing(self):
        layout = atf.Layout("ATF1502AS-10JU44")
        with self.assertRaises(ValueError):
            atf.encode(layout, {4: (False, ((2,),) * 6)}, set(), {})
        with self.assertRaises(ValueError):
            atf.route(layout.db, "A", {"unconnected"})
        d = {"blocks": {"A": {"switches": ["s1", "s2", "s3"]}},
             "switches": {k: {"mux": {"values": v}}
                          for k, v in zip(["s1", "s2", "s3"], ["abc", "bc", "a"])}}
        self.assertEqual(len(atf.route(d, "A", set("abc"))), 3)

    def test_cascade_foldback_sharing_and_dense_packing(self):
        # Test 1: Parallel cascade donor + single-fuse corruption on cas_mux.
        layout = atf.Layout("ATF1502AS-10JU44")
        blk_a = sorted(p for p in layout.outputs if layout.block_of(p) == "A"
                       and p not in layout.clocks and p != layout.clr_pin)
        ins = [p for p in sorted(layout.inputs) if p not in blk_a][:4]
        full = (1 << 16) - 1
        signals = {}
        for i, p in enumerate(ins):
            step = 1 << i
            pat = ((1 << step) - 1) << step
            span = 2 * step
            while span < 16:
                pat |= pat << span
                span *= 2
            signals[p] = pat
        par4 = signals[ins[0]] ^ signals[ins[1]] ^ signals[ins[2]] ^ signals[ins[3]]
        # Place 8-PT parity on a pin whose previous MC in Block A is free -> triggers parallel cascade!
        by_mc = {int(layout.outputs[p][2:]): p for p in blk_a}
        target_pin = by_mc[2]  # MC2, preceded by free MC1
        inv, terms = gal.cover(par4, ins, full)
        self.assertEqual(len(terms), 8)
        fits = {target_pin: (inv, terms)}
        atf.pack_local(layout, fits, {}, set())
        self.assertIn(target_pin, layout.cascade_targets)
        bits, _ = atf.encode(layout, fits, set(), {})
        decoded = gal.decode(gal.jedec(layout, "ATF1502AS-10JU44", bits), layout)
        atf.verify(layout, decoded, {target_pin: par4}, set(), signals, full, {})
        # Corrupting donor's cas_mux fuse must break readback!
        donor_mc = layout.cascade_targets[target_pin][0]
        cas_fuse = layout.db["macrocells"][donor_mc]["cas_mux"]["fuses"][0]
        bad = list(decoded)
        bad[cas_fuse] ^= 1
        with self.assertRaises(ValueError):
            atf.verify(layout, bad, {target_pin: par4}, set(), signals, full, {})

        # Test 2: Denser packing + shared foldback deduplication when ALL 16 MCs in Block A are occupied!
        layout2 = atf.Layout("ATF1504AS-10JU84")
        blk_a2 = sorted(p for p in layout2.outputs if layout2.block_of(p) == "A"
                        and p not in layout2.clocks and p != layout2.clr_pin)
        ins2 = [p for p in sorted(layout2.inputs) if p not in blk_a2][:4]
        sig2 = {ins2[i]: signals[ins[i]] for i in range(4)}
        par4_2 = sig2[ins2[0]] ^ sig2[ins2[1]] ^ sig2[ins2[2]] ^ sig2[ins2[3]]
        # Occupy ALL pins in Block A: first 2 pins BOTH compute 8-PT par4_2 (sharing the exact same
        # foldbacks!), remaining 14 pins compute simple 1-PT functions (lending their unused PT1s!).
        truth2 = {blk_a2[0]: par4_2, blk_a2[1]: par4_2}
        fits2 = {blk_a2[0]: gal.cover(par4_2, ins2, full), blk_a2[1]: gal.cover(par4_2, ins2, full)}
        for p in blk_a2[2:]:
            truth2[p] = sig2[ins2[0]]
            fits2[p] = (False, ((ins2[0],),))
        used2 = set(ins2) | set(blk_a2)
        atf.pack_local(layout2, fits2, {}, set())
        # Both 8-PT pins must share the SAME 8 foldbacks (deduplicated!), using 0 buried helpers!
        self.assertEqual(len(layout2.foldbacks), 8)
        self.assertEqual(len(layout2.hidden), 0)
        bits2, _ = atf.encode(layout2, fits2, set(), {})
        dec2 = gal.decode(gal.jedec(layout2, "ATF1504AS-10JU84", bits2), layout2)
        atf.verify(layout2, dec2, truth2, set(), sig2, full, {})
        # Corrupting a foldback pt1_mux fuse must break readback!
        fb_mc = next(iter(layout2.foldbacks))
        fb_fuse = layout2.db["macrocells"][fb_mc]["pt1_mux"]["fuses"][0]
        bad2 = list(dec2)
        bad2[fb_fuse] ^= 1
        with self.assertRaises(ValueError):
            atf.verify(layout2, bad2, truth2, set(), sig2, full, {})

    def test_timing_and_powerup_metadata(self):
        # Sourced -10 grade includes cascade (tpexp) and foldback (tsexp) penalties.
        mhz, t = open_spld_timing.estimate_timing(
            "ATF1502AS-10JU44", {4: {4, 2}, 5: {2, 3}}, {4}, {4, 5}, extra_delay_by_node={5: 6.0},
        )
        self.assertTrue(t["available"])
        self.assertIsNotNone(mhz)
        self.assertEqual(t["input_to_output_ns"], 16.0)
        # Unsourced legacy -15 AS grade reports available=False cleanly.
        mhz_u, tu = open_spld_timing.estimate_timing("ATF1502AS-15JU44", {4: {4, 2}}, {4}, {4})
        self.assertFalse(tu["available"])
        self.assertIsNone(mhz_u)

    @unittest.skipUnless(YOSYS, "Yosys binary not found")
    def test_timing_of_a_fitted_design(self):
        """A product-term clock, a clear, an enable and the slow slew fuses all reach the estimate."""
        spec = open_spld_timing.SPECS["ATF1502AS", "-10"]
        head = "module top(input clk, a, b, c, output reg q, output z); assign z = c ? a & b : 1'bz;"
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            pcf = td / "p.pcf"
            pcf.write_text("".join(f"set_io {k} {v}\n" for k, v in
                                   dict(clk=43, a=4, b=5, c=6, q=8, z=9).items()))

            def timing(name, body):
                src = td / f"{name}.v"
                src.write_text(f"{head} {body} endmodule\n")
                r = atf.build(SimpleNamespace(device="ATF1502AS-10JU44", top="top", source=[src],
                                              pcf=pcf, yosys=YOSYS, out=td / name))
                return r["timing"], r.get("estimated_mhz")

            pad, mhz = timing("pad", "always @(posedge clk) q <= q ^ a;")
            local, _ = timing("local", "always @(posedge b or posedge c) if (c) q <= 0; else q <= q ^ a;")
        slow = spec["slow_ns"]
        self.assertEqual(slow, 4.0)
        self.assertEqual(pad["clock_to_output_ns"], spec["tco_ns"] + slow)
        self.assertEqual(pad["output_enable_ns"], spec["ten_slow_ns"])
        self.assertEqual(pad["input_to_output_ns"], max(spec["tpd_ns"] + slow, spec["ten_slow_ns"]))
        self.assertLessEqual(mhz, spec["fmax_mhz"])
        self.assertEqual(local["clock_to_output_ns"], spec["tacop_ns"] + slow)
        self.assertGreater(local["clock_to_output_ns"], pad["clock_to_output_ns"])
        self.assertEqual(local["reset_to_output_ns"], spec["tar_ns"] + slow)
        self.assertIsNone(pad["reset_to_output_ns"])

    @unittest.skipUnless(YOSYS, "Yosys binary not found")
    def test_wide_26_inputs_and_init_values(self):
        # 1. Explicit init=0 accepted, init=1 refused cleanly.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            pcf = td / "p.pcf"
            pcf.write_text("set_io clk 43\nset_io d 2\nset_io q 4\n")
            s0 = td / "i0.v"
            s0.write_text("module top(input clk, d, output reg q = 1'b0); always @(posedge clk) q <= d; endmodule\n")
            r0 = atf.build(SimpleNamespace(device="ATF1502AS-10JU44", top="top", source=[s0],
                                           pcf=pcf, yosys=YOSYS, out=td / "o0"))
            self.assertEqual(r0["registers"], [4])
            self.assertNotIn("estimated_mhz", r0)  # no reg-to-reg path
            s1 = td / "i1.v"
            s1.write_text("module top(input clk, d, output reg q = 1'b1); always @(posedge clk) q <= d; endmodule\n")
            with self.assertRaisesRegex(ValueError, "power up"):
                atf.build(SimpleNamespace(device="ATF1502AS-10JU44", top="top", source=[s1],
                                          pcf=pcf, yosys=YOSYS, out=td / "o1"))

            # 2. >22-variable design (26 total inputs, 13 per output) on ATF1504AS-10JU84.
            ly84 = atf.Layout("ATF1504AS-10JU84")
            outs = [p for p in sorted(ly84.outputs) if p not in ly84.clocks and p != ly84.clr_pin][:2]
            ins = [p for p in sorted(ly84.inputs) if p not in outs and p not in ly84.clocks and p != ly84.clr_pin][:26]
            in_decl = ", ".join(f"i{k}" for k in range(26))
            sw = td / "wide.v"
            sw.write_text(
                f"module top(input {in_decl}, output y0, output y1);\n"
                "assign y0 = (i0 & i1 & i2) | (i3 & i4 & i5) | (i6 & i7 & i8) | (i9 & i10 & i11) | i12;\n"
                "assign y1 = (i13 & i14 & i15) | (i16 & i17 & i18) | (i19 & i20 & i21) | (i22 & i23 & i24) | i25;\n"
                "endmodule\n"
            )
            pw = td / "wide.pcf"
            pw.write_text("".join(f"set_io i{k} {p}\n" for k, p in enumerate(ins))
                          + f"set_io y0 {outs[0]}\nset_io y1 {outs[1]}\n")
            rw = atf.build(SimpleNamespace(device="ATF1504AS-10JU84", top="top", source=[sw],
                                           pcf=pw, yosys=YOSYS, out=td / "ow"))
            self.assertEqual(rw["fuses"], ly84.count)


def compare(tool, file, package, pins, inverted=False):
    report = _run_decoder(tool, file, package)
    assert "decode: DECODED" in report and "pins not covered: none" in report, report
    eq = dict(re.findall(r"^(p\d+(?:\.\w+)?)\s*=\s*([^;]+);", report, re.M))
    for n in range(32):
        a, b, e, clk, q = [(n >> i) & 1 for i in range(5)]
        values = {"p" + str(pins[k]): v for k, v in zip(("a", "b", "e", "clk", "q"), (a, b, e, clk, q))}
        y, z, reg = ["p" + str(pins[k]) for k in ("y", "z", "q")]
        expected = {y: a ^ b, y + ".oe": e, z: 1 ^ (a | b), reg + ".d": q ^ a, reg + ".ck": clk}
        if inverted:
            expected = {y: a ^ b, y + ".oe": e & (1 ^ b), z: 1 ^ (a & b),
                        reg + ".d": (1 ^ q) & a, reg + ".ck": clk}
        assert {k: equation(v, values, 1) for k, v in eq.items()} == expected, (file, n, report)


def clock_sweep(args):
    checked = 0
    layouts = set()
    for code in atf.parts():
        layout = atf.Layout(code)
        key = (layout.name[:9], layout.package)
        if key in layouts:
            continue
        layouts.add(key)
        pads = sorted(set(layout.outputs) - layout.clocks)
        for clock in sorted(layout.clocks):
            pins = dict(a=pads[2], b=pads[3], e=pads[4], clk=clock,
                        y=pads[0], q=pads[1], z=pads[-1])
            with tempfile.TemporaryDirectory() as tmp:
                pcf = Path(tmp) / "pins.pcf"
                pcf.write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
                src = Path(tmp) / "inverted.v"
                src.write_text("""module top(input a,b,e,clk,output y,output reg q,output z);
                    assign y = (e & ~b) ? (a ^ b) : 1'bz;
                    always @(posedge clk) q <= ~q & a;
                    assign z = ~(a & b);
                    endmodule
                """)
                out = Path(tmp) / "out"
                r = atf.build(SimpleNamespace(device=code, top="top", source=[src],
                                             yosys=args.yosys, pcf=pcf, out=out))
                assert r["clock"] == clock and r["terms"][pins["z"]] == 1
                compare(args.decoder, out / "design.jed", layout.package, pins, inverted=True)
                checked += 1
    print("Checked", checked, "global-clock routes with inverted logic and two-input enable")


def check_expanded(args, code, package, pins, pcf):
    out = pcf.parent / "expanded"
    result = atf.build(SimpleNamespace(device=code, top="top", source=[DATA / "expanded.v"],
                                       yosys=args.yosys, pcf=pcf, out=out))
    assert len(result["buried_registers"]) == 1
    assert len(result["helpers"]) <= 1
    assert not set(result["buried_registers"] + result["helpers"]) & set(pins.values())
    if not args.decoder:
        return
    raw = _run_decoder(args.decoder, out / "design.jed", package)
    assert "decode: DECODED" in raw and "pins not covered: none" in raw, raw
    equations = dict(re.findall(r"^(!?(?:p|nmc|fmc)\d+(?:\.\w+)?)\s*=\s*([^;]+);", raw, re.M))
    state, = [key[:-2] for key in equations if key.endswith(".d")]
    extras = [key for key in equations if (key.startswith("nmc") or key.startswith("!fmc") or key.startswith("fmc")) and "." not in key]
    assert state.startswith("nmc")
    a, b, e, clk, q, y, z = ["p" + str(pins[k]) for k in ("a", "b", "e", "clk", "q", "y", "z")]
    for n in range(32):
        v = {key: (n >> i) & 1 for i, key in enumerate((a, b, e, clk, state))}
        for ex in extras:
            if ex.startswith("!"):
                v[ex[1:]] = 1 ^ equation(equations[ex], v, 1)
            else:
                v[ex] = equation(equations[ex], v, 1)
        expected = {state + ".d": v[state] ^ v[a], state + ".ck": v[clk],
                    q: v[state] & v[b], y: v[a] ^ v[b] ^ v[e] ^ v[state],
                    z: v[a] ^ v[b] ^ v[state], z + ".oe": v[e]}
        assert {k: equation(expr, v, 1) for k, expr in equations.items() if k not in extras} == expected, raw


def check_bus(args, code, package, pins, pcf):
    out = pcf.parent / "bus"
    result = atf.build(SimpleNamespace(device=code, top="top", source=[DATA / "bus.v"],
                                       yosys=args.yosys, pcf=pcf, out=out))
    assert result["combinations"] == 64 and len(result["helpers"]) == 1
    if not args.decoder:
        return
    raw = _run_decoder(args.decoder, out / "design.jed", package)
    assert "decode: DECODED" in raw and "pins not covered: none" in raw, raw
    equations = dict(re.findall(r"^((?:p|nmc)\d+(?:\.\w+)?)\s*=\s*([^;]+);", raw, re.M))
    extra, = [key for key in equations if key.startswith("nmc")]
    a, b, e, clk, q, y, z = ["p" + str(pins[k]) for k in ("a", "b", "e", "clk", "q", "y", "z")]
    assert y + ".io" in raw
    for n in range(64):
        v = {key: (n >> i) & 1 for i, key in enumerate((a, b, e, clk, q, "pad"))}
        v[extra] = equation(equations[extra], v, 1)
        expected = {q + ".d": v["pad"], q + ".ck": v[clk], y: v[b], y + ".oe": v[e] ^ v[a],
                    z: v["pad"] ^ v[a]}
        assert {k: equation(expr.replace(y + ".io", "pad"), v, 1)
                for k, expr in equations.items() if k != extra} == expected, raw


def check_clocks(args, code, package, pins, pcf):
    out = pcf.parent / "clocks"
    result = atf.build(SimpleNamespace(device=code, top="top", source=[DATA / "clocks.v"],
                                       yosys=args.yosys, pcf=pcf, out=out))
    assert len(result["clocks"]) == 3 and result["combinations"] == 128
    if not args.decoder:
        return
    raw = _run_decoder(args.decoder, out / "design.jed", package)
    assert "decode: DECODED" in raw and "pins not covered: none" in raw, raw
    equations = dict(re.findall(r"^(p\d+(?:\.\w+)?)\s*=\s*([^;]+);", raw, re.M))
    a, b, e, clk, q, y, z = ["p" + str(pins[k]) for k in ("a", "b", "e", "clk", "q", "y", "z")]
    for n in range(16):
        v = {key: (n >> i) & 1 for i, key in enumerate((a, b, e, clk))}
        expected = {q + ".d": v[b], q + ".ck": v[clk], y + ".d": v[e], y + ".ck": 1 ^ v[clk],
                    z + ".d": v[e] ^ v[b], z + ".ck": 1 ^ v[a]}
        assert {k: equation(expr, v, 1) for k, expr in equations.items()} == expected, raw


def check_async(args, code, package, pins, pcf):
    out = pcf.parent / "async"
    result = atf.build(SimpleNamespace(device=code, top="top", source=[DATA / "async.v"],
                                       yosys=args.yosys, pcf=pcf, out=out))
    assert result["gclr"] == [pins["q"]] and result["gclr_invert"] is True
    assert pins["y"] in result["async_resets"]
    assert pins["z"] in result["async_presets"] and pins["z"] in result["global_output_enables"]
    if not args.decoder:
        return
    raw = _run_decoder(args.decoder, out / "design.jed", package)
    assert "decode: DECODED" in raw and "pins not covered: none" in raw, raw
    equations = dict(re.findall(r"^(p\d+(?:\.\w+)?)\s*=\s*([^;]+);", raw, re.M))
    a, b, e, clk, q, y, z = ["p" + str(pins[k]) for k in ("a", "b", "e", "clk", "q", "y", "z")]
    for n in range(64):
        v = {key: (n >> i) & 1 for i, key in enumerate((a, b, e, clk, q, y))}
        expected = {
            q + ".d": v[q] ^ v[a], q + ".ck": v[clk], q + ".ar": 1 ^ v[e],
            y + ".d": v[y] ^ v[b], y + ".ck": v[clk], y + ".ar": v[a],
            z + ".d": v[q] ^ v[b], z + ".ck": v[clk], z + ".ap": v[a], z + ".oe": v[b],
        }
        assert {k: equation(expr, v, 1) for k, expr in equations.items()} == expected, raw


def sweep(args):
    rows = []
    seen_layouts = set()
    for code in atf.parts():
        layout = atf.Layout(code)
        pad = {k: v for v, k in layout.pads.items()}
        outputs = sorted(set(layout.outputs) - layout.clocks)
        pins = dict(a=pad["C2"], b=pad["E1"], e=pad["R"], clk=pad["C1"],
                    y=outputs[0], q=outputs[1], z=outputs[-1])
        key = (layout.name[:9], layout.package)
        with tempfile.TemporaryDirectory() as tmp:
            pcf = Path(tmp) / "pins.pcf"
            pcf.write_text("".join(f"set_io {k} {v}\n" for k, v in pins.items()))
            out = Path(tmp) / "out"
            r = atf.build(SimpleNamespace(device=code, top="top", source=[DATA / "top.v"],
                                         yosys=args.yosys, pcf=pcf, out=out))
            assert r["registers"] == [pins["q"]] and r["combinations"] == 32
            if args.decoder:
                compare(args.decoder, out / "design.jed", layout.package, pins)
            # Run the extended feature checks on every die/package layout (and always
            # on all 8 layouts: 2 ATF1502 + 6 ATF1504 including PLCC68 and PQFP100).
            if key not in seen_layouts:
                seen_layouts.add(key)
                check_expanded(args, code, layout.package, pins, pcf)
                check_bus(args, code, layout.package, pins, pcf)
                check_clocks(args, code, layout.package, pins, pcf)
                check_async(args, code, layout.package, pins, pcf)
            rows.append([code, layout.package, r["fuses"], r["combinations"],
                         "match" if args.decoder else "not run", r["sha256"]])
    if args.decoder:
        clock_sweep(args)
    with args.sweep.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["part", "package", "fuses", "combinations", "max7000dump", "sha256"])
        writer.writerows(rows)
    print(len(rows), "ATF15xx parts checked across", len(seen_layouts),
          "die/package layouts with direct, buried, bidirectional, multi-clock and async-control logic")


if __name__ == "__main__":
    if "--sweep" in sys.argv:
        p = argparse.ArgumentParser()
        p.add_argument("--yosys", required=True)
        p.add_argument("--decoder", type=str)
        p.add_argument("--sweep", required=True, type=Path)
        sweep(p.parse_args())
    else:
        unittest.main()
