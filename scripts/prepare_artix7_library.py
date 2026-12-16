#!/usr/bin/env python3
"""Prepare optional Xilinx black-box declarations for the native LogicRook synthesizer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def prepare(toolchain):
    exe = toolchain / "bin" / ("fpgaflow-synth.exe" if os.name == "nt" else "fpgaflow-synth")
    data = toolchain / "share/yosys"
    library = data / "xilinx/cells_xtra.v"
    target = toolchain / "xc7-library"
    if target.exists():
        raise ValueError(f"{target} already exists. Move it aside before regenerating.")
    record = {"format": 1, "synth": sha(exe), "source": sha(library)}
    env = dict(os.environ, YOSYS_DATDIR=str(data))
    for key, folder in (("PATH", exe.parent), ("LD_LIBRARY_PATH", toolchain / "lib"),
                        ("DYLD_LIBRARY_PATH", toolchain / "lib")):
        env[key] = os.pathsep.join([str(folder), *([env[key]] if env.get(key) else [])])
    # Keep the original declarations with their parameter defaults and
    # port directions. cells_sim.v must stay parametric for ABC9.
    with tempfile.TemporaryDirectory(dir=toolchain, prefix=".prepare-xc7-") as name:
        tmp = Path(name)
        script = ("read_verilog -lib +/xilinx/cells_xtra.v; write_rtlil cells_xtra.il; "
                  "write_json source.json; design -reset; read_rtlil cells_xtra.il; "
                  "write_json replay.json")
        subprocess.run([exe, "-q", "-p", script], cwd=tmp, env=env, check=True, timeout=90)
        original = json.loads((tmp / "source.json").read_bytes())["modules"]
        replay = json.loads((tmp / "replay.json").read_bytes())["modules"]
        if not original or original != replay:
            raise ValueError("Yosys changed the library when reading back RTLIL")
        for module in original.values():
            if module["cells"] or int(module["attributes"].get("blackbox", "0"), 2) != 1:
                raise ValueError("Only black-box declarations can be precompiled")
        # Older tools can still use the verified declarations in Performance.
        # Probe behavior on a real hierarchy before enabling lazy loading.
        (tmp / "probe.v").write_text("module probe(input a, output y); assign y = a; endmodule\n",
                                     encoding="utf-8")
        probe = ("read_verilog probe.v; scratchpad -set fpgaflow.xc7.fast 1; "
                 "synth_xilinx -family xc7 -top probe -run begin:prepare; "
                 "scratchpad -assert-set fpgaflow.xc7.resolved")
        result = subprocess.run([exe, "-q", "-p", probe], cwd=tmp, env=env, capture_output=True, timeout=90)
        record["on_demand"] = result.returncode == 0
        if record["source"] != sha(library) or record["synth"] != sha(exe):
            raise ValueError("Toolchain changed during preparation")
        folder = tmp / "installed"
        folder.mkdir()
        file = folder / "cells_xtra.il"
        (tmp / file.name).rename(file)
        record.update(rtlil=sha(file), modules=len(original))
        (folder / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        folder.rename(target)
        mode = "on demand" if record["on_demand"] else "precompiled"
        print(f"Installed {len(original)} verified declarations in {target} ({mode})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, default=ROOT / "gui/target/release/toolchain")
    args = parser.parse_args()
    try:
        prepare(args.toolchain.resolve())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
