"""Exercise the router builder without compiling nextpnr or accessing the network."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import build_artix7_router as builder
import compare_artix7 as compare
import artix7_fabric as fabric
from analyze_artix7 import check_cross_assembly, image_timings, router_stage_times, target_gaps
from benchmark_artix7 import matrix_parts, router_pair
from check_artix7_images import compare_route
from check_artix7_pairs import check_local_registers


class DeviceCatalog(unittest.TestCase):
    def test_frame_match_is_not_a_bitstream_comparison(self):
        part = "xc7a12tcpg238-1"
        report = ("Native and reference frames matched exactly.\n"
                  f"Part name and IDCODE matched {part}.\nImage readback matched all bits.\n")
        with self.assertRaisesRegex(RuntimeError, "bitstreams"):
            check_cross_assembly(report, part)
        report += "Native and reference bitstreams matched outside timestamps.\n"
        check_cross_assembly(report, part)
        with self.assertRaisesRegex(RuntimeError, "IDCODE"):
            check_cross_assembly(report, "xc7a25tcpg238-1")

    def test_writer_times_require_both_writers_and_image_agreement(self):
        part = "xc7a25tcsg325-2L"
        log = ("Native and reference frames matched exactly.\n"
               f"Part name and IDCODE matched {part}.\nImage readback matched all bits.\n")
        self.assertFalse(image_timings(log, part)["bitstream_match"])
        log += "Native image packing in 0.001 s.\n"
        with self.assertRaisesRegex(RuntimeError, "bitstreams"):
            image_timings(log, part)
        log += "Native and reference bitstreams matched outside timestamps.\n"
        with self.assertRaisesRegex(ValueError, "Reference"):
            image_timings(log, part)
        log += "Reference image packing in 0.052 s.\n"
        self.assertEqual(image_timings(log, part),
                         dict(bitstream_match=True, native_writer_s=0.001, reference_writer_s=0.052))

    def test_local_registers_require_both_muxes_and_correct_output(self):
        placed = {"s/AFF": {"connections": {"D": [7]}},
                  "s/A5FF": {"connections": {"D": [8], "Q": [9]}}}
        pins = ("s", "A", {"connections": {"O5": [8]}}, {"connections": {"O6": [7]}}, "t")
        bits = {"t.AFFMUX.O6", "t.A5FFMUX.IN_A", "t.AOUTMUX.A5Q"}
        self.assertTrue(check_local_registers(placed, bits, *pins))
        for missing in bits:
            with self.assertRaisesRegex(ValueError, "mux"):
                check_local_registers(placed, bits - {missing}, *pins)
        with self.assertRaisesRegex(ValueError, "mux"):
            check_local_registers(placed, bits | {"t.A5FFMUX.IN_B"}, *pins)
        placed["s/A5FF"]["connections"]["D"] = [10]
        self.assertFalse(check_local_registers(placed, set(), *pins))

    def test_buildable_inventory(self):
        table = (builder.ROOT / "lib/artix7.tsv").read_text(encoding="utf8")
        rows = list(csv.DictReader((s for s in table.splitlines() if not s.startswith("#")), delimiter="\t"))
        self.assertEqual(len({row["device"] for row in rows}), 8)
        pairs = set()
        requests = set()
        for row in rows:
            supported = row["status"] != "blocked"
            self.assertEqual(row["build"], "yes" if supported else "no")
            for package in row["packages"].split(","):
                name = (row["device"] + package).lower()
                self.assertNotIn(name, pairs)
                pairs.add(name)
                if supported:
                    requests.update(name + "-" + grade for grade in ("1", "2", "2L", "3"))
        self.assertEqual(len(pairs), 35)
        self.assertEqual(len(requests), 140)
        self.assertCountEqual(matrix_parts(True), requests)
        self.assertCountEqual((part.rsplit("-", 1)[0] for part in matrix_parts(False)), pairs)
        if os.environ.get("FPGAFLOW_OPENXC7"):
            root = Path(os.environ["FPGAFLOW_OPENXC7"])
            parts = root / "share/nextpnr/external/prjxray-db/artix7/mapping/parts.yaml"
            keys = {line.rstrip(":") for line in parts.read_text().splitlines() if line.startswith("xc7a")}
            self.assertEqual(len(keys), 88)
            self.assertEqual({r for r in requests if not r.startswith(tuple(compare.LIMITS))}, keys)


    def test_image_audit_normalizes_library_paths_only(self):
        with tempfile.TemporaryDirectory() as temp:
            folders = [Path(temp) / d for d in ("old", "new")]
            for folder in folders:
                folder.mkdir()
                src = str(folder / "bin") + r"\../share/yosys/xilinx/ff_map.v:12"
                (folder / "post_pnr.json").write_text(json.dumps({"src": src}))
                (folder / "route.report.json").write_text('{"clock": 100}')
                (folder / "pins.xdc").write_bytes(b"pins")
                (folder / "design.fasm").write_bytes(b"feature")
            with self.assertRaisesRegex(ValueError, "post_pnr"):
                compare_route(*folders, [])
            compare_route(*folders, folders)
            (folders[1] / "route.report.json").write_text('{"clock": 101}')
            with self.assertRaisesRegex(ValueError, "route.report"):
                compare_route(*folders, folders)
            (folders[1] / "route.report.json").write_text('{"clock": 100}')
            (folders[1] / "design.fasm").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "design.fasm"):
                compare_route(*folders, folders)

    def test_reject_wrong_database_and_inconsistent_site_maps(self):
        with self.assertRaisesRegex(ValueError, "pinned"):
            fabric.with_packages(b"unqualified database", {})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            fabric.render_sites({("XC7A12T", "CPG238"): {}})

    @unittest.skipUnless(os.environ.get("FPGAFLOW_OPENXC7"), "needs the OpenXC7 kit")
    def test_generated_package_hashes(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = fabric.prepare(Path(os.environ["FPGAFLOW_OPENXC7"]), Path(tmp))
            self.assertEqual(output, {
                "chipdb-xc7a25t.bin": "8cb39f2755f0d314bdf50e42865bc8ce144b15a8a7ef0bd10a32fc9b7a721142",
                "cpg238.csv": "1adf426bab452c4bbc193631b06b0ade82ad61055e2f97d6a286ac30a9c0348f",
                "csg325.csv": "17f37ed1447ccc6b897ac48b37d3756c694cd22d138c94e2de22d89a4d8d2a3c",
            })


class TargetGaps(unittest.TestCase):
    def test_odd_site_limit_and_negative_routing_budget(self):
        metrics = dict(design="fixture", oss_s=10, fresh_s=1, oss_sites=9, fresh_sites=5,
                       fresh_lut=9, oss_mhz=200, fresh_mhz=250, fresh_clk_to_q_ns=0.3,
                       fresh_logic_ns=2.3, fresh_setup_ns=0.1, fresh_routing_ns=1.3)
        gaps = target_gaps(metrics)
        self.assertEqual(gaps["goal_sites"], 4)
        self.assertEqual(gaps["ideal_pairing_floor"], 5)
        self.assertEqual(gaps["min_entries_to_remove"], 1)
        self.assertEqual(gaps["routing_budget_ns"], -0.2)
        self.assertTrue(gaps["time_pass"])
        self.assertFalse(gaps["area_pass"])
        self.assertFalse(gaps["frequency_pass"])


class RouterBuild(unittest.TestCase):
    def test_paired_speedup_and_missing_stage_time(self):
        times = dict(design="cpu", ref_router_s=0.5, opt_router_s=0.2, ref_legal_s=0.1)
        rows = [dict(times, ref_s=2, opt_s=1, opt_legal_s=None),
                dict(times, ref_s=4, opt_s=8, opt_legal_s=0.2)]
        result, = compare.summarize(rows)
        self.assertEqual(result["paired_speedup"], 1.0)
        self.assertEqual(result["ref_s"], 6)
        self.assertEqual(result["opt_s"], 9)
        self.assertIsNone(result["opt_legal_s"])

    def test_refinement_times_distinguish_zero_missing_and_multiple_passes(self):
        self.assertIsNone(compare.refinement_seconds(b"Info: Router2 time 0.23s"))
        self.assertEqual(compare.refinement_seconds(b"Info: SA placement time 0.00s"), 0)
        log = b"Info: SA placement time 0.18s\r\nInfo: SA placement time 0.03s\r\n"
        self.assertEqual(compare.refinement_seconds(log), 0.21)
        row = dict(design="cpu", ref_s=2, opt_s=1, ref_refine_s=0.21, opt_refine_s=0.14)
        result, = compare.summarize([row, dict(row, opt_refine_s=None)])
        self.assertEqual(result["ref_refine_s"], 0.42)
        self.assertIsNone(result["opt_refine_s"])

    def test_fresh_build_costs_are_separate_from_frame_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "best.log").write_bytes(b"SA placement time 0.02s\nRouter2 time 1.03s\n")
            pack = out / "pack.log"
            pack.write_bytes(b"Native FASM conversion in 0.128 s.\nImage readback matched all bits.")
            self.assertEqual(router_stage_times(out), dict(refine_s=0.02, conversion_s=0.128, readback=True))
            pack.write_bytes(b"Reference image packing in 0.451 s.")
            self.assertEqual(router_stage_times(out), dict(refine_s=0.02, conversion_s=None, readback=False))

    def test_router_pair_checks_both_manifests_and_shared_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / "old", Path(tmp) / "new"
            synth = Path("bin") / ("fpgaflow-synth" + builder.SUFFIX)
            for root in (old, new):
                folder = root / "xc7-router"
                folder.mkdir(parents=True)
                binary = folder / builder.BINARY
                binary.write_bytes(root.name.encode())
                (folder / "build.json").write_text(json.dumps(dict(sha256=compare.digest(binary))))
                (root / "bin").mkdir()
                (root / synth).write_bytes(b"synth")
            self.assertEqual(router_pair(old, new)["fresh"], compare.digest(binary))
            with self.assertRaisesRegex(ValueError, "different"):
                router_pair(old, old)
            (old / synth).write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "synthesis"):
                router_pair(old, new)
            binary.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                router_pair(old, new)

    def test_replay_requires_a_matching_router(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            binary = folder / builder.BINARY
            binary.write_bytes(b"test router")
            record = folder / "build.json"
            meta = dict(nextpnr=builder.NEXT, sha256=compare.digest(binary))
            record.write_text(json.dumps(meta), encoding="utf8")
            self.assertEqual(compare.checked_router(folder), binary)
            record.write_text(json.dumps(dict(meta, nextpnr="other")), encoding="utf8")
            with self.assertRaises(ValueError):
                compare.checked_router(folder)
            record.write_text(json.dumps(meta), encoding="utf8")
            binary.write_bytes(b"other router")
            with self.assertRaises(ValueError):
                compare.checked_router(folder)

    def test_export_and_apply_below_another_checkout(self):
        with tempfile.TemporaryDirectory(prefix="router test ") as tmp:
            outer = Path(tmp).resolve()
            local = outer / "local upstream"
            work = outer / "target" / "build"
            work.mkdir(parents=True)

            def git(directory, *args):
                subprocess.run(["git", "-c", "safe.directory=" + directory.as_posix(),
                                "-c", "core.autocrlf=false", "-c", "commit.gpgSign=false",
                                "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                               check=True, cwd=directory, env=builder.git_env())

            git(outer, "init", "-q")
            (outer / "code.cc").write_bytes(b"outer\n")
            local.mkdir()
            git(local, "init", "-q")
            (local / "code.cc").write_bytes(b"original\n")
            git(local, "add", "code.cc")
            git(local, "commit", "-qm", "test")
            (local / "code.cc").write_bytes(b"uncommitted\n")
            diff = work / "improve.patch"
            diff.write_bytes(b"--- a/code.cc\n+++ b/code.cc\n@@ -1 +1 @@\n-original\n+improved\n")
            with patch.dict(os.environ, GIT_DIR=str(outer / ".git"), GIT_WORK_TREE=str(outer)):
                src = builder.source(work, "export", "", "HEAD", local)
                self.assertEqual((src / "code.cc").read_bytes(), b"original\n")
                builder.apply_patches(src, [diff])
            self.assertEqual((src / "code.cc").read_bytes(), b"improved\n")
            self.assertEqual((local / "code.cc").read_bytes(), b"uncommitted\n")
            self.assertEqual((outer / "code.cc").read_bytes(), b"outer\n")


if __name__ == "__main__":
    unittest.main()
