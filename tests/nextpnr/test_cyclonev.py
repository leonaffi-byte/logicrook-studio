"""Audit the Cyclone V tables and published router evidence without the router."""
import csv
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from build_mistral import MISTRAL


def table(name):
    lines = (ROOT / "lib" / name).read_text(encoding="utf-8").splitlines()
    return list(csv.DictReader((x for x in lines if not x.startswith("#")), delimiter="\t"))


def records(name):
    with (ROOT / "results/cyclonev" / name).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


class CycloneV(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts = {p["part"]: p for p in table("cyclonev_parts.tsv")}
        cls.pins = {(r["die"], r["package"], r["kind"]): r["pins"].split(",") for r in table("cyclonev_io.tsv")}

    def group(self, part):
        return self.parts[part]["idcode"], self.parts[part]["package"]

    def test_tables(self):
        self.assertEqual(len(self.parts), 417)
        for name in ("cyclonev_parts.tsv", "cyclonev_io.tsv"):
            self.assertIn(MISTRAL, (ROOT / "lib" / name).read_text(encoding="utf-8").splitlines()[0])
        layouts = {(p["die"], p["package"]) for p in self.parts.values()}
        self.assertEqual(layouts, {k[:2] for k in self.pins})
        self.assertEqual(len(layouts), 28)
        for layout in layouts:
            pins = [b for k, balls in self.pins.items() if k[:2] == layout for b in balls]
            self.assertEqual(len(pins), len(set(pins)), layout)
            self.assertEqual(len(self.pins[(*layout, "jtag")]), 4)

    def test_board_pins(self):
        boards = [b for b in table("boards.tsv") if b["flow"] == "cyclonev"]
        self.assertGreaterEqual(len(boards), 5)
        for board in boards:
            part = self.parts[board["device"]]
            self.assertEqual(part["package"], board["package"])
            self.assertLessEqual({board["clock"], *board["leds"].split(",")},
                                 set(self.pins[part["die"], part["package"], "io"]))

    def test_support_flags_match_the_builds(self):
        verified = records("parts.csv")
        tested = {r["part"] for r in verified}
        self.assertEqual({self.group(p) for p in tested}, {self.group(p) for p in self.parts})
        for row in verified:
            self.assertEqual((row["post_route"], row["formal"]), ("pass", "pass"))
            self.assertGreaterEqual(float(row["mhz"]), float(row["target_mhz"]))
            self.assertRegex(row["sha256"], r"^[0-9a-f]{64}$")
        tested |= {r["part"] for r in records("builds.csv")}
        devices = table("cyclonev.tsv")
        self.assertEqual([d["device"] for d in devices], list(self.parts))
        for row in devices:
            expected = "yes" if row["device"] in tested else "same"
            self.assertEqual({row[k] for k in ("build", "check", "formal", "timer")}, {expected}, row["device"])

    def test_every_part_routed_to_its_group_image(self):
        rows = records("images.csv")
        self.assertEqual([r["part"] for r in rows], list(self.parts))
        groups = {}
        for row in rows:
            self.assertEqual((row["idcode"], row["package"]), self.group(row["part"]))
            groups.setdefault(self.group(row["part"]), set()).add(row["sha256"])
        self.assertEqual((len(groups), {len(g) for g in groups.values()}), (55, {1}))

    def test_every_fabric_pin_reached_its_pad(self):
        rows = records("pins.csv")
        self.assertEqual({(r["die"], r["package"]): int(r["pins"]) for r in rows},
                         {k[:2]: len(v) for k, v in self.pins.items() if k[2] == "io"})


if __name__ == "__main__":
    if "--features" in sys.argv:
        import argparse
        from check_gatemate import feature_projects
        parser = argparse.ArgumentParser()
        parser.add_argument("--cli", type=Path, required=True)
        parser.add_argument("--features", type=Path, required=True)
        args = parser.parse_args()
        print("case,device,mhz,simulation,formal,bytes,sha256")
        feature_projects(args.cli.resolve(), args.features, "cyclonev")
    else:
        unittest.main()
