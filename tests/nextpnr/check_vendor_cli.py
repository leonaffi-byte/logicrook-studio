"""Check native external builds, including the embedded drivers and export rules."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
QUARTUS = ROOT / "results/quartus"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--quartus", action="store_true", help="also compile on four real devices")
    parser.add_argument("--quicklogic", help="also run the EOS-S3 tests with this Linux tool prefix")
    args = parser.parse_args()
    cli = args.cli.resolve(strict=True)
    env = dict(os.environ, FPGAFLOW_PYTHON=sys.executable, TEST_PY=sys.executable,
               TEST_FILE=str(Path(__file__).with_name("test_vivado.py").resolve()))

    def run(*argv, expected=0, mode="ok"):
        result = subprocess.run([cli, *argv], cwd=ROOT, env=dict(env, FIXTURE_MODE=mode),
                                capture_output=True, text=True, encoding="utf8", errors="replace")
        text = result.stdout + result.stderr
        assert result.returncode == expected, (argv, result.returncode, text)
        return text

    def verify(out, name, part):
        report = json.loads((out / "bitstream.json").read_text())
        image = (out / name).read_bytes()
        assert report["verdict"] == "Unverified" and report["image"] == name
        assert report["part"].lower() == part.lower() and report["bytes"] == len(image) > 0
        assert report["sha256"] == hashlib.sha256(image).hexdigest()
        assert (out / "driver.log").is_file() and not (out / "flow.json").exists()
        return report

    assert "409 rows" in run("devices", "--status", "external")
    assert "7 rows" in run("devices", "--status", "synth-only")
    assert "416 rows" in run("devices", "--family", "synth")
    with tempfile.TemporaryDirectory(prefix="vendor cli ") as tmp:
        root = Path(tmp)
        tool = root / ("mock vivado.cmd" if os.name == "nt" else "mock vivado")
        if os.name == "nt":
            tool.write_text('@echo off\n"%TEST_PY%" "%TEST_FILE%" --fixture %*\nexit /b %errorlevel%\n')
        else:
            tool.write_text('#!/bin/sh\nexec "$TEST_PY" "$TEST_FILE" --fixture "$@"\n')
            tool.chmod(0o700)
        sources = [root / ("data [exit 7] $test ;" + ext) for ext in (".v", ".sv", ".vhd", ".vhdl")]
        xdc = root / "constraints file.xdc"
        for path in [*sources, xdc]:
            path.write_text("# mock input")
        out = root / "external build"
        part = "xczu7ev-ffvc1156-2-e"
        common = [*sources, "--top", "top", "--constraints", xdc, "--tool", tool]
        target = ["--device", "XCZU7EV", "--part", part]
        for device in ["XCZU7EG", "T40LP", "NX1H35S", "10M50DAF484C7G"]:
            run("bitstream", *common, "--device", device, "--part", part, "-o", out, expected=2)
        for key in ["--sdc", "--package", "--io-standard", "--project"]:
            assert "does not use" in run("bitstream", *common, *target, key, "bogus", expected=2)
        # Exercise each embedded entry point in isolation. An unavailable
        # installation must fail cleanly, without exporting a stale image.
        sdc = root / "clock.sdc"
        sdc.write_text("create_clock -period 20 [get_ports clk]\n")
        missing = root / "no such installation"
        for device, ext, extra in [
            ("XC6SLX9", "ucf", ["--part", "xc6slx9-2-tqg144"]),
            ("XC2S50", "ucf", ["--part", "xc2s50-5-tq144"]),
            ("LIFCL-33-8USG84C", "pdc", []),
            ("EG4S20BG256", "adc", ["--sdc", sdc]),
            ("HD1000", "pdc", ["--part", "AC22iHD1000-F53C3", "--sdc", sdc]),
            ("NX1H35AS", "json", []),
            ("Ti60", "xml", ["--part", "Ti60F225"]),
            ("MPF100T", "pdc", ["--sdc", sdc, "--speed=-1", "--package", "FCG484",
                               "--range", "EXT", "--voltage", "1.0"]),
            ("10M50DAF484C7G", "qsf", ["--clock", "clk", "--freq", "50",
                                       "--io-standard", "3.3-V LVTTL"]),
        ]:
            pins = root / ("pins." + ext)
            pins.write_text("{}" if ext == "json" else "# test input\n")
            inputs = [pins] if ext == "xml" else [QUARTUS / "counter.v", "--top", "top", "--constraints", pins]
            message = run("bitstream", *inputs, "--device", device, *extra, "--tool", missing,
                          "-o", out, expected=4)
            assert not out.exists()
            assert "build failed" in message and "Traceback" not in message, message
            assert "unrecognized arguments" not in message, message
        for mode in ["corrupt", "DEVICE", "missing_pin", "route_design", "early_exit"]:
            run("build", "--external", *common, *target, "-o", out, mode=mode, expected=4)
            assert not out.exists()
        run("bitstream", *common, *target, "-o", out, expected=3)
        verify(out, "design.bit", part)
        assert "empty output directory" in run("bitstream", *common, *target, "-o", out, expected=4)
        verify(out, "design.bit", part)
        print("External target checks, fixture builds and export checks passed.", flush=True)

        if args.quicklogic:
            eos = ROOT / "results/quicklogic"
            references = json.loads((eos / "summary.json").read_text())

            def eos_build(name):
                spec = references[name]
                dest = root / ("EOS " + name)
                target = spec["part"]
                options = ["--clock", "clk", "--freq", str(spec["clocks_mhz"]["clk"])] if spec["clocks_mhz"] else ["--no-clock"]
                if name == "lutrom":
                    options.extend(["--extra", eos / "examples/lutrom.hex"])
                run("bitstream", eos / "examples" / f"{name}.v", "--top", name,
                    "--device", target, "--tool", args.quicklogic,
                    *options,
                    "--constraints", eos / "examples" / f"{name}.pcf", "-o", dest, expected=3)
                report = verify(dest, f"{name}.bit", target)
                result = json.loads((dest / "result.json").read_text())
                assert result["timing_met"] is spec["timing_met"]
                assert result["fasm_features_read_back"] > 0 and not result["undecoded_blocks"]
                for path, digest in spec["sha256"].items():
                    assert hashlib.sha256((dest / path).read_bytes()).hexdigest() == digest, path
                assert report["notices"] and report["bytes"] == 75960
                print(f"{name} on {target} reproduced both image hashes", flush=True)

            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(eos_build, references))

        def build(row):
            part = row["part"]
            project = root / ("test " + part)
            project.mkdir()
            shutil.copyfile(QUARTUS / "counter.v", project / "top.v")
            (project / "design.cfg").write_text(
                f"DEVICE={part}\nTOP=top\nSRCS=top.v\nCLK=clk\nFREQ={row['clock_mhz']}\n")
            qsf = project / "pins.qsf"
            qsf.write_text("".join(f"set_location_assignment PIN_{row[k]} -to {port}\n"
                                  for k, port in [("clk", "clk"), ("led0", "led[0]"), ("led1", "led[1]")]))
            dest = project / "result"
            text = run("bitstream", project, "--constraints", qsf, "--io-standard",
                       row["io_standard"], "-o", dest, expected=3)
            report = verify(dest, "logic.sof", part)
            notes = "\n".join(report["notices"])
            assert "TimeQuest" in notes and "TimeQuest" in text, notes
            if "16562" in row["critical_warning_ids"]:
                assert "16562" in notes and "16562" in text, notes
            print(f"{part}  {report['bytes']} bytes  {notes}", flush=True)

        if args.quartus:
            with (QUARTUS / "counter.csv").open(newline="") as f:
                cases = {}
                for row in csv.DictReader(f):
                    if row["family"] != "MAX 10" or "16562" in row["critical_warning_ids"]:
                        cases.setdefault(row["family"], row)
            assert len(cases) == 4
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(build, cases.values()))


if __name__ == "__main__":
    main()
