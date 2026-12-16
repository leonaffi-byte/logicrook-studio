"""Regression checks for the published paired measurements. No FPGA tools required."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from check_fpga_benchmarks import audit, read
from compare_gowin_router import TARGETS, summarize
from compare_gowin_fast import normalized_synthesis, validate as validate_fast


def inputs(family, prefix=""):
    folder = ROOT / "results" / family
    return read(folder / (prefix + "trials.csv")), read(folder / (prefix + "summary.csv"))


class BenchmarkChecks(unittest.TestCase):
    def test_verified_objective_measurements(self):
        from compare_clocked_objectives import CASES, device, summarize

        rows, reported = inputs("clocked/objectives")
        self.assertEqual(len(rows), 4 * len(CASES))
        self.assertEqual(len({r["cli"] for r in rows}), 2)
        for mode in ("previous", "updated"):
            self.assertEqual(len({r["cli"] for r in rows if r["mode"] == mode}), 1)
        for row in rows:
            objective, family, top = CASES[row["case"]]
            self.assertEqual((row["objective"], row["family"], row["top"]), (objective, family, top))
            self.assertEqual(row["part"], device(family).split(":")[-1])
            self.assertEqual(row["cycles"], "2000")
            self.assertEqual(row["compared"], {"counter": "15792", "sha512": "65142"}.get(top, "31584"))
            self.assertGreaterEqual(float(row["mhz"]), 50)
            self.assertIn("matched registers", row["proof"])
            self.assertTrue(row["proof"].endswith(", SAT)"))
            if top == "sha512":
                self.assertIn("3674 matched registers", row["proof"])
            self.assertEqual(row["native"], str(row["mode"] == "updated" and top != "counter"))
            for key in ("pins", "rtl", "synth", "route", "gates", "image", "cli"):
                self.assertRegex(row[key], "^[0-9a-f]{64}$")
            row["sample"] = int(row["sample"])
            row["seconds"] = float(row["seconds"])
            self.assertGreater(row["seconds"], 0)
        expected = [{k: str(v) for k, v in row.items()} for row in summarize(rows)]
        self.assertEqual(reported, expected)
        for key in ("route", "image", "proof", "gates", "mhz", "compared"):
            with self.assertRaises(ValueError):
                list(summarize([dict(rows[0], **{key: "changed"}), *rows[1:]]))

    def test_checked_builds_use_the_same_design_and_samples(self):
        from compare_clocked_checks import PARTS, TARGETS as gowin, DESIGNS, summary

        rows, reported = inputs("clocked")
        self.assertEqual((len(rows), len(reported)), (112, 28))
        self.assertEqual(len({row["cli"] for row in rows}), 1)
        for family in [*PARTS, *gowin]:
            for top in DESIGNS:
                group = [r for r in rows if r["family"] == family and r["top"] == top]
                self.assertEqual(len(group), 4)
                modes = ["auto", "icarus"]
                self.assertEqual(sorted((int(r["sample"]), r["mode"]) for r in group),
                                 [(s, m) for s in (1, 2) for m in modes])
                self.assertNotEqual(group[0]["mode"], group[2]["mode"])
                for key in ("rtl", "pins", "synth", "route", "image", "cli"):
                    self.assertRegex(group[0][key], r"^[0-9a-f]{64}$")
                    self.assertEqual(len({r[key] for r in group}), 1)
                self.assertEqual(len({r["mhz"] for r in group}), 1)
                for r in group:
                    self.assertEqual(r["part"], PARTS[family] if family in PARTS else gowin[family][1])
                    self.assertEqual(r["cycles"], "2000")
                    self.assertEqual(int(r["compared"]), 15792 if top == "counter" else 31584)
                    self.assertGreater(float(r["mhz"]), 0)
                    self.assertTrue(0 < float(r["seconds"]) < float("inf"))
                    r["seconds"] = float(r["seconds"])
                    self.assertIn(r["native"], ("True", "False"))
                    r["native"] = r["native"] == "True"
                    self.assertEqual(r["native"], r["mode"] == "auto" and top != "counter")
        self.assertEqual(reported, [{k: str(v) for k, v in r.items()} for r in summary(rows)])

    def test_series7_shared_carry_terms_preserve_registered_logic(self):
        from compare_series7_carry import summarize as carry_summary

        for prefix, seeds in (("", 7), ("area_", 1)):
            trials, published = inputs("series7/carry", prefix)
            self.assertEqual(len(trials), 16 * seeds)
            summary = carry_summary(trials, seeds)
            self.assertEqual([{k: str(v) for k, v in row.items()} for row in summary], published)
            for row in summary:
                self.assertLess(int(row["updated_sites"]), int(row["previous_sites"]))
            for row in trials:
                expected = {"acc8": 40, "fir": 31}[row["top"]] if row["mode"] == "updated" else 0
                self.assertEqual(int(row["pairs"]), expected)
                for key in ("cli", "rtl", "pins", "synth", "mapped", "fasm"):
                    self.assertRegex(row[key], r"^[0-9a-f]{64}$")
                if row["selected"] == "1":
                    self.assertRegex(row["image"], r"^[0-9a-f]{64}$")
            for key, bad in [("ff", "0"), ("synth", ""), ("pins", ""), ("pairs", "1"),
                             ("init_bits", "1"), ("mhz", "NaN")]:
                with self.subTest(key=key, prefix=prefix), self.assertRaises(ValueError):
                    carry_summary([dict(trials[0], **{key: bad}), *trials[1:]], seeds)

    def test_series7_sweep_keeps_simulation_and_implementation(self):
        from benchmark_series7 import PARTS

        first = {(r["family"], r["top"]): r for r in read(ROOT / "results/clocked/trials.csv")
                 if r["mode"] == "auto"}
        rows = read(ROOT / "results/clocked/sweep.csv")
        self.assertEqual(len(rows), 32)
        self.assertEqual(len({r["cli"] for r in rows}), 2)
        for family in PARTS:
            for top in ("acc8", "crc8"):
                group = [r for r in rows if r["family"] == family and r["top"] == top]
                self.assertEqual(sorted((r["sample"], r["mode"]) for r in group),
                                 [(i, m) for i in ("1", "2") for m in ("after", "before")])
                self.assertNotEqual(group[0]["mode"], group[2]["mode"])
                reference = first[family, top]
                for r in group:
                    for key in ("part", "rtl", "pins", "synth", "route", "image", "mhz",
                                "compared", "cycles", "native"):
                        self.assertEqual(r[key], reference[key])
                    self.assertEqual(r["native"], "True")
                    self.assertRegex(r["cli"], r"^[0-9a-f]{64}$")
                    self.assertEqual(r["cli"] == reference["cli"], r["mode"] == "before")
                    self.assertTrue(0 < float(r["seconds"]) < float("inf"))
                    self.assertGreater(int(r["sat_cells"]), 0)
                self.assertLess(max(int(r["sat_cells"]) for r in group if r["mode"] == "after"),
                                min(int(r["sat_cells"]) for r in group if r["mode"] == "before"))

    def test_published_results(self):
        for family, prefix, count in [("series7", "", 12), ("gowin", "", 6), ("gowin", "area_", 6),
                                      ("gowin", "fir_", 1), ("gowin", "product_", 3),
                                      ("gowin", "serial_fir_", 1), ("gowin", "serial_product_", 3),
                                      ("gowin", "acc_", 3), ("gowin", "gw12_fir_", 2),
                                      ("gowin", "registered_fir_", 2),
                                      ("gowin/before_lut4", "", 6), ("gowin/before_lut4", "area_", 6),
                                      ("gowin/before_lut4", "fir_", 1), ("gowin/before_lut4", "product_", 3)]:
            with self.subTest(family=family, prefix=prefix):
                field, ratios = audit(*inputs(family, prefix))
                self.assertEqual(field, "sites" if family == "series7" else "lut4")
                self.assertEqual(len(ratios), count)

    def test_series7_profiles_match_checked_placements_and_share_stock(self):
        folder = ROOT / "results/series7/profiles"
        checked = read(folder / "verification.csv")
        keyed = {(r["part"], r["top"], r["profile"]): r for r in checked}
        self.assertEqual(len(checked), 48)
        self.assertEqual(len(keyed), len(checked))
        self.assertEqual({r["family"] for r in checked}, {"artix7", "spartan7", "kintex7", "zynq7"})
        control = None
        for prefix, profile in [("", "native"), ("fast_", "fast"), ("previous_", "previous")]:
            rows, summary = inputs("series7/profiles", prefix)
            self.assertEqual(len(audit(rows, summary)[1]), 16)
            stock = [s for s in rows if s["mode"] == "stock"]
            if control is None:
                control = stock
            self.assertEqual(stock, control)
            for trial in rows:
                if trial["mode"] == "stock":
                    continue
                proof = keyed[trial["part"], trial["top"], profile]
                for column in ("image", "family", "xdc", "mhz", "sites", "lut", "ff", "dsp", "carry", "bram"):
                    self.assertEqual(trial[column], proof[column])
                self.assertEqual(proof["seed"], "1")
                self.assertEqual((proof["formal"], proof["simulation"]), ("pass", "pass"))
                self.assertEqual((proof["reference_match"], proof["readback"]), ("True", "True"))
                self.assertLessEqual(int(proof["local_register_pairs"]), int(proof["pairs"]))
                self.assertLessEqual(int(proof["pairs"]), int(proof["lut"]) - int(proof["sites"]))
                if trial["top"] == "counter":
                    self.assertEqual(int(proof["sites"]), 24 if profile == "previous" else 22)
        for part, top, profile in keyed:
            self.assertEqual(keyed[part, top, profile]["source"], keyed[part, top, "native"]["source"])
        self.assertEqual(sum(int(r["pairs"]) for r in checked), 1320)

    def test_series7_product_routes_keep_matching_constraints_and_clocks(self):
        folder = ROOT / "results/series7/products"
        checks = read(folder / "cases.csv")
        self.assertEqual((len(checks), sum(int(r["cycles"]) for r in checks)), (13, 26624))
        self.assertEqual(sum(r["paired"] == "True" for r in checks), 5)
        self.assertTrue(all(r["mismatches"] == "0" and r["dsp"] == "2" for r in checks))
        fixtures = read(folder / "fixtures.csv")
        self.assertEqual(len(fixtures), len(checks))
        for c, routed in zip(checks, fixtures):
            for key in ("kind", "width", "extra", "dsp"):
                self.assertEqual(c[key], routed[key])
            self.assertEqual(c["paired"] == "True", routed["pairs"] == "1")
            self.assertEqual((routed["simulation"], routed["formal"]), ("pass", "pass"))
            self.assertEqual(routed["cycles"], "2000")
            self.assertRegex(routed["verified_image_sha256"], "^[a-f0-9]{64}$")
        proofs = {(r["part"], r["profile"]): r for r in read(folder / "verification.csv")}
        self.assertEqual(len(proofs), 8)
        for profile, prefix in [("native", ""), ("fast", "fast_")]:
            trials, summaries = inputs("series7/products", prefix)
            self.assertEqual(len(audit(trials, summaries)[1]), 4)
            self.assertTrue(all(r["timing_comparable"] == "False" for r in summaries))
            for trial in trials:
                if trial["mode"] == "native":
                    proof = proofs[trial["part"], profile]
                    self.assertEqual((proof["simulation"], proof["formal"]), ("pass", "pass"))
                    self.assertEqual((proof["readback"], proof["reference_match"]), ("True", "True"))
                    for column in ("image", "xdc", "mhz", "sites", "ff", "dsp"):
                        self.assertEqual(trial[column], proof[column])
        for file, field, labels in [("routes.csv", "pairing", ("off", "auto")),
                                    ("common_router.csv", "source", ("stock", "fast"))]:
            rows = read(folder / file)
            index = {(r["part"], r[field], int(r["seed"])): r for r in rows}
            self.assertEqual((len(rows), len(index)), (24, 24))
            for part, profile in proofs:
                if profile != "fast":
                    continue
                for label in labels:
                    routes = [index[part, label, seed] for seed in (1, 2, 3)]
                    for r in routes:
                        self.assertEqual(r["pins_sha256"], proofs[part, profile]["xdc"])
                        self.assertEqual(r["dsp"], "8")
                        if field == "source":
                            self.assertEqual(r["timed_pcin_bits"], "192" if label == "fast" else "0")
                            self.assertEqual(r["delay_sha256"], index[part, "stock", 1]["delay_sha256"])
                    if field == "pairing":
                        chosen, = [r for r in routes if r["selected"] == "1"]
                        self.assertEqual(float(chosen["mhz"]), max(float(r["mhz"]) for r in routes))
                        self.assertRegex(chosen["verified_image_sha256"], "^[a-f0-9]{64}$")

    def test_gowin_fast_router_trials_hold_placement_constant(self):
        rows = read(ROOT / "results/gowin/fast_routes.csv")
        self.assertEqual(len(rows), 45)
        self.assertEqual({r["family"] for r in rows}, {"gw1n", "gw2a", "gw5a"})
        for family in ("gw1n", "gw2a", "gw5a"):
            for seed in range(1, 6):
                samples = [r for r in rows if r["family"] == family and r["seed"] == str(seed)]
                self.assertEqual({r["method"] for r in samples}, {"router1", "router2", "alternate"})
                for field in ("part", "cst", "netlist", "placement", "cells", "router", "lut4", "dff"):
                    self.assertEqual(len({r[field] for r in samples}), 1)
                for row in samples:
                    self.assertGreaterEqual(float(row["mhz"]), 50)
                    self.assertGreater(float(row["router_s"]), 0)
                    self.assertGreater(float(row["seconds"]), float(row["router_s"]))

    def test_gowin_parity_routes_check_both_polynomials(self):
        from hashlib import sha256
        from benchmark_gowin import DESIGNS, TARGETS

        rows = read(ROOT / "results/gowin/parity_routes.csv")
        original = (ROOT / "designs" / DESIGNS["crc8"] / "crc8.v").read_bytes().replace(b"\r\n", b"\n")
        indexed = {(r["family"], r["polynomial"], r["mode"]): r for r in rows}
        self.assertEqual(len(rows), 12)
        self.assertEqual(len(indexed), 12)
        for family, (die, part) in TARGETS.items():
            for polynomial in ("edb88320", "82f63b78"):
                src = original.replace(b"32'hedb88320", b"32'h" + polynomial.encode("ascii"))
                base, new = [indexed[family, polynomial, mode] for mode in ("baseline", "candidate")]
                for r in (base, new):
                    self.assertEqual((r["die"], r["part"]), (die, part))
                    self.assertEqual(r["rtl"], sha256(src).hexdigest())
                    self.assertEqual((r["dff"], r["alu"], r["dsp"]), ("400", "0", "0"))
                    self.assertEqual((r["check"], r["routing"]), ("verified", "Gowin Router2"))
                    self.assertEqual(float(r["target"]), 50)
                    mhz = [float(r[f"seed{i}_mhz"]) for i in range(1, 4)]
                    self.assertTrue(all(50 <= x < float("inf") for x in mhz))
                    self.assertIn(r["selected"], ("1", "2", "3"))
                    self.assertAlmostEqual(float(r["mhz"]), mhz[int(r["selected"]) - 1], delta=0.011)
                    for key in ("cli", "rtl", "synth", "cst", "image"):
                        self.assertRegex(r[key], r"^[0-9a-f]{64}$")
                for key in ("cst", "synth", "rtl"):
                    self.assertEqual(base[key], new[key])
                self.assertLess(int(new["lut4"]), int(base["lut4"]))
                for i in range(1, 4):
                    self.assertGreater(float(new[f"seed{i}_mhz"]), float(base[f"seed{i}_mhz"]))


    def test_gowin_crc_parity_preserves_implementation_checks(self):
        previous = {r["family"]: r for r in inputs("gowin", "packing_")[0]
                    if r["top"] == "crc8" and r["mode"] == "candidate" and r["sample"] == "0"}
        observations = {}
        for prefix, checked in [("parity_", False), ("parity_checked_", True)]:
            rows, published = inputs("gowin", prefix)
            summary = validate_fast(rows, parity=True, checked=checked)
            self.assertEqual(len(rows), 24)
            self.assertEqual(len(summary), 3)
            self.assertEqual([{k: str(v) for k, v in r.items()} for r in summary], published)
            for r in rows:
                old = previous[r["family"]]
                for k in ("part", "die", "top", "dff", "dsp", "embedded_dff", "alu", "rtl", "cst", "target"):
                    self.assertEqual(r[k], old[k])
                if r["mode"] == "baseline":
                    for k in ("cli", "image", "mhz", "lut4"):
                        self.assertEqual(r[k], old[k])
                else:
                    self.assertGreater(float(r["mhz"]), float(old["mhz"]))
                    self.assertLess(int(r["lut4"]), int(old["lut4"]))
                key = r["family"], r["mode"]
                result = tuple(r[k] for k in ("synth", "image", "lut4", "dff", "mhz", "routing", "cli"))
                self.assertEqual(observations.setdefault(key, result), result)
            for key, wrong in [("synth", "a" * 64), ("dff", "399"), ("routing", "Gowin Router1")]:
                corrupted = [dict(r, **{key: wrong}) if r["mode"] == "candidate" else r for r in rows]
                with self.subTest(key=key, checked=checked), self.assertRaises(ValueError):
                    validate_fast(corrupted, parity=True, checked=checked)
            with self.assertRaises(ValueError):
                validate_fast(rows, parity=True, checked=not checked)

    def test_gowin_packing_reproduces_fast_build(self):
        trials, published = inputs("gowin", "packing_")
        previous = {(r["family"], r["top"]): r for r in inputs("gowin", "fast_")[0]
                    if r["mode"] == "fast-build" and r["sample"] == "0"}
        results = validate_fast(trials, packers=True)
        self.assertEqual(len(trials), 96)
        self.assertEqual(len(results), 12)
        self.assertEqual([{k: str(v) for k, v in r.items()} for r in results], published)
        for row in trials:
            control = previous[row["family"], row["top"]]
            for key in ("die", "part", "rtl", "cst", "target", "routing", "mhz", "lut4",
                        "dff", "dsp", "embedded_dff", "alu", "image"):
                self.assertEqual(row[key], control[key])
            if row["mode"] == "baseline":
                self.assertEqual(row["synth"], control["synth"])
                self.assertEqual(row["cli"], control["cli"])
        for key in ("synth", "synth_normalized", "packer", "cli", "image"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_fast([dict(trials[0], **{key: "0" * 64}), *trials[1:]], packers=True)
        for key in ("synth_normalized", "image", "routing", "mhz"):
            changed = [dict(r, **{key: "1" * 64}) if r["mode"] == "candidate" else r for r in trials]
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_fast(changed, packers=True)

    def test_only_yosys_source_locations_ignore_the_toolchain_directory(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "synth.json"
            def normalized(kit, key="src", location="mul2dsp.v:5"):
                value = "a.v:1|" + str(kit / "bin") + os.sep + "../share/yosys/" + location
                path.write_text(json.dumps({key: value}), encoding="utf8")
                return normalized_synthesis(path, kit)
            a, b = Path(work) / "kit a", Path(work) / "kit b"
            self.assertEqual(normalized(a), normalized(b))
            self.assertNotEqual(normalized(a), normalized(b, location="mul2dsp.v:6"))
            self.assertNotEqual(normalized(a, "other"), normalized(b, "other"))

    def test_gowin_fast_build_matches_checked_inputs(self):
        trials, published = inputs("gowin", "fast_")
        verified = {(r["family"], r["top"]): r for r in read(ROOT / "results/gowin/registered_area.csv")}
        results = validate_fast(trials)
        self.assertEqual(len(trials), 96)
        self.assertEqual(len(results), 12)
        self.assertEqual([{k: str(v) for k, v in r.items()} for r in results], published)
        for row in trials:
            control = verified[row["family"], row["top"]]
            for key in ("part", "rtl", "cst", "target"):
                self.assertEqual(row[key], control[key])
            self.assertEqual(row["synth"], control["area_synth"])
            for key in ("lut4", "dff", "dsp", "embedded_dff", "alu"):
                self.assertEqual(row[key], control["area_" + key])
            if row["mode"] == "minimum-area" or row["top"] != "fir":
                self.assertEqual(row["image"], control["area_sha256"])
            else:
                self.assertEqual(row["routing"], "Gowin Router2 with alternate weights")
        for key, bad in [("seconds", "nan"), ("seconds", "0"), ("check", "skipped"),
                         ("part", "GW1N"), ("mhz", "1"), ("cst", "1" * 64),
                         ("image", "2" * 64), ("synth", "3" * 64), ("cli", "4" * 64)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_fast([dict(trials[0], **{key: bad}), *trials[1:]])
        with self.assertRaises(ValueError):
            validate_fast(trials[:-1])
        with self.assertRaises(ValueError):
            validate_fast([*trials, trials[-1]])

    def test_gowin_router_preserves_implementation_and_verified_warmups(self):
        trials, published = inputs("gowin", "router_")
        self.assertEqual(len(trials), 96)
        for row in trials:
            self.assertEqual((row["die"], row["part"]), TARGETS[row["family"]])
            self.assertEqual(float(row["target"]), 100 if row["top"] == "counter" else 50)
            self.assertGreaterEqual(float(row["mhz"]), float(row["target"]))
            for key in ("cst", "synth", "route", "report", "image"):
                self.assertRegex(row[key], r"^[0-9a-f]{64}$")
        actual = summarize(trials, 3)
        self.assertEqual([{k: str(v) for k, v in row.items()} for row in actual], published)
        for key in ("cst", "synth", "route", "report", "image", "mhz", "lut4", "formal"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                summarize([dict(trials[0], **{key: "changed"}), *trials[1:]], 3)
        with self.assertRaises(ValueError):
            summarize(trials[:-1], 3)
        with self.assertRaises(ValueError):
            summarize([*trials, trials[-1]], 3)

    def test_gowin_placement_preserves_report_and_configuration(self):
        trials, published = inputs("gowin", "placement_")
        self.assertEqual(len(trials), 72)
        actual = summarize(trials, 2)
        self.assertEqual([{k: str(v) for k, v in row.items()} for row in actual], published)
        for row in trials:
            self.assertEqual((row["die"], row["part"]), TARGETS[row["family"]])
            self.assertEqual(float(row["target"]), 100 if row["top"] == "counter" else 50)
            self.assertGreaterEqual(float(row["mhz"]), float(row["target"]))
            for key in ("cst", "synth", "route", "report", "image"):
                self.assertRegex(row[key], r"^[0-9a-f]{64}$")

    def test_gowin_fanout_preserves_verified_builds(self):
        trials, published = inputs("gowin", "fanout_")
        self.assertEqual(len(trials), 96)
        actual = summarize(trials, 3, checked=True)
        self.assertEqual([{k: str(v) for k, v in row.items()} for row in actual], published)
        for row in trials:
            self.assertEqual((row["die"], row["part"]), TARGETS[row["family"]])
            self.assertEqual(float(row["target"]), 100 if row["top"] == "counter" else 50)
            self.assertGreaterEqual(float(row["mhz"]), float(row["target"]))
            for key in ("cst", "synth", "route", "report", "image"):
                self.assertRegex(row[key], r"^[0-9a-f]{64}$")
        # Both a skipped check and a different placed design invalidate a pair.
        for field, value in [("formal", "not run"), ("route", "0" * 64)]:
            changed = [*trials[:-1], dict(trials[-1], **{field: value})]
            with self.assertRaises(ValueError):
                summarize(changed, 3, checked=True)

    def test_gowin_fanout_pico_replays_match_the_repository_design(self):
        from compare_gowin_router import pico_source
        from hashlib import sha256
        rows = read(ROOT / "results/gowin/fanout_pico.csv")
        self.assertEqual([(int(r["seed"]), r["mode"]) for r in rows],
                         [(1, "previous"), (1, "candidate"), (2, "candidate"), (2, "previous")])
        self.assertEqual({r["rtl"] for r in rows}, {sha256(pico_source()).hexdigest()})
        self.assertEqual({r["part"] for r in rows}, {TARGETS["gw2a"][1]})
        self.assertEqual({r["objective"] for r in rows}, {"fast-build"})
        for key in ("chip", "pins", "synth"):
            self.assertEqual(len({r[key] for r in rows}), 1)
        for mode in ("previous", "candidate"):
            self.assertEqual(len({r["router"] for r in rows if r["mode"] == mode}), 1)
        self.assertEqual(len({r["router"] for r in rows}), 2)
        for row in rows:
            self.assertGreater(float(row["seconds"]), 0)
            self.assertGreater(float(row["mhz"]), 0)
            self.assertGreater(int(row["lut4"]), 0)
            for key in ("chip", "pins", "synth", "route", "report", "router"):
                self.assertRegex(row[key], r"^[0-9a-f]{64}$")
        for first, second in (rows[:2], rows[2:]):
            for key in ("route", "report", "mhz", "lut4"):
                self.assertEqual(first[key], second[key])

    def test_gowin_objectives_share_the_same_stock_baseline(self):
        def baseline(prefix):
            fields = ("die", "part", "top", "cst", "target", "image", "mhz", "lut4", "dff", "dsp", "alu")
            return {tuple(s[k] for k in fields) for s in inputs("gowin", prefix)[0] if s["mode"] == "stock"}

        self.assertEqual(baseline(""), baseline("area_"))
        self.assertEqual(len(baseline("")), 6)

    def test_timed_gowin_builds_match_independently_repacked_routes(self):
        self.check_gowin_trials("area.csv", "gw12_fir_")
        self.check_gowin_trials("registered_area.csv", "registered_fir_")

    def check_gowin_trials(self, table, filters):
        targets = {(r["family"], r["top"]): r for r in read(ROOT / "results/gowin" / table)}
        trials, results = [], []
        for prefix in ("area_", "acc_", filters, "fir_"):
            rows, summary = inputs("gowin", prefix)
            trials.extend(rows)
            results.extend(summary)
        _, ratios = audit(trials, results)
        self.assertEqual(len(ratios), 12)
        self.assertEqual(set(targets), {(r["family"], r["top"]) for r in results})
        for row in trials:
            expected = targets[row["family"], row["top"]]
            for key in ("part", "cst", "target"):
                self.assertEqual(row[key], expected[key])
            if row["mode"] == "native":
                self.assertEqual(row["image"], expected["area_sha256"])
                for key in ("mhz", "lut4", "dff", "alu", "dsp"):
                    self.assertEqual(row[key], expected["area_" + key])
        with self.assertRaisesRegex(ValueError, "Duplicate summary rows"):
            audit(trials + trials, results + results)

    def test_gowin_counter_coverage_and_reference_images(self):
        folder = ROOT / "results" / "gowin"

        def by_part(filename):
            rows = read(folder / filename)
            table = {(s["device"], s["part"]): s for s in rows}
            self.assertEqual(len(table), len(rows))
            return table

        perf = by_part("counter.csv")
        area = by_part("area_counter.csv")
        refs = by_part("reference.csv")
        self.assertEqual(len(perf), 298)
        self.assertEqual(perf.keys(), area.keys())
        self.assertEqual(perf.keys(), refs.keys())
        for part, row in perf.items():
            self.assertEqual(row["image_sha256"], refs[part]["reference_image_sha256"], part)
            for k in ["package", "clk", "speed", "io", "ff", "alu"]:
                self.assertEqual(row[k], area[part][k], part)
            for result in (row, area[part]):
                self.assertEqual(result["simulation"], "pass", part)
                self.assertEqual(result["formal"], "pass", part)

    def test_both_gowin_mappings_build_identical_sources(self):
        from hashlib import sha256
        from benchmark_gowin import DESIGNS, TARGETS
        from collections import Counter

        records = read(ROOT / "results/gowin/registered_area.csv")
        self.assertEqual(Counter((r["family"], r["top"]) for r in records),
                         Counter((family, top) for family in TARGETS for top in DESIGNS))
        for row in records:
            family, top = row["family"], row["top"]
            with self.subTest(family=family, top=top):
                self.assertEqual(row["part"], TARGETS[family][1])
                source = ROOT / "designs" / DESIGNS[top] / (top + ".v")
                content = source.read_bytes().replace(b"\r\n", b"\n")
                self.assertEqual(row["rtl"], sha256(content).hexdigest())
                self.assertRegex(row["cst"], r"^[0-9a-f]{64}$")
                self.assertEqual((row["formal"], row["simulation"], row["stock_repack"]),
                                 ("pass", "pass", "True"))
                embedded = 256 if top == "fir" and family in ("gw1n", "gw2a") else 0
                self.assertEqual(int(row["default_embedded_dff"]), 0)
                self.assertEqual(int(row["area_embedded_dff"]), embedded)
                self.assertEqual(int(row["default_dff"]), int(row["area_dff"]) + embedded)
                self.assertEqual(row["default_dsp"], row["area_dsp"])
                self.assertEqual(int(row["target"]), 100 if top == "counter" else 50)
                for mode in ("area", "default"):
                    self.assertRegex(row[mode + "_synth"], r"^[0-9a-f]{64}$")
                    self.assertRegex(row[mode + "_sha256"], r"^[0-9a-f]{64}$")
                    self.assertGreaterEqual(float(row[mode + "_mhz"]), int(row["target"]))
                self.assertLess(int(row["area_lut4"]), int(row["default_lut4"]))
                if top in ("crc8", "acc8"):
                    self.assertTrue(row["area_routing"].startswith("Gowin Router"))
                else:
                    self.assertEqual(row["area_routing"], "Timing-driven placement")

    def test_gw5a_output_alu_comparison_keeps_matched_part_and_resources(self):
        from statistics import geometric_mean

        folder = ROOT / "results/gowin"
        updated = {r["design"]: r for r in read(folder / "products.csv") if r["objective"] == "minimum-area"}
        [updated["fir"]] = [r for r in read(folder / "gw5a_registers.csv")
                            if r["design"] == "fir" and r["objective"] == "minimum-area" and r["request"] == "off"]
        clocks, historical, luts = [], [], []
        for prefix, count, speed, gain in (("product_", 3, 13.83, 48.05), ("fir_", 4, 20.86, 57.23)):
            trials, summary = inputs("gowin", prefix)
            for r in summary:
                check = updated[r["top"]]
                self.assertEqual(check["part"], r["part"])
                self.assertEqual({s["cst"] for s in trials if s["top"] == r["top"]}, {check["cst"]})
                self.assertEqual((check["simulation"], check["formal"]), ("pass", "pass"))
                for key in ("dff", "lut4", "alu", "dsp"):
                    self.assertEqual(check[key], r["native_" + key])
                clocks.append(float(check["mhz"]) / float(r["stock_mhz"]))
                historical.append(float(r["speedup"]))
                luts.append(int(check["lut4"]) / int(r["stock_lut4"]))
            self.assertEqual(len(clocks), count)
            self.assertEqual(round(geometric_mean(historical), 2), speed)
            self.assertEqual(round((geometric_mean(clocks) - 1) * 100, 2), gain)
        self.assertEqual(round(100 * (1 - geometric_mean(luts)), 2), 95.83)

    def test_gw5a_fir_uses_hard_products(self):
        _, [fir] = inputs("gowin", "fir_")
        self.assertEqual((fir["family"], fir["top"]), ("gw5a", "fir"))
        self.assertEqual((int(fir["stock_dsp"]), int(fir["native_dsp"])), (0, 8))
        self.assertEqual(int(fir["native_dff"]), 523)
        self.assertLess(int(fir["native_lut4"]), int(fir["stock_lut4"]))

    def test_preloading_keeps_same_fabric_and_images(self):
        for prefix, expected in [("product_", {"dot": 4, "mac": 1, "mulshared": 1}), ("fir_", {"fir": 8})]:
            with self.subTest(prefix=prefix):
                # Isolate the packer change from the later LUT mapping change.
                trials, summary = inputs("gowin/before_lut4", prefix)
                before, _ = inputs("gowin", "serial_" + prefix)
                fields = ("die", "part", "top", "mode", "sample", "target", "cst",
                          "image", "mhz", "lut4", "dff", "alu", "dsp")
                self.assertEqual(sorted(tuple(r[k] for k in fields) for r in trials),
                                 sorted(tuple(r[k] for k in fields) for r in before))
                self.assertEqual({r["top"]: int(r["native_dsp"]) for r in summary}, expected)
                for row in summary:
                    self.assertEqual(row["stock_dsp"], "0")
                    self.assertEqual(row["native_dff"], row["stock_dff"])

    def test_gowin_mapping_regression_on_matched_inputs(self):
        for prefix in ("product_", "fir_", "area_"):
            old, _ = inputs("gowin/before_lut4", prefix)
            trials, _ = inputs("gowin", prefix)
            # Compare every stock route, not the variable host runtime.
            def stock(rows):
                return sorted(tuple(row[k] for k in sorted(row) if k != "seconds")
                              for row in rows if row["mode"] == "stock")
            self.assertEqual(stock(old), stock(trials))
            prior = {(s["part"], s["top"]): s for s in old if s["mode"] == "native"}
            for row in trials:
                if row["mode"] != "native":
                    continue
                previous = prior[row["part"], row["top"]]
                self.assertEqual((row["dff"], row["dsp"]), (previous["dff"], previous["dsp"]))
                self.assertLessEqual(int(row["lut4"]), int(previous["lut4"]))

    def test_warmup_excluded_but_image_must_still_match(self):
        rows, summary = inputs("series7")
        warm = next(row for row in rows if row["sample"] == "0")
        warm["seconds"] = "100000"
        audit(rows, summary)
        warm["image"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Unstable image"):
            audit(rows, summary)

    def test_wrong_constraints_resources_and_medians_are_rejected(self):
        for field, message in [("cst", "constraints"), ("target", "target"), ("lut4", "lut4"), ("dsp", "dsp")]:
            with self.subTest(field=field):
                rows, summary = inputs("gowin")
                rows[0][field] = "123456"
                with self.assertRaisesRegex(ValueError, message):
                    audit(rows, summary)
        rows, summary = inputs("gowin")
        summary[0]["stock_s"] = "123456"
        with self.assertRaisesRegex(ValueError, "median"):
            audit(rows, summary)
        with self.assertRaisesRegex(ValueError, "trial counts"):
            audit(rows[1:], summary)


if __name__ == "__main__":
    unittest.main()
