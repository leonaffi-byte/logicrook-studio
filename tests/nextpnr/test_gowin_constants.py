"""Regression cases for Apicula issue 607 on the GW1N-2 routing graph."""
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[2]
guard = runpy.run_path(str(ROOT / "gui/src/engine/gowin/gw1n2_pack.py"))["check_gw1n2_constants"]


def check(wire, tile=17):
    top = {"netnames": {"renamed": {"attributes": {"ROUTING": wire}}}}
    guard(top, {(10, 2): SimpleNamespace(ttyp=tile)})


class ConstantTest(unittest.TestCase):
    def test_legacy_carry_and_register_connections_are_rejected(self):
        check("X2Y10/X04;X2Y10/X04/F5;1;X2Y10/N240;X2Y10/N240/VCC;1")
        for tile in (17, 18, 19):
            for dst in ("X03", "X04", "X07", "X08", "A7", "C6", "N260", "E270", "S820", "W830"):
                with self.subTest(tile=tile, dst=dst), self.assertRaisesRegex(ValueError, dst):
                    check(f"X2Y10/{dst};X2Y10/{dst}/VCC;1", tile)

    def test_keep_other_tiles_and_unrelated_sources(self):
        check("X2Y10/X04;X2Y10/X04/VCC;1", 51)
        check("X2Y10/X04;X2Y10/X04/VCC1;1")
        check("X2Y10/X04;X2Y10/X04/E252;1")
        check("X2Y10/X08;X2Y10/X08/VSS;1")
        check("X2Y10/E240;X2Y10/E240/VCC;1")
        check("")
