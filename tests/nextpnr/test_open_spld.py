"""Test all 25 SPLD maps. --sweep runs each order code through Yosys and MAME jedutil."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
EX = ROOT / "results/open-spld"
sys.path.insert(0, str(ROOT / "scripts"))
import open_gal as gal
import open_spld as spld
import open_spld_catalog
import open_spld_timing


def example_for(entry):
    layout = entry["layout"]
    pkg = entry["package"]
    if layout == "PAL16C1":
        return EX / "c1.v", EX / "c1.pcf"
    if layout in ("PAL10H8", "PAL10L8", "PAL12H6", "PAL12L6", "PAL14H4", "PAL14L4",
                  "PAL16H2", "PAL16L2", "AMPAL18P8"):
        return EX / "comb.v", EX / "comb20.pcf"
    if layout in ("PAL12L10", "PAL14L8", "PAL16L6", "PAL18L4", "PAL20L2", "PAL20L10"):
        pcf = "comb24-plcc28.pcf" if pkg.startswith("PLCC28") else "comb24.pcf"
        return EX / "comb.v", EX / pcf
    if layout in ("PAL20X4", "PAL20X8", "PAL20X10"):
        pcf = "xor24-plcc28.pcf" if pkg.startswith("PLCC28") else "xor24.pcf"
        return EX / "xor.v", EX / pcf
    if layout == "PAL20RA10":
        pcf = "ra10-plcc28.pcf" if pkg.startswith("PLCC28") else "ra10.pcf"
        return EX / "ra10.v", EX / pcf
    if layout == "PEEL18CV8":
        return EX / "peel.v", EX / "peel18.pcf"
    if layout == "PEEL22CV10":
        pcf = "peel22-plcc28.pcf" if pkg == "PLCC28" else "peel22.pcf"
        return EX / "peel.v", EX / pcf
    if layout == "PLS153":
        return EX / "fpla153.v", EX / "fpla153.pcf"
    if layout in ("PLS100", "PLS101"):
        return EX / "fpla100.v", EX / "fpla100.pcf"
    raise ValueError(f"no example mapped for {layout}")


def pins_for(pcf, package, folder):
    """The PLCC examples use the JEDEC pinout. Renumber them for the older AMD and MMI pinout."""
    if package != "PLCC28_AB":
        return pcf
    jedec, older = (spld.SPLD_PACKAGES[k][1] for k in ("PLCC28", "PLCC28_AB"))
    physical = {dip: pin for pin, dip in older.items()}
    out = folder / "pins.pcf"
    out.write_text("".join(f"set_io {name} {physical[jedec[pin]]}\n"
                           for name, pin in gal.read_pins(pcf.read_text()).items()))
    return out


def _to_wsl(path: Path) -> str:
    s = str(path.resolve())
    return "/mnt/" + s[0].lower() + s[2:].replace("\\", "/")


_JEDUTIL_LOCK = threading.Lock()


def _run_jedutil(jedutil_cmd: str, jed_path: Path, jtype: str) -> str:
    if jedutil_cmd.startswith("wsl:"):
        _, distro, bin_path = jedutil_cmd.split(":", 2)
        cmd = ["wsl", "-d", distro, "--", bin_path, "-view", _to_wsl(jed_path), jtype]
        with _JEDUTIL_LOCK:
            return subprocess.check_output(cmd, text=True)
    cmd = [jedutil_cmd, "-view", str(jed_path), jtype]
    return subprocess.check_output(cmd, text=True)


def _parse_jedutil(text: str):
    eqs = {}
    cur_lhs = cur_op = None
    cur_rhs = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s:
            continue
        m = re.match(r"^([/\w.]+)\s*(:?=)\s*(.*)$", s)
        if m:
            if cur_lhs is not None:
                eqs[cur_lhs] = (cur_op, " ".join(cur_rhs).strip())
            cur_lhs, cur_op, rest = m.group(1), m.group(2), m.group(3)
            cur_rhs = [rest]
        elif s.endswith(":"):  # Asynchronous Clear and similar sections are not equations.
            if cur_lhs is not None:
                eqs[cur_lhs] = (cur_op, " ".join(cur_rhs).strip())
            cur_lhs = None
        elif cur_lhs is not None:
            cur_rhs.append(s)
    if cur_lhs is not None:
        eqs[cur_lhs] = (cur_op, " ".join(cur_rhs).strip())
    return eqs


def _eval_jed(expr: str, signals: dict, full: int) -> int:
    expr = expr.strip()
    if not expr or expr.lower() == "gnd":
        return 0
    if expr.lower() == "vcc":
        return full
    for op in (":+:", "^"):
        if op in expr:
            acc = 0
            for part in expr.split(op):
                acc ^= _eval_jed(part.strip().strip("()"), signals, full)
            return acc
    val = 0
    for term in expr.split("+"):
        term = term.strip().strip("()")
        if not term or term.lower() == "gnd":
            continue
        if term.lower() == "vcc":
            return full
        tval = full
        for lit in term.split("&"):
            lit = lit.strip()
            if not lit:
                continue
            neg = lit.startswith("/")
            name = lit[1:] if neg else lit
            if name.lower() == "vcc":
                lv = full
            elif name.lower() == "gnd":
                lv = 0
            elif name.upper() == "OE":
                continue
            else:
                pin = int(re.search(r"(\d+)$", name).group(1))
                lv = signals[pin]
            tval &= (lv ^ full) if neg else lv
        val |= tval
    return val


def sweep(opts):
    # Pre-synthesize each unique example once and build GAL20RA10 reference for PAL20RA10.
    entries = list(spld.parts().values())
    with tempfile.TemporaryDirectory() as shared_td:
        shared = Path(shared_td)
        ra_ref_out = shared / "gal20ra10_ref"
        gal.build(SimpleNamespace(
            device="GAL20RA10B-15LP", source=[EX / "ra10.v"], pcf=EX / "ra10.pcf",
            top="top", yosys=opts.yosys, out=ra_ref_out,
        ))
        gal20ra10_prefix = gal.decode((ra_ref_out / "design.jed").read_bytes(), gal.Layout("GAL20RA10"))[:3210]

        # Precompute ground truth per unique (verilog, logical_pins, layout_class)
        ver_cache = {}
        for entry in entries:
            src, pcf = example_for(entry)
            key = (src, pcf, entry["layout"])
            if key not in ver_cache:
                ver_cache[key] = None

        # Run jedutil once per unique (layout, sha256) to avoid redundant WSL launches while
        # still checking EVERY generated JEDEC image's exact bit pattern!
        jed_checked = {}
        enable_checks = set()

        def check(entry):
            code = entry["part"]
            src, pcf = example_for(entry)
            with tempfile.TemporaryDirectory() as folder:
                work = Path(folder)
                result = spld.build(SimpleNamespace(
                    device=code, source=[src], pcf=pins_for(pcf, entry["package"], work), top="top",
                    yosys=opts.yosys, out=work / "out",
                ))
                image = work / "out/design.jed"
                layout_name = entry["layout"]
                if not entry["jedutil"]:
                    # PAL20RA10: compare all 3,210 fuses bit-for-bit against Galette-verified GAL20RA10[:3210].
                    b = gal.decode(image.read_bytes(), SimpleNamespace(count=3210))
                    if b != gal20ra10_prefix:
                        raise RuntimeError(f"{code} differs from GAL20RA10[:3210]")
                else:
                    sig_key = (layout_name, entry["jedutil"], result["sha256"])
                    if sig_key not in jed_checked:
                        decoded = _run_jedutil(opts.jedutil, image, entry["jedutil"])
                        eqs = _parse_jedutil(decoded)
                        # Independently verify every output equation from jedutil!
                        mod = gal.synthesize(SimpleNamespace(
                            source=[src], top="top", yosys=opts.yosys, out=work / "s"
                        ))
                        lp = result["logical_pins"]
                        outs = sorted(int(k) for k in result["terms"])
                        sl = spld._SimpleLayout(
                            layout_name, 28, result["fuses"],
                            set(lp.values()) - set(outs), outs,
                            supports_async_reset=(layout_name in ("PEEL18CV8", "PEEL22CV10")),
                        )
                        enables = {}
                        truth, _, signals, full = gal.mapped(mod, lp, sl, enables=enables)
                        sig_eval = dict(signals)
                        if layout_name == "PEEL22CV10":
                            for rp in result["registers"]:
                                if f"rf{rp}" in eqs:
                                    sig_eval[rp] ^= full
                        for pin in outs:
                            found = None
                            for lhs, (op, rhs) in eqs.items():
                                if "." in lhs:
                                    continue
                                m = re.match(r"^(/?)(?:o|rf|f|i)(\d+)$", lhs)
                                if m and int(m.group(2)) == pin:
                                    found = (m.group(1) == "/", rhs)
                                    break
                            if not found:
                                raise RuntimeError(f"{code} pin {pin} missing in jedutil output")
                            inv, rhs = found
                            got = _eval_jed(rhs, sig_eval, full) ^ (full if inv else 0)
                            if got != truth[pin]:
                                raise RuntimeError(f"{code} pin {pin} jedutil mismatch: {got:#x} != {truth[pin]:#x}")
                            # Compare the enable row too. "OE" is the dedicated pin of registered PAL20X outputs.
                            enable = next((rhs for lhs, (_, rhs) in eqs.items() if re.fullmatch(rf"/?(?:o|rf|f|i){pin}\.oe", lhs)), None)
                            if enable is not None and "OE" not in enable.upper().split():
                                if _eval_jed(enable, sig_eval, full) != enables.get(pin, full):
                                    raise RuntimeError(f"{code} pin {pin} jedutil output enable mismatch: {enable}")
                                enable_checks.add(layout_name)
                        jed_checked[sig_key] = True
                return [
                    code, layout_name, entry["package"],
                    result["fuses"], result["combinations"], result["sha256"],
                ]

        with ThreadPoolExecutor(max_workers=opts.jobs) as pool:
            rows = list(pool.map(check, entries))
    with opts.sweep.open("w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([
            ["part", "layout", "package", "fuses", "combinations", "sha256"], *rows
        ])
    print(f"Verified {len(rows)} SPLD builds across {len({r[1] for r in rows})} layouts, "
          f"output enables on {', '.join(sorted(enable_checks))}")


class TestSpld(unittest.TestCase):
    def test_catalog_and_counts(self):
        cat = open_spld_catalog.catalog()
        self.assertEqual(cat, [tuple(v.values()) for v in spld.parts().values()])
        self.assertEqual(len(cat), 284)
        self.assertEqual(len({r[2] for r in cat}), 284)
        self.assertEqual(len({r[1] for r in cat}), 29)
        self.assertEqual(len({r[3] for r in cat}), 25)
        # Every listed code has timing from a named page.
        for row in cat:
            self.assertRegex((open_spld_timing.lookup_part(row[2])[1] or {}).get("source", ""), r" p\. \d", row[2])

    def test_codes_without_an_ordering_rule_are_refused(self):
        for code in (
            "PAL10H8ACN", "PAL16C1ACNL",                 # MMI suffix with the National A grade
            "PAL10H8ANCN", "PAL10H8AVC",                 # National has no A grade in PLCC
            "PAL12L10CFN", "PAL20X8ACFN", "PAL20L10CFN", "PAL12L10CNL",
            "PAL20L10CNS", "PAL20X10CJS",                # AMD lists only the A grade
            "PAL20L10VC", "PAL20L10AVC",
            "PAL20RA10NC", "PAL20RA10-20JC", "PAL20RA10CFN", "PAL20RA10-20CNL",
            "PLS153A", "PLS153F", "PLS100F", "PLS101F", "S82S153N", "S82S100N", "PEEL18CV8P-5",
        ):
            self.assertNotIn(code, spld.parts(), code)
            with self.assertRaisesRegex(ValueError, "exact supported SPLD order code"):
                spld.build(SimpleNamespace(device=code, source=[], pcf=None, top="top", yosys="", out=None))

    def test_package_pin_mapping(self):
        # PLCC28 for 24-pin SPLDs remaps physical pins and rejects NC pins 1, 8, 15, 22.
        lp, pmap = spld.normalize_spld_pins({"a": 2, "y": 27}, "PLCC28", 24)
        self.assertEqual(lp, {"a": 1, "y": 23})
        self.assertEqual(pmap["y"], {"physical": 27, "logical": 23})
        for nc in (1, 8, 15, 22):
            with self.assertRaises(ValueError):
                spld.normalize_spld_pins({"a": nc}, "PLCC28", 24)
        # The older AMD and MMI pinout moves the NC pins to 5, 8, 11 and 19 (AMD 1990 pp. 2-154, 2-191).
        lp, _ = spld.normalize_spld_pins({"clk": 1, "a": 6, "oe": 16, "y": 27}, "PLCC28_AB", 24)
        self.assertEqual(lp, {"clk": 1, "a": 5, "oe": 13, "y": 23})
        for nc in (5, 8, 11, 19):
            with self.assertRaises(ValueError):
                spld.normalize_spld_pins({"a": nc}, "PLCC28_AB", 24)
        # The PLCC of the 28-pin PLS100 has no NC pin.
        lp, _ = spld.normalize_spld_pins({"a": 8, "ce_n": 19, "y": 15}, "PLCC28", 28)
        self.assertEqual(lp, {"a": 8, "ce_n": 19, "y": 15})
        # DIP28 / CERDIP28 for PLS100/101 maps 1:1.
        lp28, _ = spld.normalize_spld_pins({"a": 2, "ce_n": 19, "y": 18}, "CERDIP28", 28)
        self.assertEqual(lp28, {"a": 2, "ce_n": 19, "y": 18})

    def test_row_encode_and_eval_roundtrip(self):
        spec = spld.SMALL_SPECS["PAL10L8"]
        bits = [0] * spec["count"]
        cols = spec["cols"]
        col_to_pin = {c: p for p, c in cols.items()}
        signals = {1: 0b1010, 2: 0b1100}
        full = 0b1111
        spld._program_row(bits, 0, spec["width"], cols, (1, -2))
        self.assertEqual(spld._eval_row(bits, 0, spec["width"], col_to_pin, signals, full), 0b0010)
        # Flipping a fuse corrupts the decoded value.
        corrupt = bits.copy()
        corrupt[cols[1]] ^= 1
        self.assertNotEqual(spld._eval_row(corrupt, 0, spec["width"], col_to_pin, signals, full), 0b0010)

    def test_timing_coverage_and_unsourced(self):
        # Sourced combinational SPLD: no estimated_mhz (not clocked).
        mhz, timing = open_spld_timing.estimate_timing("PAL10L8ANC", {19: {1, 2}}, set(), {19})
        self.assertIsNone(mhz)
        self.assertTrue(timing["available"])
        self.assertEqual(timing["datasheet"]["tpd_ns"], 25.0)
        # Sourced registered SPLD with reg-to-reg path -> has estimated_mhz.
        mhz_r, timing_r = open_spld_timing.estimate_timing("PEEL18CV8P-10", {19: {19, 2}}, {19}, {19})
        self.assertIsNotNone(mhz_r)
        self.assertGreater(mhz_r, 0)
        self.assertEqual(timing_r["datasheet"]["tpd_ns"], 10.0)
        # Clocked design WITHOUT reg-to-reg path -> estimated_mhz MUST be omitted (None).
        mhz_noreg2reg, timing_nr = open_spld_timing.estimate_timing("PEEL18CV8P-10", {19: {2, 3}}, {19}, {19})
        self.assertIsNone(mhz_noreg2reg)
        self.assertTrue(timing_nr["available"])
        # Unsourced grade returns available=False cleanly.
        mhz_u, timing_u = open_spld_timing.estimate_timing("GAL16V8D-10Q/883", {19: {19, 2}}, {19}, {19})
        self.assertIsNone(mhz_u)
        self.assertFalse(timing_u["available"])

    def test_datasheet_values(self):
        """Values that were wrong before, with the page that was read."""
        for part, key, value in (
            ("GAL22V10D-10LJ", "fmax_mhz", 110),         # Lattice GAL22V10 p. 9
            ("GAL22V10D-20LPI", "fmax_mhz", 45.4),       # 50 MHz is the figure without feedback
            ("GAL26CLV12D-7LJ", "fmax_mhz", 117),        # Lattice GAL26CLV12 p. 7
            ("ATF22V10C-7PX", "tco_ns", 5.5),            # Atmel 0735U p. 5 note 2, DIP only
            ("ATF22V10C-7JU", "tco_ns", 4.5),
            ("PAL16R8-4JC", "tco_ns", 4.5),              # Cypress 1994 p. 2-8
            ("PAL16R8-5PC", "tco_ns", 5),
            ("PAL16R4-7DMB", "tco_ns", 6),               # Cypress military
            ("PAL16C1CN", "tpd_ns", 40),                 # AMD/MMI 1988 p. 5-59
            ("PAL16C1NC", "tpd_ns", 35),                 # National 1990 p. 2-5
            ("PAL16C1ANC", "tpd_ns", 30),
            ("PAL10H8A2NC", "tpd_ns", 35),
            ("PAL16L2CN", "tpd_ns", 35),                 # not the PAL16L8 family
            ("PAL20L2ANC", "tpd_ns", 25),
            ("PAL20X10ACNS", "tsu_ns", 30),              # AMD 1990 p. 2-201, not the PAL20R8 family
            ("PAL20X10ACNS", "tco_ns", 15),
            ("PAL20X8NC", "tpd_ns", 50),                 # National 1990 p. 2-64
            ("PAL20L10ACNL", "tpd_ns", 30),
            ("PAL20RA10CNS", "tpd_ns", 35),              # AMD 1990 p. 2-161, active high
            ("PAL20RA10-20CJS", "tsu_ns", 13),
            ("PEEL18CV8P-10", "fmax_mhz", 100),          # ICT 1994 p. 3-9, clock width
            ("PEEL22CV10AP-25", "fmax_mhz", 38.4),       # ICT 1994 p. 3-35, clock width
            ("S82S153F", "tpd_ns", 60),                  # Signetics 1981 pp. 63 and 65 disagree
            ("PLS153AN", "tpd_ns", 30),                  # Signetics 1987 p. 4-18
            ("AMPAL18P8BDE", "tpd_ns", 20),              # AMD/MMI 1988 p. 5-208, extended range
        ):
            self.assertEqual(open_spld_timing.lookup_part(part)[1][key], value, (part, key))

    def test_every_grade_respects_its_limits(self):
        for key, spec in open_spld_timing.SPECS.items():
            if spec["fmax_mhz"] is None:
                continue
            self.assertLessEqual(spec["tcf_ns"], spec["tco_ns"], key)
            mhz, t = open_spld_timing.estimate_timing("", {1: {1, 2}, 3: {1}}, {1}, {1, 3},
                                                      spec_override=(key[1], spec))
            self.assertLessEqual(mhz, spec["fmax_mhz"], key)
            self.assertLessEqual(mhz, 1000 / (spec["tcf_ns"] + spec["tsu_ns"]), key)
            self.assertGreaterEqual(t["clock_to_output_ns"], max(spec["tco_ns"], spec["tcf_ns"] + spec["tpd_ns"]), key)
            self.assertGreaterEqual(t["setup_ns"], spec["tsu_ns"], key)

    def test_estimate_is_a_bound(self):
        est = open_spld_timing.estimate_timing

        def run(part, fanin, regs=(), outs=None, **kw):
            mhz, t = est(part, fanin, regs, set(fanin) if outs is None else outs, **kw)
            self.assertTrue(t["available"], t)
            self.assertEqual(mhz, t["max_clock_mhz"])
            return t

        # An output enable term can be slower than the data path (tEA 9 ns, tPD 7.5 ns).
        t = run("GAL16V8D-7LP", {19: {2}}, enable_fanin={19: {3}})
        self.assertEqual((t["input_to_output_ns"], t["output_enable_ns"]), (9.0, 9.0))
        # The enable of a registered output is no setup or register path.
        t = run("GAL22V10D-10LJ", {23: {2}}, {23}, enable_fanin={23: {3}})
        self.assertEqual((t["setup_ns"], t["input_to_output_ns"], t["max_clock_mhz"]), (6.0, 10.0, None))
        # Asynchronous reset is slower than tCO, also when later logic uses the register.
        t = run("GAL22V10D-10LJ", {23: {2}, 22: {23}}, {23}, reset_fanin={23: {4}})
        self.assertEqual((t["reset_to_output_ns"], t["clock_to_output_ns"]), (23.0, 12.5))
        # The synchronous preset term has a longer setup time (tSPR 8 ns).
        t = run("GAL22V10D-10LJ", {23: {2, 23}}, {23}, preset_fanin={23: {4, 23}})
        self.assertEqual((t["setup_ns"], t["max_clock_mhz"]), (8.0, 95.2))
        # Read the clock to combinational output row, not tCF + tPD.
        self.assertEqual(run("PEEL18CV8P-15", {19: {2}, 18: {19}}, {19})["clock_to_output_ns"], 25.0)
        # AMD does not guarantee tCF (it would be 0 ns here).
        self.assertEqual(run("PALCE16V8Z-25PC", {19: {2}, 18: {19}}, {19})["clock_to_output_ns"], 35.0)
        # Only the Z parts add the wake-up time from automatic standby.
        self.assertEqual(run("GAL16V8Z-12QP", {19: {2}})["input_to_output_ns"], 25.0)
        self.assertEqual(run("GAL16V8ZD-12QP", {19: {2}})["input_to_output_ns"], 12.0)
        # The longest path in ns counts, not the one with most passes.
        t = run("ATF1502AS-10JU44", {"a": {2}, "b": {"a"}, 5: {"b"}, 6: {2}}, outs={5, 6},
                extra_delay_by_node={6: 30.0})
        self.assertEqual((t["input_to_output_ns"], t["passes"]["comb"]), (40.0, 3))
        # Slow slew and product-term clock of the ATF15xx.
        t = run("ATF1504AS-10JU44", {4: {4}, 5: {2}}, {4}, slow_slew=True)
        self.assertEqual((t["input_to_output_ns"], t["clock_to_output_ns"]), (14.0, 9.0))
        t = run("ATF1504AS-10JU44", {4: {4}}, {4}, clock_fanin={4: {6}})
        self.assertEqual((t["clock_to_output_ns"], t["max_clock_mhz"]), (10.0, 100.0))
        # Two clocks: the launching clock edge can arrive late.
        t = run("ATF1504AS-10JU44", {4: {5}, 5: {4}}, {4, 5}, clock_fanin={4: {6}})
        self.assertEqual(t["max_clock_mhz"], 58.8)
        # Feedback through a pin of a bidirectional output includes the output buffer and the enable.
        t = run("GAL16V8D-7LP", {19: {2}, 18: {19}}, enable_fanin={19: {3}}, pad_feedback={19})
        self.assertEqual(t["input_to_output_ns"], 16.5)

    def test_estimate_is_withheld_when_unknown(self):
        est = open_spld_timing.estimate_timing
        # A register that clocks another register.
        mhz, t = est("ATF1504AS-10JU44", {4: {4}, 5: {5}}, {4, 5}, {4, 5}, clock_fanin={5: {4}})
        self.assertIsNone(mhz)
        self.assertIsNone(t["clock_to_output_ns"])
        self.assertIn("clocks or resets another register", t["notes"][0])
        # A misprinted reset row (Atmel 0779 p. 5 gives 3.0 ns for the 30 ns part).
        _, t = est("ATF22LV10CQZ-30JU", {23: {2}}, {23}, {23}, reset_fanin={23: {4}})
        self.assertIsNone(t["reset_to_output_ns"])
        self.assertTrue(t["notes"])
        # A combinational loop has no longest path.
        mhz, t = est("GAL16V8D-7LP", {19: {18}, 18: {19, 2}}, set(), {18, 19})
        self.assertFalse(t["available"])
        self.assertIn("loop", t["reason"])

    def test_unknown_part_rejected(self):
        with self.assertRaises(ValueError):
            spld.build(SimpleNamespace(
                device="PAL99Z99", source=[EX / "comb.v"], pcf=EX / "comb20.pcf",
                top="top", yosys="yosys", out=Path("unused"),
            ))


if __name__ == "__main__":
    if "--sweep" in sys.argv:
        p = argparse.ArgumentParser()
        p.add_argument("--sweep", type=Path, required=True)
        p.add_argument("--yosys", default="yosys")
        p.add_argument("--jedutil", default="jedutil")
        p.add_argument("--jobs", type=int, default=4)
        sweep(p.parse_args())
    else:
        unittest.main()
