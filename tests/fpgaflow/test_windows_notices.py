"""scripts/windows_notices.py and windows_sources.py with a fake MSYS2: recursive DLL audit, shadowing checks, and optional source handling."""
import csv
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import windows_notices as notices
import windows_sources as sources

OWNERS = {
    "iverilog.exe": "iverilog",
    "ghdl.exe": "ghdl-mcode",
    "zlib1.dll": "zlib",
    "tcl86.dll": "tcl",
    "libreadline8.dll": "readline",
    "libnested.dll": "nested-pkg",
}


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
            if name == "libnested.dll":
                continue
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
        self.assertEqual(set(self.rows()), set(OWNERS) - {"libnested.dll"})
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

    def test_nested_dlls_are_audited(self):
        nested_stage = self.stage / "toolchain/lib/ivl"
        nested_prefix = self.prefix / "lib/ivl"
        nested_stage.mkdir(parents=True)
        nested_prefix.mkdir(parents=True)
        (nested_stage / "libnested.dll").write_text("nested")
        (nested_prefix / "libnested.dll").write_text("nested")
        lic = self.prefix / "share/licenses/nested-pkg"
        lic.mkdir(parents=True)
        (lic / "COPYING").write_text("nested-pkg")
        notices.collect(self.stage, self.prefix)
        rows = self.rows()
        self.assertIn("lib/ivl/libnested.dll", rows)
        self.assertEqual(rows["lib/ivl/libnested.dll"]["package"], f"{notices.PREFIX}nested-pkg")
        self.assertEqual((self.stage / "licenses/msys2/nested-pkg/COPYING").read_text(), "nested-pkg")

    def test_unknown_nested_dll_stops(self):
        nested = self.stage / "toolchain/lib/ivl"
        nested.mkdir(parents=True)
        (nested / "mystery.dll").write_text("?")
        with self.assertRaisesRegex(SystemExit, "lib/ivl/mystery.dll is in the bundle but not installed"):
            notices.collect(self.stage, self.prefix)

    def test_shadowing_dll_mismatch_stops(self):
        nested = self.stage / "toolchain/lib/ivl"
        nested.mkdir(parents=True)
        (nested / "zlib1.dll").write_text("stale shadow build")
        with self.assertRaisesRegex(SystemExit, "Shadowing DLL mismatch: toolchain/lib/ivl/zlib1.dll.*toolchain/bin/zlib1.dll"):
            notices.collect(self.stage, self.prefix)

    def test_shadowing_case_insensitive_mismatch_stops(self):
        nested = self.stage / "toolchain/lib/ivl"
        nested.mkdir(parents=True)
        (nested / "ZLIB1.DLL").write_text("stale shadow build")
        with self.assertRaisesRegex(SystemExit, "Shadowing DLL mismatch"):
            notices.collect(self.stage, self.prefix)

    def test_readme_omits_absent_readline(self):
        (self.stage / "toolchain/bin/libreadline8.dll").unlink()
        notices.collect(self.stage, self.prefix)
        readme = (self.stage / "licenses/msys2/README.txt").read_text(encoding="utf-8")
        self.assertIn("under toolchain/", readme)
        self.assertNotIn("readline/COPYING", readme)

    def test_windows_sources_handles_absent_and_present_optional_packages(self):
        installed = {
            f"{sources.PREFIX}iverilog": "1.2-3",
            f"{sources.PREFIX}ghdl-mcode": "1.2-3",
        }
        with mock.patch.object(sources, "installed_version", side_effect=installed.get):
            chosen = sources.selected_packages()
        self.assertEqual([item[0] for item in chosen], ["iverilog", "ghdl-mcode"])

        installed[f"{sources.PREFIX}readline"] = "1.2-3"
        installed[f"{sources.PREFIX}termcap"] = "1.2-3"
        with mock.patch.object(sources, "installed_version", side_effect=installed.get):
            chosen_all = sources.selected_packages()
        self.assertEqual([item[0] for item in chosen_all], ["iverilog", "ghdl-mcode", "readline", "termcap"])

        # With --stage where readline is bundled, matching versions succeed and return recorded versions.
        notices.collect(self.stage, self.prefix)
        with mock.patch.object(sources, "installed_version", side_effect=installed.get):
            chosen_stage_rl = sources.selected_packages(self.stage)
        self.assertEqual([(s[0], s[3]) for s in chosen_stage_rl], [("iverilog", "1.2-3"), ("ghdl-mcode", "1.2-3"), ("readline", "1.2-3")])

        # Missing installed readline when readline is bundled in PACKAGES.csv must fail.
        installed_no_rl = {
            f"{sources.PREFIX}iverilog": "1.2-3",
            f"{sources.PREFIX}ghdl-mcode": "1.2-3",
        }
        with mock.patch.object(sources, "installed_version", side_effect=installed_no_rl.get):
            with self.assertRaisesRegex(SystemExit, "Required MSYS2 package.*readline"):
                sources.selected_packages(self.stage)

        # Version drift between PACKAGES.csv (1.2-3) and pacman (1.2-4) must fail.
        drifted = {**installed, f"{sources.PREFIX}iverilog": "1.2-4"}
        with mock.patch.object(sources, "installed_version", side_effect=drifted.get):
            with self.assertRaisesRegex(SystemExit, "Version drift.*iverilog.*1.2-3.*1.2-4"):
                sources.selected_packages(self.stage)

        # With --stage where readline is not bundled, readline is skipped even if installed on the host.
        (self.stage / "toolchain/bin/libreadline8.dll").unlink()
        notices.collect(self.stage, self.prefix)
        with mock.patch.object(sources, "installed_version", side_effect=installed.get):
            chosen_stage = sources.selected_packages(self.stage)
        self.assertEqual([item[0] for item in chosen_stage], ["iverilog", "ghdl-mcode"])

        # Conflicting manifest versions for the same package in PACKAGES.csv must fail.
        csv_path = self.stage / "licenses/msys2/PACKAGES.csv"
        with csv_path.open("a", encoding="utf-8", newline="") as stream:
            csv.writer(stream, lineterminator="\n").writerow(
                ["vvp.exe", f"{sources.PREFIX}iverilog", "1.2-9", "GPL-2.0-or-later", "0" * 64]
            )
        with mock.patch.object(sources, "installed_version", side_effect=installed.get):
            with self.assertRaisesRegex(SystemExit, "Conflicting manifest versions.*iverilog"):
                sources.selected_packages(self.stage)

        # Missing required simulator entry in PACKAGES.csv must fail.
        (self.stage / "toolchain/bin/iverilog.exe").unlink()
        notices.collect(self.stage, self.prefix)
        with mock.patch.object(sources, "installed_version", side_effect=installed.get):
            with self.assertRaisesRegex(SystemExit, "Required MSYS2 package.*iverilog.*missing from"):
                sources.selected_packages(self.stage)


if __name__ == "__main__":
    unittest.main()
