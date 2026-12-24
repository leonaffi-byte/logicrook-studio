"""scripts/windows_notices.py with a fake MSYS2: notices are copied, unknown and mismatched files stop it."""
import csv
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import windows_notices as notices

OWNERS = {"ghdl.exe": "ghdl-mcode", "zlib1.dll": "zlib", "tcl86.dll": "tcl", "libreadline8.dll": "readline"}


def fake_output(*command):
    if command[:2] == ("pacman", "-Qo"):
        name = command[2].rsplit("/", 1)[1]
        return f"{command[2]} is owned by {notices.PREFIX}{OWNERS[name]} 1.2-3"
    return "Name            : x\nLicenses        : spdx:Zlib"


class Notices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stage, self.prefix = Path(folder.name) / "stage", Path(folder.name) / "mingw64"
        for name, package in OWNERS.items():
            for base in (self.stage / "toolchain/bin", self.prefix / "bin"):
                base.mkdir(parents=True, exist_ok=True)
                (base / name).write_text(name)
            if package != "tcl":
                license_dir = self.prefix / "share/licenses" / package
                license_dir.mkdir(parents=True)
                (license_dir / "COPYING").write_text(package)
        (self.stage / "toolchain/bin/fpgaflow-synth.exe").write_text("built here")
        patcher = mock.patch.object(notices, "output", fake_output)
        patcher.start()
        self.addCleanup(patcher.stop)

    def rows(self):
        with (self.stage / "licenses/msys2/PACKAGES.csv").open(newline="") as stream:
            return {r["file"]: r for r in csv.DictReader(stream)}

    def test_notices_are_copied(self):
        notices.collect(self.stage, self.prefix)
        out = self.stage / "licenses/msys2"
        self.assertEqual((out / "ghdl-mcode/COPYING").read_text(), "ghdl-mcode")
        self.assertIn("University of", (out / "tcl/LICENSE.txt").read_text(encoding="utf-8"))
        self.assertEqual(set(self.rows()), set(OWNERS))
        self.assertEqual(self.rows()["zlib1.dll"]["version"], "1.2-3")

    def test_source_package_must_match(self):
        (self.stage / "toolchain/bin/libreadline8.dll").write_text("other build")
        with self.assertRaisesRegex(SystemExit, "libreadline8.dll in the bundle differs"):
            notices.collect(self.stage, self.prefix)

    def test_other_mismatch_is_recorded(self):
        (self.stage / "toolchain/bin/zlib1.dll").write_text("other build")
        notices.collect(self.stage, self.prefix)
        self.assertEqual(self.rows()["zlib1.dll"]["version"], "earlier than 1.2-3")

    def test_missing_notice_stops(self):
        (self.prefix / "share/licenses/zlib/COPYING").unlink()
        with self.assertRaisesRegex(SystemExit, "zlib installs no license file"):
            notices.collect(self.stage, self.prefix)

    def test_unknown_dll_stops(self):
        (self.stage / "toolchain/bin/mystery.dll").write_text("?")
        with self.assertRaisesRegex(SystemExit, "mystery.dll is in the bundle but not installed"):
            notices.collect(self.stage, self.prefix)


if __name__ == "__main__":
    unittest.main()
