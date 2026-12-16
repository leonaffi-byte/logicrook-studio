"""Check the measured replay pairs and the recorded end-to-end outcomes."""
import csv
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import compare_series7_placement as replay

DATA = ROOT / "results/series7/large"


def read(name):
    with (DATA / name).open(encoding="utf8", newline="") as src:
        return list(csv.DictReader(src))


class PlacementTests(unittest.TestCase):
    def test_inputs_and_builds_match(self):
        samples = read("samples.csv")
        self.assertEqual(len(samples), 4 * len(replay.CASES))
        checks = {r["case"]: r for r in read("verification.csv")}
        self.assertEqual(set(checks), set(replay.CASES))
        self.assertEqual(set(json.loads((DATA / "sources.json").read_bytes())), set(checks))
        for case, (part, _) in replay.CASES.items():
            for seed in ("1", "2"):
                rows = [r for r in samples if r["case"] == case and r["seed"] == seed]
                replay.check_pair(rows)
                for r in rows:
                    self.assertEqual(r["part"], part)
                    self.assertEqual(r["budget_s"], "75")
                    self.assertGreater(float(r["seconds"]), 0)
                    for key in ("router", "netlist", "delays", "pins", "chipdb"):
                        self.assertRegex(r[key], "^[0-9a-f]{64}$")
                    if case == "sha512" and r["mode"] == "baseline":
                        self.assertEqual(r["status"], "timeout")
                        self.assertGreaterEqual(float(r["seconds"]), float(r["budget_s"]))
                        self.assertFalse(r["mhz"] or r["sites"] or r["fasm"])
                        continue
                    self.assertEqual(r["status"], "ok")
                    self.assertEqual(r["captures"], r["dsp"])
                    self.assertEqual(int(r["launches"]) > 0, int(r["dsp"]) > 0)
                    self.assertGreater(float(r["mhz"]), 0)
                    self.assertRegex(r["fasm"], "^[0-9a-f]{64}$")
                    if seed == "1" and r["mode"] == "candidate":
                        for name in "fasm part lut sites ff dsp carry bram mhz".split():
                            self.assertEqual(r[name], checks[case][name], (case, name))
            for key in ("frames", "bitstream", "readback"):
                self.assertEqual(checks[case][key], "match")
            if checks[case]["verdict"] == "Verified":
                self.assertEqual(checks[case]["simulation"], "pass")
                self.assertEqual(checks[case]["formal"], "pass")
        self.assertEqual(checks["pythondata-cpu-vexriscv"]["simulation"], "fail")
        for case in ("multi_rv", "jpeg_idct", "aes", "sha512"):
            self.assertEqual(checks[case]["verdict"], "Verified", case)

    def test_vex_startup_diagnostics_do_not_replace_the_original_build(self):
        rows = read("vex_startup.csv")
        self.assertEqual([row["variant"] for row in rows], ["original", "mtvec_zero", "defined_bus"])
        original, startup, defined = rows
        source = json.loads((DATA / "sources.json").read_bytes())["pythondata-cpu-vexriscv"]["sources"]
        self.assertEqual([original["source"]], list(source.values()))
        self.assertEqual(len({row["source"] for row in rows}), 3)
        self.assertEqual(len({row["pins"] for row in rows}), 1)
        self.assertEqual(original["features"], startup["features"])
        self.assertNotEqual(original["features"], defined["features"])
        totals = set()
        for row in rows:
            for key in ("source", "features", "pins"):
                self.assertRegex(row[key], r"^[0-9a-f]{64}$")
            self.assertGreater(int(row["compared"]), 0)
            totals.add(int(row["compared"]) + int(row["unknown"]))
        self.assertEqual(len(totals), 1)
        self.assertEqual((original["simulation"], original["verdict"]), ("fail", "Failed"))
        self.assertEqual(int(original["mismatches"]), 29368)
        for row in (startup, defined):
            self.assertEqual((row["simulation"], row["mismatches"]), ("pass", "0"))
        self.assertEqual((startup["formal"], startup["verdict"]), ("not run", "Not fully verified"))
        self.assertEqual((defined["formal"], defined["verdict"]), ("pass", "Verified"))

    def test_reject_unmatched_inputs_and_changed_small_routes(self):
        a, b = read("samples.csv")[:2]
        for key in "seed case budget_s netlist pins delays chipdb packed ff fasm".split():
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.check_pair([a, dict(b, **{key: "wrong"})])

    def test_extra_refinement_trial_has_the_same_inputs(self):
        samples = read("samples.csv")
        base = {(r["case"], r["seed"]): r for r in samples
                if r["mode"] == "candidate" and int(r["packed"]) >= 4096}
        trial = read("refinement.csv")
        self.assertEqual(len(base), len(trial))
        for r in trial:
            ref = base.pop((r["case"], r["seed"]))
            self.assertEqual(r["status"], "ok")
            self.assertNotEqual(r["router"], ref["router"])
            replay.check_pair([dict(ref, mode="baseline"), r])
        self.assertFalse(base)

    def test_compiled_timing_plan_keeps_every_route(self):
        rows = read("routing.csv")
        original = {(r["case"], r["seed"]): r for r in read("samples.csv") if r["mode"] == "candidate"}
        self.assertEqual(len(rows), 4 * len(replay.CASES))
        for key, previous in original.items():
            pair = [r for r in rows if (r["case"], r["seed"]) == key]
            replay.check_pair(pair)
            for r in pair:
                self.assertEqual(r["status"], "ok")
                self.assertGreater(int(r["iterations"]), 0)
                self.assertGreater(float(r["router_s"]), 0)
                self.assertGreater(float(r["seconds"]), float(r["router_s"]))
                for field in ("netlist", "part", "pins", "delays", "chipdb", "mhz", "fasm", "sites"):
                    self.assertEqual(r[field], previous[field])
                for field in ("report", "design"):
                    self.assertRegex(r[field], "^[0-9a-f]{64}$")
                    self.assertEqual(r[field], pair[0][field])
                self.assertEqual(r["iterations"], pair[0]["iterations"])
                self.assertEqual(r["router"] == previous["router"], r["mode"] == "baseline")

    def test_routing_summary_rejects_missing_changed_or_invalid_pairs(self):
        rows = read("routing.csv")
        self.assertIn("10 matched pairs", replay.routing_summary(rows))
        self.assertIn("1.059x", replay.routing_summary(rows))
        with self.assertRaises(ValueError):
            replay.routing_summary(rows[:-1])
        for field, value in [("design", "a" * 64), ("report", ""), ("mhz", "0"), ("seconds", "nan"),
                             ("router_s", "-1"), ("part", "xc7"), ("status", "timeout"),
                             ("router", "b" * 64), ("iterations", "0"), ("mode", "candidate")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.routing_summary([{**rows[0], field: value}, *rows[1:]])

    def test_search_trials_preserve_all_reference_outputs(self):
        original = {(r["case"], r["seed"]): r for r in read("routing.csv") if r["mode"] == "candidate"}
        for filename in ("wire_locations.csv", "wire_costs.csv", "placement_probes.csv", "equations.csv"):
            rows = read(filename)
            self.assertIn("10 matched pairs", replay.routing_summary(rows))
            self.assertEqual(len(rows), 2 * len(original))
            binaries = {mode: {r["router"] for r in rows if r["mode"] == mode}
                        for mode in ("baseline", "candidate")}
            self.assertTrue(all(len(hashes) == 1 for hashes in binaries.values()))
            self.assertNotEqual(binaries["baseline"], binaries["candidate"])
            for key, previous in original.items():
                pair = [r for r in rows if (r["case"], r["seed"]) == key]
                replay.check_pair(pair)
                for r in pair:
                    self.assertEqual(r["status"], "ok")
                    self.assertGreater(float(r["router_s"]), 0)
                    self.assertGreater(float(r["seconds"]), float(r["router_s"]))
                    for field in ("part", "netlist", "pins", "delays", "chipdb", "packed",
                                  "lut", "ff", "dsp", "carry", "bram", "sites", "iterations",
                                  "captures", "launches", "mhz", "fasm", "design", "report"):
                        self.assertEqual(r[field], previous[field], (filename, key, field))

    def test_placement_stages_are_complete_and_use_the_previous_release(self):
        rows = read("placement_probes.csv")
        old = {r["router"] for r in read("wire_costs.csv") if r["mode"] == "candidate"}
        self.assertEqual({r["router"] for r in rows if r["mode"] == "baseline"}, old)
        self.assertIn(" | placement ", replay.routing_summary(rows))
        # Equal HeAP and refinement times imply a 1x placement ratio even
        # when the subset spent in legalisation changes.
        equal = [dict(r, heap_s="0.2", refine_s="0.3",
                      legal_s="0.2" if r["mode"] == "baseline" else "0.1") for r in rows]
        self.assertIn("placement 1.000x", replay.routing_summary(equal))
        for field, value in (("heap_s", "0"), ("heap_s", "nan"), ("legal_s", "0.3"),
                             ("legal_s", "-1"), ("refine_s", ""), ("refine_s", "inf"),
                             ("refine_s", "1000")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay.routing_summary([{**equal[0], field: value}, *equal[1:]])
        del equal[-1]["heap_s"]
        with self.assertRaises(ValueError):
            replay.routing_summary(equal)

    def test_solver_comparison_preserves_inputs_and_accounts_for_time(self):
        rows = read("equations.csv")
        previous = {r["router"] for r in read("../enables/spread/verified.csv") if r["mode"] == "candidate"}
        self.assertEqual({r["router"] for r in rows if r["mode"] == "baseline"}, previous)
        self.assertIn(" | equations ", replay.routing_summary(rows))
        for value in ("", "-1", "0", "1e9", "nan", "inf", rows[0]["heap_s"]):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "equation time"):
                replay.routing_summary([dict(rows[0], solve_s=value), *rows[1:]])
        del rows[-1]["solve_s"]
        with self.assertRaisesRegex(ValueError, "equation time"):
            replay.routing_summary(rows)

    def test_prepared_router_pairs_preserve_the_verified_images(self):
        self.check_builds("placement_checks.csv", "placement_probes.csv")
        self.check_builds("equation_checks.csv", "equations.csv")

    def check_builds(self, controls, samples):
        import compare_series7_router as routers

        rows = read(controls)
        binaries = {r["mode"]: r["router"] for r in read(samples)}
        cases = list(routers.cases("installed"))
        self.assertEqual(len(rows), 2 * len(cases))
        self.assertEqual(len({r["cli"] for r in rows}), 1)
        for part, top, objective, cache in cases:
            pair = [r for r in rows if (r["part"], r["top"]) == (part, top)]
            self.assertEqual([r["mode"] for r in pair], ["baseline", "candidate"])
            for row in pair:
                self.assertEqual((row["objective"], row["cache"]), (objective, cache))
                self.assertEqual(row["router"], binaries[row["mode"]])
                self.assertEqual((row["simulation"], row["formal"], row["readback"]),
                                 ("pass", "pass", "match"))
                for field in "hdl pins synth mapped delay routed report fasm image cli".split():
                    self.assertRegex(row[field], "^[0-9a-f]{64}$")
                for key in row.keys() - {"mode", "router"}:
                    self.assertEqual(row[key], pair[0][key], (part, top, key))

    def test_dsp_capture_paths(self):
        cells = {"mul": {"type": "DSP48E1_DSP48E1", "parameters": {
            "AREG": "1", "BREG": "0", "MREG": "0", "PREG": "0"}}}
        ep = dict(cell="mul", port="A0", event="posedge clk", delay=[0, 1])
        capture = dict(driver="ff", port="Q", event="posedge clk", endpoints=[ep])
        launch = dict(driver="mul", port="P0", event="posedge clk", endpoints=[dict(ep, cell="ff", port="D")])
        self.assertEqual(replay.coverage(cells, [capture, launch]), (1, 1))
        for nets in ([capture], [launch], [dict(capture, endpoints=[dict(ep, port="B0")]), launch]):
            with self.assertRaises(ValueError):
                replay.coverage(cells, nets)
