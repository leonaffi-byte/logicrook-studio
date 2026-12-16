"""Synthetic reports only. External control reports are not redistributed."""
import csv
import hashlib
import lzma
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
import check_gowin_timing_probe as probe
import compare_gowin_report as report

PART = "GW1NZ-ZV1FN32I2"
DIE = "GW1NZ-1"


def table(*rows):
    return "<table>" + "".join(
        "<tr>" + "".join(f"<td>{field}</td>" for field in row) + "</tr>"
        for row in rows
    ) + "</table>"


def fixture():
    def cell(kind, rf, pin, delay):
        return ["0", delay, kind, rf, "1", "R2C3[0][A]", pin]

    result = table(["Version", "Test"], ["Part Number", PART], ["Device", DIE])
    for section, q, lut, constraint, kind in [
        ("Setup", "0.500", "0.320", "-0.030", "tSu"),
        ("Hold", "0.250", "0.190", "0.010", "tHld"),
    ]:
        result += f"<h3>{section} Analysis Report</h3>"
        result += "<p><b>Data Arrival Path:</b></p>" + table(
            report.HEADER, cell("tNET", "RR", "a/CLK", "99"), cell("tC2Q", "RF", "a/Q", q),
            cell("tNET", "FF", "b/I0", "97"), cell("tINS", "FR", "b/F", lut),
            cell("tNET", "RR", "d/D", "42"))
        result += "<p>Data Required Path:</p>" + table(
            report.HEADER, cell("tNET", "RR", "d/CLK", "3"), cell(kind, "", "d", constraint))
    return result.encode()


def model():
    fan = {"FFan": 0.02, "QFan": 0.05, "X0Fan": 0.10, "X1Fan": 0.30, "X2Fan": 0.20}
    return {"wire": {"X0": [0.2] * 4, "FX1": [0.2, 0.1, 0.4, 0.3], "X2": [0.5] * 4, "ISB": [0] * 4},
            "fanout": {**{k: [v] * 4 for k, v in fan.items()}, **{k + "Num": 10 for k in fan}},
            "dff": {"clk_qpos": [0.2, 0.25, 0.4, 0.5],
                    "di_clksetpos": [0, 0, 0.03, 0.03], "di_clkholdpos": [0.01] * 4},
            "lut": {k + "_f": [0.19, 0.21, 0.32, 0.34] for k in "abcd"}}


class ReportTests(unittest.TestCase):
    def run_report(self, raw, models, part=PART):
        import msgpack
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = {"packages": {PART: ["QFN32", DIE, "I2"]}, "timing": models}
            packed = lzma.compress(msgpack.packb(data))
            (folder / (DIE + ".msgpack.xz")).write_bytes(packed)
            with patch.dict(report.DIGESTS, {DIE: hashlib.sha256(packed).hexdigest()}):
                return report.diagnose(raw, part, folder)

    def test_distinct_cells_ignore_nets_and_other_analysis(self):
        raw = fixture()
        extra = raw[raw.index(b"<h3>"):].replace(b"Setup Analysis", b"Recovery Analysis")
        extra = extra.split(b"<h3>Hold")[0].replace(b"0.500", b"123")
        result = self.run_report(raw + extra, {"test": model()})
        self.assertEqual(result["diagnostic"], "unique cell match")
        self.assertEqual(result["distinct_samples"], 6)
        self.assertFalse(result["named_table"])
        self.assertNotIn("fmax", result)
        self.assertEqual(result["comparisons"][0]["scale"], 1.0)
        self.assertEqual(result["comparisons"][0]["matches"], 6)

    def test_ambiguous_wrong_and_incomplete_evidence(self):
        raw = fixture()
        for source, models in [
            (raw, {"x": model(), "y": model()}),
            (raw.replace(b"0.500", b"0.503"), {"x": model()}),
            (raw.split(b"<h3>Hold")[0], {"x": model()}),
        ]:
            self.assertEqual(self.run_report(source, models)["diagnostic"], "inconclusive")
        with self.assertRaises(ValueError):
            self.run_report(raw, {"x": model()}, PART[:-1] + "3")
        for broken in (raw + raw, raw[:-12], raw.replace(b"0.500", b"nan"),
                       raw.replace(b"DELAY", b"UNITS"), raw.replace(b"GW1NZ-1", b"GW2A-18")):
            with self.assertRaises(ValueError):
                self.run_report(broken, {"x": model()})

    def test_short_routes_do_not_assign_a_grade(self):
        data = self.run_report(fixture(), {"sample": model()})
        wires = data["comparisons"][0]["short_routes"]
        self.assertEqual(data["diagnostic"], "unique cell match")
        self.assertEqual((wires["compatible"], wires["unexplained"]), (0, 2))
        self.assertNotIn("fmax", data)
        for x in wires["samples"]:
            self.assertEqual(x["driver"], "Q")
            self.assertEqual(x["edge"], "F")
            self.assertEqual(x["compatible"], [])
            self.assertEqual(x["predicted_ps"], {"direct": 5, "X0": 215})
        # Change only the interconnect, keeping the exact same logic samples.
        data = self.run_report(fixture().replace(b">97<", b">0.215<"), {"sample": model()})
        wires = data["comparisons"][0]["short_routes"]
        self.assertEqual(data["diagnostic"], "unique cell match")
        self.assertEqual((wires["compatible"], wires["unexplained"]), (2, 0))
        self.assertTrue(all(s["compatible"] == ["X0"] for s in wires["samples"]))
        with self.assertRaises(ValueError):
            self.run_report(fixture().replace(b">97<", b">nan<"), {"sample": model()})

    def test_single_sink_setup_hold_and_edge_selection(self):
        def sample(loc, edge="RR", fanout="1", pin="sum/I2", delay="0.432"):
            return ("setup", "arrival", [
                ["0", "0", "tINS", "FR", fanout, "R2C3[0][A]", "lut/F"],
                ["0", delay, "tNET", edge, "1", loc, pin],
            ])
        x = sample("R3C3[0][A]")
        y = sample("R2C5[2][B]", delay="0.522")
        observations = report.wire_samples([x, x, y, sample("R2C4[1][B]"), sample("R3C4[1][A]"),
                                             sample("R2C6[1][B]"), sample("R2C4[0][A]", fanout="2"),
                                             sample("R2C3[0][A]", edge="FF"), sample("IOT10[A]"),
                                             sample("R2C3[0][A]", pin="ff/D"), ("setup", "required", x[2])])
        self.assertEqual(len(observations), 2)
        results = report.compare_wires(observations, model(), 1)
        self.assertEqual([r["compatible"] for r in results["samples"]], [["X1"], ["X2"]])
        self.assertEqual(report.compare_wires(observations, model(), 1.1)["compatible"], 0)
        for section, edge, ps in (("setup", "R", 432), ("setup", "F", 332),
                                  ("hold", "R", 232), ("hold", "F", 132)):
            self.assertAlmostEqual(report.wire_delays(model(), section, "F", 1, edge)["X1"], ps / 1000)

    def test_probe_comparisons_preserve_untimed_results(self):
        with (ROOT / "results/gowin/timing_probe.csv").open(encoding="utf8") as file:
            untimed = {row["part"]: row for row in csv.DictReader(file) if row["build"] == "untimed"}
        with (ROOT / "results/gowin/timing_probe_models.csv").open(encoding="utf8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 36)
        self.assertEqual(set(untimed), {r["part"] for r in rows})
        for part, original in untimed.items():
            self.assertEqual((original["timing"], original["mhz"]), ("not run", ""))
            models = [r for r in rows if r["part"] == part]
            self.assertEqual([r["model"] for r in models], probe.MODELS[original["device"]])
            expected = {"I2": {"10": "I2 typical"}, "I3": {"8": "I3 slow", "11": "I3 typical"},
                        "ES": {"C7/I6": "ES alias"}}
            self.assertEqual({r["model"]: r["hypothesis"] for r in models if r["hypothesis"]},
                             expected[part[-2:]])
            for r in models:
                self.assertEqual((r["status"], r["objective"]), ("unverified", "fast-build"))
                self.assertEqual(r["image_sha256"], original["image_sha256"])
                self.assertNotIn("fmax", r)
                for col in ("model_mhz", "path_ns", "cells_ns", "routing_ns"):
                    self.assertTrue(0 < float(r[col]) < float("inf"))
                self.assertAlmostEqual(1000 / float(r["path_ns"]), float(r["model_mhz"]), delta=0.01)

    def test_probe_margins_match_same_model_and_report(self):
        folder = ROOT / "results/gowin"
        with (folder / "timing_probe_models.csv").open(encoding="utf8") as file:
            models = {(r["part"], r["model"]): r for r in csv.DictReader(file)}
        with (folder / "timing_probe_margins.csv").open(encoding="utf8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 36)
        for row in rows:
            model = models.pop((row["part"], row["model"]))
            self.assertEqual(row["status"], "unverified")
            self.assertEqual(row["image_sha256"], model["image_sha256"])
            delay = float(row["full_cycle_ns"])
            self.assertAlmostEqual(delay, 1000 / float(model["model_mhz"]), delta=0.00001)
            self.assertAlmostEqual(delay, float(model["path_ns"]), delta=0.00001)
            self.assertAlmostEqual(float(row["setup_slack_ns"]), 1000 / float(row["target_mhz"]) - delay)
            self.assertTrue(row["hold_endpoint"].endswith(".D"))
            self.assertTrue(math.isfinite(float(row["hold_slack_ns"])))
        self.assertFalse(models)

    def test_margin_check_rejects_wrong_pin_or_cli_values(self):
        design = {"cells": {"ff": {"connections": {"D": [4]}}}}
        model = dict(model="8", model_mhz=25, path_ns=40,
                     checks=dict(full_cycle_ns=40, hold_slack_ns=-0.125, hold_endpoint="ff.D"))
        text = "  8   -20.000   -0.125   ff.D"
        probe.check_margins(model, design, text, 50)
        for wrong in [text.replace("-0.125", "+0.125"), text.replace("-20", "-10")]:
            with self.assertRaises(ValueError):
                probe.check_margins(model, design, wrong, 50)
        model["checks"]["hold_endpoint"] = "ff.S"
        with self.assertRaises(ValueError):
            probe.check_margins(model, design, text.replace(".D", ".S"), 50)

    def test_probe_path_summaries_identify_the_same_image_and_model(self):
        folder = ROOT / "results/gowin"
        with (folder / "timing_probe_models.csv").open(encoding="utf8") as file:
            models = {(r["part"], r["model"]): r for r in csv.DictReader(file)}
        with (folder / "timing_probe_paths.csv").open(encoding="utf8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 36)
        self.assertEqual(set(models), {(r["part"], r["model"]) for r in rows})
        for r in rows:
            model = models[r["part"], r["model"]]
            self.assertEqual((r["status"], r["image_sha256"]), ("unverified", model["image_sha256"]))
            self.assertGreater(int(r["steps"]), 1)
            self.assertTrue(r["source"] and r["destination"] and r["clock"])
            self.assertTrue(0 < float(r["delay_ns"]) <= float(model["path_ns"]))
            if r["kind"] == "routing":
                self.assertTrue(r["net"])

    def test_probe_checks_each_routing_endpoint(self):
        design = {"cells": {"a": {"connections": {"Q": [4]}}, "b": {"connections": {"D": [4]}}},
                  "netnames": {"clk": {"bits": [3]}, "data": {"bits": [4]}}}
        step = {"kind": "routing", "from": "a.Q", "to": "b.D", "net": "data"}
        probe.check_path_connections(dict(clock="clk", steps=[step]), design)
        for field, value in (("net", "clk"), ("net", "missing"), ("to", "b.Q"), ("from", "z.Q")):
            with self.assertRaises(ValueError):
                probe.check_path_connections(dict(clock="clk", steps=[{**step, field: value}]), design)

    def test_path_summary_rejects_inconsistent_steps(self):
        model = dict(model="8", path_ns=3, cells_ns=1, routing_ns=2)
        row = dict(part=PART, image_sha256="test")
        path = dict(clock="clk", steps=[
            {"kind": "clk-to-q", "delay_ns": 1, "from": "a.C", "to": "a.Q"},
            {"kind": "routing", "delay_ns": 2, "from": "a.Q", "to": "b.D", "net": "data"},
        ])
        self.assertEqual(probe.path_summary(row, model, path)["net"], "data")
        for key in ("path_ns", "cells_ns", "routing_ns"):
            with self.assertRaises(ValueError):
                probe.path_summary(row, {**model, key: 0}, path)
        del path["steps"][1]["net"]
        with self.assertRaises(ValueError):
            probe.path_summary(row, model, path)

    def test_probe_inputs_cover_all_exact_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "targets"
            jobs = list(probe.prepare(work))
            self.assertEqual(len(jobs), 11)
            self.assertEqual(len({target["part"] for _, target in jobs}), 11)
            self.assertEqual(sum(target["build"] == "untimed" for _, target in jobs), 9)
            with (ROOT / "results/gowin/timing_probe.csv").open(encoding="utf8") as file:
                checked = list(csv.DictReader(file))
            self.assertEqual(len(checked), len(jobs))
            for (folder, target), row in zip(jobs, checked):
                self.assertTrue(all(row[k] == v for k, v in target.items()))
                self.assertEqual((folder / "timing_probe.v").read_bytes(), probe.SOURCE.read_bytes())
                self.assertEqual((folder / "pins.cst").read_text().count("IO_LOC"), 4)
                self.assertIn("get_ports {clk}", (folder / "clock.sdc").read_text())
                self.assertEqual((row["simulation"], row["formal"], row["ff"]), ("pass", "pass", "48"))
                if target["build"] == "untimed":
                    self.assertEqual((row["timing"], row["mhz"], row["hypotheses"]), ("not run", "", "4"))
                else:
                    self.assertEqual((row["timing"], row["hypotheses"]), ("met", "0"))
                    self.assertGreater(float(row["mhz"]), 0)
            with self.assertRaises(FileExistsError):
                list(probe.prepare(work))

    def test_reference_batch_requires_exact_reports_and_a_matching_control(self):
        import msgpack

        control = probe.CONTROLS[DIE]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = base / "input"
            codes = [control, PART, PART[:-1] + "3", "GW1NZ-ZV1CS16I2", "GW1NZ-ZV1CS16I3"]
            data = {"packages": {p: ["pkg", DIE, "C6/I5" if p == control else p[-2:]] for p in codes},
                    "timing": {"C6/I5": model()}}
            packed = lzma.compress(msgpack.packb(data))
            (base / (DIE + ".msgpack.xz")).write_bytes(packed)
            jobs = []
            for i, part in enumerate(codes):
                folder = base / part.replace("/", "_")
                folder.mkdir()
                jobs.append((folder, dict(part=part, device=DIE)))
                source = reports / folder.name / "impl/pnr"
                source.mkdir(parents=True)
                raw = fixture().replace(PART.encode(), part.encode())
                if i == 2:
                    raw = raw.replace(b">Test<", b">Other version<")
                if i == 3:
                    raw = fixture()  # Another exact part on this die.
                if i == 4:
                    (source / "stale_tr_content.html").write_bytes(raw)
                (source / "probe_tr_content.html").write_bytes(raw)
            with patch.dict(report.DIGESTS, {DIE: hashlib.sha256(packed).hexdigest()}):
                rows = list(probe.collect_reference(jobs, base, reports=reports))
            self.assertEqual([r["status"] for r in rows], [
                "control matched", "review cell hypothesis", "missing matching control version",
                "error", "error"])
            self.assertIn("wrong part", rows[3]["error"])
            self.assertIn("found 2", rows[4]["error"])
            self.assertEqual(rows[1]["short_unexplained"], 2)
            self.assertNotIn("fmax", rows[1])
            self.assertTrue((jobs[1][0] / "comparison.json").exists())
            self.assertFalse((jobs[3][0] / "comparison.json").exists())

    def test_reference_run_stays_in_each_probe_directory(self):

        with tempfile.TemporaryDirectory() as tmp:
            jobs = list(probe.prepare(Path(tmp) / "jobs"))
            tool = Path(tmp) / "vendor tool" / "gw_sh"
            with patch.object(probe.subprocess, "run", side_effect=OSError("unsupported part")) as run:
                rows = list(probe.collect_reference(jobs, Path(tmp), gw_sh=tool))
            self.assertEqual(len(rows), 11)
            for row, (folder, target), call in zip(rows, jobs, run.call_args_list, strict=True):
                self.assertEqual(row["status"], "error")
                self.assertEqual(call.args[0], [tool, "reference.tcl"])
                self.assertEqual(call.kwargs["cwd"], folder)
                self.assertTrue(call.kwargs["check"])
                commands = (folder / "reference.tcl").read_text().splitlines()
                self.assertEqual(commands[0], "set_device {" + target["part"] + "}")
                self.assertEqual(commands[-1], "run all")
                self.assertEqual(commands[1:4], ["add_file timing_probe.v", "add_file pins.cst", "add_file clock.sdc"])
            with self.assertRaises(ValueError):
                probe.reference_script("GW1NZ;run all")

    def test_comparison_controls(self):
        with (ROOT / "results/gowin/timing_controls.csv").open(encoding="utf8") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(len({row["sha256"] for row in rows}), 6)
        self.assertEqual(sum(row["diagnostic"] == "inconclusive" for row in rows), 1)
        self.assertEqual(sum(int(row["short_compatible"]) for row in rows), 18)
        self.assertEqual(sum(int(row["short_unexplained"]) for row in rows), 6)
        for row in rows:
            self.assertTrue(row["part"].endswith(row["model"]))
            self.assertGreater(int(row["matches"]), int(row["second_matches"]))
            self.assertEqual(row["diagnostic"] == "unique cell match",
                             row["distinct_samples"] == row["matches"])


if __name__ == "__main__":
    unittest.main()
