"""Checks for offline device tables and reproducible cold-build comparisons."""
import csv
import hashlib
import json
from itertools import groupby
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_series7_delays as tables
import compare_series7_router as compare

DATA = ROOT / "results/series7/delays"


def read(name):
    with (DATA / name).open(encoding="utf8", newline="") as src:
        return list(csv.DictReader(src))


class DelayTables(unittest.TestCase):
    def test_every_exact_code_uses_the_expected_physical_graph(self):
        rows = read("catalog.csv")
        self.assertEqual(len(rows), 441)
        self.assertEqual(len({r["part"] for r in rows}), 441)
        self.assertEqual(len({r["chipdb"] for r in rows}), 20)
        rust = (ROOT / "gui/src/engine/artix7/parts.rs").read_text(encoding="utf8")
        models = dict(re.findall(r'model:\s*"(\w+)",\s*die:\s*"(\w+)"', rust))
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            kit = base / "openxc7"
            self.assertEqual(tables.database(base, kit, "xc7s75").name, "chipdb-xc7s100.bin")
            self.assertTrue(tables.database(base, kit, "xc7s75").is_relative_to(kit))
            (base / "xc7-pins").mkdir()
            (base / "xc7-pins/build.json").touch()
            for row, (model, part) in zip(rows, tables.parts(), strict=True):
                self.assertEqual(part, row["part"])
                die = "xc7a25t" if model in ("xc7a12t", "xc7a25t") else models[model]
                db = tables.database(base, kit, model)
                self.assertEqual(db.name, "chipdb-" + die + ".bin")
                self.assertEqual(db.name, row["chipdb"])
                self.assertEqual(db.relative_to(base).parts[0], row["source"])
                self.assertRegex(row["matrix_sha256"], r"^[0-9a-f]{64}$")

    def test_readable_but_invalid_table(self):
        data = b"24\r\n" + b"300 " * 2401
        tables.validate(data)
        for bad in (data[:-5], data + b"123", data.replace(b"24", b"23", 1),
                    data.replace(b"300", b"-10", 1), data.replace(b"300", b"2147483648", 1)):
            with self.subTest(prefix=bad[:14]), self.assertRaises(ValueError):
                tables.validate(bad)

    def test_only_verified_router_and_databases_share_measurements(self):
        from build_artix7_router import NEXT, MIMALLOC, PATCHES

        proof = json.loads((DATA / "verified.json").read_bytes())
        graphs = {Path(name): sha for name, sha in proof["graphs"].items()}
        self.assertEqual(len(graphs), 20)
        self.assertRegex(proof["router"], "^[0-9a-f]{64}$")
        # Recreate the source fingerprint of the Windows sweep. A later
        # router requires its own sweep before it can reuse the catalog.
        patches = {}
        for p in PATCHES:
            patches[p.name] = tables.digest(p)
            if p.name == "0022-reuse-placement-equations.patch":
                break
        build = dict(nextpnr=NEXT, mimalloc=MIMALLOC, patches=patches)
        verified = tables.verified_tables(build, graphs, DATA)
        self.assertEqual(len(verified), 441)
        self.assertEqual(len(set(verified.values())), 20)
        self.assertEqual(verified, tables.catalog(DATA / "catalog.csv")[1])
        self.assertFalse(tables.verified_tables(dict(build, patches={}), graphs, DATA))
        self.assertFalse(tables.verified_tables(build, graphs, DATA / "missing"))
        graph = next(iter(graphs))
        graphs[graph] = "0" * 64
        self.assertEqual(tables.verified_tables(build, graphs, DATA),
                         {p: key for p, key in verified.items() if key[0] != graph.name})
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / "verified.json").write_bytes((DATA / "verified.json").read_bytes())
            (dest / "catalog.csv").write_bytes((DATA / "catalog.csv").read_bytes() + b"\n")
            self.assertFalse(tables.verified_tables(build, graphs, dest))
            (dest / "verified.json").write_text("{", encoding="utf8")
            self.assertFalse(tables.verified_tables(build, graphs, dest))

    def test_local_matrix_change_forces_independent_measurements(self):
        from unittest.mock import patch

        a, b = Path("graph-a.bin"), Path("graph-b.bin")
        parts = {"p1": a, "p2": a, "p3": b, "p4": b, "new": a}
        expected = hashlib.sha256(b"matched").hexdigest()
        verified = {p: (graph.name, expected) for p, graph in parts.items() if p != "new"}

        def measure(exe, graph, part, work):
            return b"matched" if graph == a and part != "new" else part.encode("ascii")

        with patch.object(tables, "measure", side_effect=measure) as call:
            results, runs = tables.measure_tables(None, parts, None, 2, verified)
            self.assertEqual(runs, 4)
            self.assertEqual({c.args[2] for c in call.call_args_list}, {"p1", "p3", "p4", "new"})
            self.assertEqual(results, dict(p1=b"matched", p2=b"matched", p3=b"p3", p4=b"p4", new=b"new"))
            individual, runs = tables.measure_tables(None, parts, None, 2, {})
            self.assertEqual((individual, runs), (results, 5))
            # Identical graph names alone are insufficient for an unlisted part.
            verified["p2"] = (b.name, expected)
            _, runs = tables.measure_tables(None, parts, None, 2, verified)
            self.assertEqual(runs, 5)

    def test_full_sweep_round_trip_keeps_each_order_code_and_validates_reuse(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools = root / "xc7-router"
            tools.mkdir()
            (tools / tables.BINARY).write_bytes(b"test router")
            build = dict(sha256=tables.digest(tools / tables.BINARY), nextpnr=tables.NEXT,
                         patches={"patch": "revision"}, mimalloc=None)
            (tools / "build.json").write_text(json.dumps(build), encoding="utf8")
            graph = root / "graph.bin"
            graph.write_bytes(b"graph")
            probe = b"24\n" + b"123 " * 2401
            checksum = hashlib.sha256(probe).hexdigest()
            codes = [("die", "a-1"), ("die", "a-2")]
            reference = root / "results/series7/delays"
            reference.mkdir(parents=True)
            (reference / "catalog.csv").write_text(
                "part,chipdb,matrix_sha256\n" + "".join(f"{p},graph.bin,{checksum}\n" for _, p in codes),
                encoding="utf8")
            record = reference / "verified.json"
            with patch.object(tables, "ROOT", root), patch.object(tables, "parts", return_value=codes), \
                    patch.object(tables, "database", return_value=graph), \
                    patch.object(tables, "measure", return_value=probe) as calls:
                tables.prepare(root, root, root / "complete", 2, set(), record=record)
                self.assertEqual(calls.call_count, 2)
                calls.reset_mock()
                tables.prepare(root, root, root / "grouped", 2, set())
                self.assertEqual(calls.call_count, 1)
                for _, part in codes:
                    name = part + ".delay"
                    data = (root / "grouped" / name).read_bytes()
                    self.assertEqual(data, (root / "complete" / name).read_bytes())
                    self.assertEqual(data[:64], hashlib.sha256(data[64:]).hexdigest().encode())
                    self.assertEqual(data[64:].split(b"\n", 1)[0].decode().split(),
                                     ["xc7-delay-v1", part, build["sha256"], tables.digest(graph)])
                calls.reset_mock()
                tables.prepare(root, root, root / "separate", 2, set(), measure_each=True)
                self.assertEqual(calls.call_count, 2)
                calls.reset_mock()
                tables.prepare(root, root, root / "one", 1, {"a-2"})
                self.assertEqual(calls.call_args.args[2], "a-2")
                with self.assertRaisesRegex(ValueError, "complete catalog"):
                    tables.prepare(root, root, root / "subset", 2, {"a-1"}, record=record)
                calls.return_value = b"24\n" + b"456 " * 2401
                with self.assertRaisesRegex(ValueError, "differs"):
                    tables.prepare(root, root, root / "bad", 2, set(), record=root / "bad.json")
                self.assertFalse((root / "bad.json").exists())
                self.assertFalse((root / "bad").exists())

    def test_zynq_repeat(self):
        trials = read("repeat_trials.csv")
        self.assertEqual(len(trials), 26)
        grouped = []
        for top, group in groupby(trials, lambda row: row["top"]):
            self.assertIn(top, ("crc8", "acc8"))
            rows = list(group)
            self.assertEqual(len(rows), 13)
            summary = compare.summarize(rows)
            self.assertEqual(summary["part"], "xc7z020clg400-1")
            grouped.append({k: str(v) for k, v in summary.items()})
        self.assertEqual(grouped, read("repeat_summary.csv"))

    def test_prepared_and_measured_implementations_match(self):
        samples = read("trials.csv")
        expected = list(compare.cases("installed"))
        self.assertEqual(len(expected), 16)
        self.assertEqual(len(samples), 9 * len(expected))
        catalog = {r["part"]: r["matrix_sha256"] for r in read("catalog.csv")}

        def key(r):
            return tuple(r[k] for k in ("part", "top", "objective", "cache"))

        actual = []
        for case, group in groupby(samples, key):
            rows = list(group)
            self.assertEqual(len(rows), 9)
            self.assertTrue(all(r["delay"] == catalog[case[0]] for r in rows))
            summary = compare.summarize(rows)
            actual.append({k: str(v) for k, v in summary.items()})
            for change in ({"delay": "bad"}, {"measure_s": "0"}, {"router": "different"}):
                with self.assertRaises(ValueError):
                    compare.summarize([dict(rows[0], **change), *rows[1:]])
        self.assertEqual(list(map(key, actual)), expected)
        self.assertEqual(actual, read("summary.csv"))


if __name__ == "__main__":
    unittest.main()
