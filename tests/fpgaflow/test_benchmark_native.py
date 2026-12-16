"""Check comparisons against independent native builds and simulated gate models."""
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests" / "nextpnr"))
import compare_routes as route_bench
from benchmark_native import (bitwise_testbench, canonical_wires, check_compact_json, check_synthesis_export, compare_expansion, compare_gate_models, compare_profiles,
                              compare_route_quality, compare_routed_json, compare_routes, simulation_counts, suite_summary,
                              verify_existing_export)


class ExportTests(unittest.TestCase):
    def test_compact_bundle_checks_synthesis_and_every_successful_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            report = {"bitstream": str(work / "design.bit"), "selected_seed": 2,
                      "seeds": [{"seed": 1, "rc": "0"}, {"seed": 2, "rc": "0"}, {"seed": 3, "rc": "1"}]}
            first = b'{"modules":{"first":{}}}'
            second = b'{"modules":{"second":{}}}'
            for name, data in [("synth.json", first), ("s1_post.json", first),
                               ("s2_post.json", second), ("post_pnr.json", second)]:
                (work / name).write_bytes(data + b"\r\n")
            self.assertEqual(check_compact_json(report), len(first) + len(second) + 4)
            for name in ("synth.json", "s1_post.json", "s2_post.json", "post_pnr.json"):
                path = work / name
                saved = path.read_bytes()
                path.write_text(json.dumps(json.loads(saved), indent=2))
                with self.assertRaisesRegex(RuntimeError, name):
                    check_compact_json(report)
                path.unlink()
                with self.assertRaisesRegex(RuntimeError, name):
                    check_compact_json(report)
                path.write_bytes(saved)
            (work / "post_pnr.json").write_bytes(first)
            with self.assertRaisesRegex(RuntimeError, "seed 2"):
                check_compact_json(report)
            report["selected_seed"] = 3
            with self.assertRaisesRegex(RuntimeError, "seed 3"):
                check_compact_json(report)

    def test_overwrite_requires_a_new_run_and_current_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh, work, dest = (Path(tmp) / name for name in ("fresh", "run", "export"))
            for folder in (fresh, work, dest):
                folder.mkdir()
                (folder / "flow.json").write_bytes(b"report")
                (folder / "design.bin").write_bytes(b"bits")
            (fresh / "build.log").touch()
            hit = {"bitstream": str(work / "design.bin")}
            self.assertEqual(verify_existing_export(dest, fresh, hit, fresh), work)
            with self.assertRaisesRegex(RuntimeError, "stale"):
                verify_existing_export(dest, fresh, hit, work)
            (dest / "design.bin").write_bytes(b"edit")
            with self.assertRaisesRegex(RuntimeError, "design.bin"):
                verify_existing_export(dest, fresh, hit, fresh)
            (dest / "design.bin").unlink()
            with self.assertRaisesRegex(RuntimeError, "design.bin"):
                verify_existing_export(dest, fresh, hit, fresh)


class SuiteSummaryTests(unittest.TestCase):
    def test_totals_use_the_same_designs_and_distinguish_timers(self):
        rows = [
            dict(fresh_s=10, median_repeat_s=2, engine_fresh_s=9, engine_median_repeat_s=1),
            dict(fresh_s=2, median_repeat_s=1, engine_fresh_s=1, engine_median_repeat_s=0.25),
        ]
        self.assertEqual(list(suite_summary(rows)), [
            "CLI  2 designs  12.000s fresh  3.000s unchanged  4.00x",
            "Engine  2 designs  10.000s fresh  1.250s unchanged  8.00x",
        ])
        del rows[1]["engine_fresh_s"]
        self.assertEqual(len(list(suite_summary(rows))), 1)

    def test_first_overwrite_and_later_medians_cover_the_same_projects(self):
        rows = [
            dict(same_output=True, fresh_s=10, median_repeat_s=3, repeat_s=[5, 4, 2, 1],
                 engine_fresh_s=9, engine_median_repeat_s=2, engine_repeat_s=[3, 3, 1, 1]),
            dict(same_output=True, fresh_s=6, median_repeat_s=1, repeat_s=[2, 1, 1, 1],
                 engine_fresh_s=5, engine_median_repeat_s=0.5, engine_repeat_s=[1, 0.5, 0.5, 0.25]),
        ]
        self.assertEqual(list(suite_summary(rows)), [
            "CLI  2 designs  16.000s fresh  4.000s unchanged  4.00x",
            "CLI  2 designs  7.000s first repeat  3.000s later repeats (sum of medians)",
            "Engine  2 designs  14.000s fresh  2.500s unchanged  5.60x",
            "Engine  2 designs  4.000s first repeat  1.500s later repeats (sum of medians)",
        ])
        rows[1]["repeat_s"] = [2]
        self.assertEqual(len(list(suite_summary(rows))), 3)
        rows[0]["same_output"] = False
        self.assertEqual(len(list(suite_summary(rows))), 2)

    def test_zero_and_missing_intervals_are_not_speedups(self):
        self.assertEqual(list(suite_summary([])), [])
        result = list(suite_summary([dict(fresh_s=1, median_repeat_s=0)]))
        self.assertEqual(len(result), 1)
        self.assertIn("below timer resolution", result[0])


TB = """module __check_tb;
  wire [0:0] __rtl_y, __gate_y;
  m u_rtl (.y(__rtl_y));
  __gate_m u_gate (.y(__gate_y));
  integer __cyc, __b, __errs, __compared, __unknown;
  initial begin
    __errs=0; __compared=0; __unknown=0;
    for (__cyc = 0; __cyc < 4; __cyc=__cyc+1) begin
      #1;
      if (__cyc >= 26) begin
        for (__b=0; __b < 1; __b=__b+1) begin
          if (__rtl_y[__b] === 1'bx || __rtl_y[__b] === 1'bz) __unknown=__unknown+1;
          else begin
            __compared=__compared+1;
            if (__rtl_y[__b] !== __gate_y[__b]) __errs=__errs+1;
          end
        end
      end
    end
    $display("CHECK RESULT cycles=4 compared=%0d unknown=%0d mismatches=%0d",__compared,__unknown,__errs);
  end
endmodule
"""


class RouteQualityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = (Path(tmp.name) / v for v in ("before", "after"))
        for work in (self.old, self.new):
            work.mkdir()
            (work / "synth.json").write_bytes(b"same synthesized design")
            (work / "pins.lpf").write_bytes(b"same pins")
            (work / "check_tb.v").write_text(TB)
            (work / "check.log").write_bytes(b"CHECK RESULT cycles=40 compared=12 unknown=2 mismatches=0\n")
        self.before = dict(
            device="test", part="test1", package="pkg", utilization=[], bitstream=str(self.old / "design.bit"),
            timing=dict(targets={"clock": 50}, fmax=80, state="met", source="nextpnr"),
            verdict="Verified", check=dict(state="pass"), formal=dict(state="pass"), selected_seed=1,
            seeds=[dict(seed=1, rc="0", mhz=80, routing="a"), dict(seed=2, rc="0", mhz=75, routing="b")])
        self.after = deepcopy(self.before)
        self.after.update(selected_seed=2, bitstream=str(self.new / "design.bit"))
        self.after["seeds"][1]["mhz"] = self.after["timing"]["fmax"] = 85

    def test_changed_winner_requires_same_budget_and_checks(self):
        self.assertEqual(compare_route_quality(self.before, self.after, "test"), (80, 85))
        for edit in (
                lambda r: r["formal"].update(state="skipped"),
                lambda r: r["check"].update(state="failed"),
                lambda r: r.update(selected_seed=1),
                lambda r: r["timing"].update(fmax=86),
                lambda r: r["timing"].update(targets={"clock": 40}),
                lambda r: r["seeds"][0].update(rc="1"),
                lambda r: r["seeds"][0].update(mhz=float("nan")),
                lambda r: r["seeds"][0].update(routing="other"),
                lambda r: r["seeds"].append(dict(seed=3, rc="0", mhz=80, routing="a"))):
            changed = deepcopy(self.after)
            edit(changed)
            with self.assertRaises(RuntimeError):
                compare_route_quality(self.before, changed, "test")
        with self.assertRaisesRegex(RuntimeError, "Clock regression"):
            compare_route_quality(self.after, self.before, "test")

    def test_profile_comparison_is_explicit_and_preserves_unchanged_trials(self):
        self.after["seeds"][1]["routing"] = "new timing weight"
        with self.assertRaisesRegex(RuntimeError, "settings changed"):
            compare_route_quality(self.before, self.after, "test")
        for work in (self.old, self.new):
            (work / "s1_post.json").write_text('{"modules":{}}')
            (work / "s1.config").write_bytes(b"same configuration")
        with patch("benchmark_native._replay_gate_models", return_value=40) as replay:
            self.assertEqual(compare_profiles(self.new, self.before, self.after, "test"), ([2], 40))
            replay.assert_called_once_with(self.new, self.before, self.after)
        for edit, message in (
                (lambda r: r["seeds"][0].update(mhz=81), "Clock changed"),
                (lambda r: r["seeds"][0].update(routing=""), "Missing profile"),
                (lambda r: r["seeds"].append(dict(seed=3, rc="0", mhz=75, routing="extra")), "Seed count"),
                (lambda r: r["formal"].update(state="skipped"), "Unverified")):
            changed = deepcopy(self.after)
            edit(changed)
            with self.assertRaisesRegex(RuntimeError, message):
                compare_profiles(self.new, self.before, changed, "test")
        with self.assertRaisesRegex(RuntimeError, "Clock regression"):
            compare_profiles(self.new, self.after, self.before, "test")
        (self.new / "s1.config").write_bytes(b"different configuration")
        with self.assertRaisesRegex(RuntimeError, "changed configuration"):
            compare_profiles(self.new, self.before, self.after, "test")

    def test_existing_miss_needs_explicit_mode_and_cannot_get_worse(self):
        for report in (self.before, self.after):
            report["timing"].update(targets={"clock": 100}, state="missed")
            report["verdict"] = "Failed"
        with self.assertRaisesRegex(RuntimeError, "Unverified"):
            compare_route_quality(self.before, self.after, "missed")
        self.assertEqual(compare_route_quality(self.before, self.after, "missed", allow_existing_miss=True),
                         (80, 85))
        with self.assertRaisesRegex(RuntimeError, "Clock regression"):
            compare_route_quality(self.after, self.before, "missed", allow_existing_miss=True)
        for key in ("check", "formal"):
            broken = deepcopy(self.after)
            broken[key]["state"] = "fail"
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "Unverified"):
                compare_route_quality(self.before, broken, "missed", allow_existing_miss=True)
        for report in (self.before, self.after):
            report["timing"]["targets"] = {"clock": 83}
        self.after["timing"]["state"] = "met"
        self.after["verdict"] = "Verified"
        self.assertEqual(compare_route_quality(self.before, self.after, "recovered", allow_existing_miss=True),
                         (80, 85))
        with self.assertRaisesRegex(RuntimeError, "Unverified"):
            compare_route_quality(self.after, self.before, "new miss", allow_existing_miss=True)

    def test_altered_constraints_or_fewer_compared_bits_fail(self):
        for filename, data in (("synth.json", b"other"), ("pins.lpf", b"other"),
                               ("check_tb.v", b"other"),
                               ("check.log", b"CHECK RESULT cycles=40 compared=11 unknown=3 mismatches=0\n")):
            path = self.new / filename
            original = path.read_bytes()
            path.write_bytes(data)
            with self.subTest(filename=filename), self.assertRaises(RuntimeError):
                compare_route_quality(self.before, self.after, "test")
            path.write_bytes(original)


class NetlistComparisonTests(unittest.TestCase):
    def test_only_unused_black_boxes_may_disappear(self):
        top = {"attributes": {"top": "1"}, "cells": {"instance": {"type": "child"}}}
        child = {"cells": {"instance": {"type": "used"}}}
        box = {"attributes": {"blackbox": "0001"}, "cells": {}}
        full = {"modules": {"top": top, "child": child, "used": box, "unused": box}}
        trimmed = deepcopy(full)
        del trimmed["modules"]["unused"]
        self.assertEqual(check_synthesis_export(full, trimmed), 1)
        for module in ("used", "top", "child"):
            bad = deepcopy(trimmed)
            del bad["modules"][module]
            with self.subTest(module=module), self.assertRaises(RuntimeError):
                check_synthesis_export(full, bad)
        trimmed["modules"]["used"]["attributes"]["blackbox"] = "0"
        with self.assertRaisesRegex(RuntimeError, "Changed synthesis"):
            check_synthesis_export(full, trimmed)

    def test_build_relative_constraint_paths_require_identical_content(self):
        def netlist(work, data):
            pins = work / "pins.pcf"
            pins.write_bytes(data)
            top = dict(settings={"input/pcf": str(pins)}, ports={}, netnames={}, cells={})
            return canonical_wires({"modules": {"top": top}}, work)

        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            reference = netlist(Path(first), b"set_io clk 1")
            self.assertEqual(reference, netlist(Path(second), b"set_io clk 1"))
            self.assertNotEqual(reference, netlist(Path(second), b"set_io clk 2"))

    def test_wire_numbers_may_change_but_connections_must_match(self):
        def circuit(a, b, c):
            return {"modules": {"top": {
                "ports": {"in": {"bits": [a, b]}},
                "netnames": {"n": {"bits": [c]}},
                "cells": {"g": {"connections": {"A": [a], "B": [b, "1"], "Z": [c]}}},
            }}}

        first = canonical_wires(circuit(22, 26, 40))
        self.assertEqual(first, canonical_wires(circuit(12, 4, 17)))
        self.assertNotEqual(first, canonical_wires(circuit(12, 12, 17)))
        for changes in ({"Z": [4]}, {"B": [4, "0"]}, {"A": [4], "B": [12, "1"]}):
            changed = circuit(12, 4, 17)
            changed["modules"]["top"]["cells"]["g"]["connections"].update(changes)
            with self.subTest(changes=changes):
                self.assertNotEqual(first, canonical_wires(changed))


class RoutedJsonTests(unittest.TestCase):
    def test_only_private_route_strings_can_be_cleared(self):
        with tempfile.TemporaryDirectory() as scratch:
            old, new = (Path(scratch) / name for name in ("old", "new"))
            old.mkdir()
            new.mkdir()
            wire = {"bits": [2, 3], "attributes": {"ROUTING": "X1/Y1;wire;pip", "init": "01"}}
            design = {"modules": {"top": {"netnames": {"data": wire}, "ports": {}, "cells": {}}}}
            original = json.dumps(design)
            wire["attributes"]["ROUTING"] = ""
            for file in ("s1_post.json", "post_pnr.json", "post_route.json"):
                (old / file).write_text(original)
                (new / file).write_text(json.dumps(design))
                with self.assertRaisesRegex(RuntimeError, file):
                    compare_routed_json(old, new, file, "trial")
                if file != "post_route.json":
                    with self.assertRaisesRegex(RuntimeError, file):
                        compare_routed_json(old, new, file, "trial", compact_verification=True)
            compare_routed_json(old, new, "post_route.json", "trial", compact_verification=True)
            for attrs in ({"init": "01"}, {"ROUTING": "unexpected", "init": "01"}, {"ROUTING": "", "init": "11"}):
                wire["attributes"] = attrs
                (new / "post_route.json").write_text(json.dumps(design))
                with self.subTest(attrs=attrs), self.assertRaisesRegex(RuntimeError, "post_route"):
                    compare_routed_json(old, new, "post_route.json", "trial", compact_verification=True)

    def test_seed_compaction_preserves_connections_and_properties(self):
        with tempfile.TemporaryDirectory() as scratch:
            old, new = (Path(scratch) / name for name in ("old", "new"))
            old.mkdir()
            new.mkdir()
            seed = "s3_post.json"
            module = dict(ports={"bus": {"bits": [3, 7], "offset": 2}}, netnames={},
                          cells={"u": {"connections": {"I": [3, "0", 7]},
                                       "attributes": {"src": "a  b.sv"}}})
            design = {"modules": {"top": module}}
            (old / seed).write_text(json.dumps(design, indent=4))
            with self.assertRaisesRegex(RuntimeError, "Missing s3_post"):
                compare_routed_json(old, new, seed, "trial")
            (new / seed).write_text(json.dumps(design, separators=(",", ":")))
            sizes = compare_routed_json(old, new, seed, "trial")
            self.assertLess(sizes["after"], sizes["before"])
            for key, changed in (("connections", {"I": [3, "1", 7]}),
                                 ("attributes", {"src": "a b.sv"})):
                other = deepcopy(design)
                other["modules"]["top"]["cells"]["u"][key] = changed
                (new / seed).write_text(json.dumps(other))
                with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "s3_post"):
                    compare_routed_json(old, new, seed, "trial")


class RouteComparisonTests(unittest.TestCase):
    def setUp(self):
        self.build = dict(device="hx1k", part="ice40", package="tq144", sha256="old",
                          timing={"fmax": 123.45}, utilization={"logic": 80},
                          check={"state": "pass"}, formal={"state": "pass"}, verdict="Verified",
                          seeds=[dict(seed=1, mhz=123.45, routing="standard", seconds=2.5)])

    def test_heap_times_are_optional_and_sum_actual_seed_logs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            run = root / "run"
            run.mkdir()
            report = dict(self.build, bitstream=str(run / "design.bin"),
                          seeds=[dict(seed=n, rc="0") for n in (2, 5)])
            common = "Info: SA placement time 0.25s\nInfo: Router1 time 0.50s\n"
            heap = "Info: HeAP Placer Time: 0.75s\nInfo:   of which solving equations: 0.25s\n"
            (run / "s2.log").write_text(common + heap, encoding="utf-8")
            (run / "s5.log").write_text(common, encoding="utf-8")
            self.assertEqual(route_bench.phase_times(report, root), [0.5, 1.0])
            with self.assertRaisesRegex(RuntimeError, "HeAP Placer Time.*s5.log"):
                route_bench.phase_times(report, root, heap_times=True)
            (run / "s5.log").write_text(common + heap + heap, encoding="utf-8")
            self.assertEqual(route_bench.phase_times(report, root, heap_times=True), [0.5, 1.0, 2.25, 0.75])

    def test_router_repeats_time_only_verified_restores(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            builds = [dict(self.build, bitstream=str(root / str(n) / "design.bin"), selected_seed=1)
                      for n in range(4)]
            with patch.object(route_bench, "measure", side_effect=list(zip([6, 1, 3, 2], builds))) as run, \
                    patch.object(route_bench, "phase_times", return_value=[4, 5]) as phases:
                report, times = route_bench.measure_variant(
                    "cli", Path("acc"), root / "out", {}, "high", False, 3)
            self.assertIs(report, builds[0])
            self.assertEqual(times, [6, 4, 5, 2])
            self.assertEqual([call.args[3] for call in run.call_args_list], ["fresh", "repeat", "repeat", "repeat"])
            self.assertTrue(all(call.args[5] == ("--effort", "high") for call in run.call_args_list))
            phases.assert_called_once_with(builds[0], root, heap_times=False)

    def test_router_repeats_reject_stale_or_changed_reports(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fresh, hit, other = [dict(self.build, bitstream=str(root / str(n) / "design.bin"), selected_seed=1)
                                 for n in range(3)]
            for bad, reason in [(fresh, "isolated"), (hit, "isolated"),
                                (dict(other, bitstream=str(root.parent / "outside" / "design.bin")), "isolated"),
                                (dict(other, selected_seed=2), "selected_seed"),
                                (dict(other, sha256="changed"), "sha256")]:
                with self.subTest(reason=reason), patch.object(route_bench, "phase_times", return_value=[4, 5]), \
                        patch.object(route_bench, "measure", side_effect=[(6, fresh), (1, hit), (2, bad)]), \
                        self.assertRaisesRegex(RuntimeError, reason):
                    route_bench.measure_variant("cli", Path("acc"), root / "out", {}, "default", False, 2)

    def test_ignore_only_seed_duration(self):
        other = deepcopy(self.build)
        other["seeds"][0]["seconds"] = 0.75
        compare_routes(self.build, other, "acc")
        for key, value in (("mhz", 120), ("routing", "refine"), ("seed", 2)):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "Seed results"):
                changed = deepcopy(other)
                changed["seeds"][0][key] = value
                compare_routes(self.build, changed, "acc")

    def test_simulation_counts_include_unknowns_and_optional_second_run(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            line = b"CHECK RESULT cycles=2000 compared=12566 unknown=3226 mismatches=0"
            (root / "check.log").write_bytes(line + b"\r\nextra log line")
            self.assertEqual(simulation_counts(root), {"check.log": line})
            second = b"CHECK RESULT cycles=2000 compared=15792 unknown=0 mismatches=0"
            (root / "check_stable.log").write_bytes(second)
            self.assertEqual(simulation_counts(root), {"check.log": line, "check_stable.log": second})
            for invalid in [b"", line + b"\n" + line, line.replace(b"mismatches=0", b"mismatches=1")]:
                (root / "check.log").write_bytes(invalid)
                with self.assertRaisesRegex(RuntimeError, "successful comparison"):
                    simulation_counts(root)

    def test_gate_replay_only_removes_the_exact_known_bus_check(self):
        decl = "  wire [7:0] __rtl_bus, __gate_bus;\n"
        prefix = "        if (__rtl_bus == __gate_bus) __compared = __compared + 8;\n        else\n"
        loop = ("        for (__b = 0; __b < 8; __b = __b + 1) begin\n"
                "          if (__rtl_bus[__b] === 1'bx || __rtl_bus[__b] === 1'bz) __unknown = __unknown + 1;\n")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tb = root / "check_tb.v"
            tb.write_text(decl + prefix + loop)
            self.assertEqual(bitwise_testbench(root), decl + loop)
            for changed in (prefix.replace("==", "==="), prefix.replace("+ 8", "+ 7"),
                            prefix.replace("__gate_bus", "__gate_other")):
                tb.write_text(decl + changed + loop)
                self.assertNotEqual(bitwise_testbench(root), decl + loop)
            tb.write_text(decl + prefix + loop.replace("< 8", "< 7"))
            self.assertNotEqual(bitwise_testbench(root), decl + loop)

    def test_only_correct_read_only_replay_notice_is_normalized(self):
        reference = TB.replace("__cyc >= 26", "__cyc >= 0")
        notice = ("  initial begin\n"
                  "    wait (__unknown >= 1 && __compared > 0 && __errs == 0);\n"
                  '    $display("FPGAFLOW CHECK: configuration replay needed");\n'
                  "    $fflush();\n  end\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "check_tb.v"
            path.write_text(notice + reference)
            self.assertEqual(bitwise_testbench(root), reference)
            for changed in (notice.replace(">= 1", ">= 2"), notice.replace("$fflush();", "__errs = 0;")):
                path.write_text(changed + reference)
                self.assertNotEqual(bitwise_testbench(root), reference)

    def test_expansion_checks_both_retained_and_new_work(self):
        with tempfile.TemporaryDirectory() as temp:
            old, new, control = (Path(temp) / name for name in ("fast", "expanded", "normal"))
            for work in (old, new, control):
                work.mkdir()
                (work / "pins.pcf").write_bytes(b"pins")
                for filename in ("post_pnr.v", "check_tb.v"):
                    (work / filename).write_bytes(b"output")

            def netlist(work):
                mod = dict(ports={}, netnames={}, cells={}, settings={"input/pcf": str(work / "pins.pcf")})
                return json.dumps({"modules": {"top": mod}}).encode()

            for name in ("post_pnr.json", "post_route.json"):
                for work in (old, new, control):
                    (work / name).write_bytes(netlist(old if work == new else work))
            for seed, source in [(1, old), (2, new)]:
                for work in (source, control):
                    (work / f"s{seed}_post.json").write_bytes(netlist(work))
            fast = {**self.build, "bitstream": str(old / "design.bin"), "selected_seed": 1}
            full = deepcopy(fast)
            full["bitstream"] = str(control / "design.bin")
            full["seeds"].append({**full["seeds"][0], "seed": 2})
            expanded = dict(full, bitstream=str(new / "design.bin"), reused_seeds=[1],
                            verification_reused=True)
            compare_expansion(fast, expanded, full, "design")
            with self.assertRaisesRegex(RuntimeError, "Incorrect seed"):
                compare_expansion(fast, dict(expanded, verification_reused=False), full, "design")
            (new / "s1_post.json").write_bytes(netlist(new))
            with self.assertRaisesRegex(RuntimeError, "Unexpected routing work"):
                compare_expansion(fast, expanded, full, "design")
            (new / "s1_post.json").unlink()
            (new / "post_route.json").write_bytes(netlist(new))
            with self.assertRaisesRegex(RuntimeError, "Restored post_route"):
                compare_expansion(fast, expanded, full, "design")

    def test_selected_route_must_match_even_when_clocks_tie(self):
        first = {**self.build, "selected_seed": 1}
        first["seeds"].append({**first["seeds"][0], "seed": 2})
        with self.assertRaisesRegex(RuntimeError, "selected_seed"):
            compare_routes(first, {**first, "selected_seed": 2}, "acc")

    def test_bitstream_and_checks_must_match(self):
        for key in ("sha256", "check", "formal", "timing", "verdict", "utilization"):
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, key):
                compare_routes(self.build, {**self.build, key: None}, "acc")


class GateComparisonTests(unittest.TestCase):
    def setUp(self):
        tools = Path(os.environ.get("FPGAFLOW_TOOLCHAIN", ROOT / "toolchain")) / "bin"
        path = os.pathsep.join((str(tools.resolve()), os.environ.get("PATH", "")))
        if not all(shutil.which(exe, path=path) for exe in ("iverilog", "vvp")):
            self.skipTest("requires Icarus")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def model(self, name, bit):
        directory = self.folder / name
        directory.mkdir()
        (directory / "gate_check.v").write_text(
            f"module __gate_m(output y); assign y=1'b{bit}; endmodule\n")
        (directory / "check_tb.v").write_text(TB)
        return dict(verdict="Verified", bitstream=str(directory / "design.bit"), sha256="same")

    def test_gate_replay_loads_matching_ram_and_mac_models(self):
        old, new = self.model("old", "x"), self.model("new", "x")
        for lab in ("old", "new"):
            root = self.folder / lab
            (root / ".ice40_models").mkdir()
            (root / ".ice40_models" / "SB_MAC16.v").write_text(
                "module SB_MAC16(output o); assign o = 1'b1; endmodule\n")
            (root / "nexus_ebr.v").write_text(
                "module NX_EBR(input d, output q); assign q = d; endmodule\n")
            (root / "gate_check.v").write_text(
                "module __gate_m(output y); wire d; SB_MAC16 mac(d); NX_EBR mem(d,y); endmodule\n")
        self.assertEqual(compare_gate_models(self.folder, old, new), 4)

    def test_gate_replay_rejects_different_memory_libraries(self):
        old, new = self.model("old", "x"), self.model("new", "x")
        for lab in ("old", "new"):
            (self.folder / lab / "nexus_ebr.v").write_text(f"// {lab}\n")
        with self.assertRaisesRegex(RuntimeError, "Different primitive libraries for nexus_ebr"):
            compare_gate_models(self.folder, old, new)

    def test_equal_unknowns_count_during_warmup(self):
        count = compare_gate_models(self.folder, self.model("old", "x"), self.model("new", "x"))
        self.assertEqual(count, 4)

    def test_floating_pin_differs_from_unknown(self):
        with self.assertRaisesRegex(RuntimeError, "Gate comparison failed"):
            compare_gate_models(self.folder, self.model("old", "x"), self.model("new", "z"))
        log = (self.folder / "gate-comparison" / "random.log").read_text()
        self.assertIn("compared=4 unknown=0 mismatches=4", log)


if __name__ == "__main__":
    unittest.main()
