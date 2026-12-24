#!/usr/bin/env python3
"""Exercise native electrical settings and the archived WLCSP49 pad translation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def run(cli, root, device, name, cst, success=True):
    folder = root / name
    folder.mkdir()
    (folder / "pins.cst").write_text(cst, encoding="ascii")
    cmd = [cli, "build", ROOT / "designs/counter_artix7/counter.v", "pins.cst",
           "--device", device, "--top", "counter", "--freq", "100", "--auto-pins",
           "--seeds", "1", "--rebuild", "-o", "out"]
    env = dict(os.environ, FPGAFLOW_GOWIN_NATIVE="1", FPGAFLOW_GOWIN_PACKER="optimized",
               TMP=str(folder), TEMP=str(folder), TMPDIR=str(folder))
    result = subprocess.run(cmd, cwd=folder, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=240)
    out = folder / "out"
    image = out / "design.fs"
    if not success:
        if result.returncode == 0 or image.exists():
            raise ValueError(f"Unexpected acceptance of {name}")
        return
    if result.returncode:
        raise ValueError(result.stdout.decode(errors="replace"))
    info = json.loads((out / "flow.json").read_bytes())
    if info["verdict"] != "Verified" or info["sha256"] != hashlib.sha256(image.read_bytes()).hexdigest():
        raise ValueError(f"Unverified image for {name}")
    if info["package"] == "WLCSP49":
        usage = next(i for i in info["utilization"] if i["name"] == "IOB")
        if usage["total"] != 42 or 'IO_LOC "clk" B3;' not in (out / "pins.cst").read_text():
            raise ValueError("Physical WLCSP49 ball labels or capacity changed")
        route = json.loads((out / "post_pnr.json").read_bytes())["modules"]["top"]
        if route["cells"]["clk_IBUF_I"]["attributes"]["NEXTPNR_BEL"] != "X19Y0/IOBA":
            raise ValueError("B3 did not reach site IOT20A")
    return info["sha256"]


def check(cli):
    for code in ("GW1NS-LV4CS49C6/I5", "GW2A-18:GW2A-LV18LQ144C8/I7"):
        with tempfile.TemporaryDirectory(prefix="gowin-io-") as tmp:
            root = Path(tmp)
            base = run(cli, root, code, "default", "")
            for prop in ("PULL_MODE=DOWN", "DRIVE=4", "SLEW_RATE=SLOW"):
                port = "rst" if prop.startswith("PULL") else "led[0]"
                text = f'IO_PORT "{port}" IO_TYPE = LVCMOS33 {prop};\n'
                digest = run(cli, root, code, prop, text)
                if digest == base:
                    raise ValueError(f"No fuse change on {code} for {prop}")
                print(code, prop, digest, flush=True)
            text = ('IO_PORT "clk" IO_TYPE=LVCMOS33 PULL_MODE=NONE;\n'
                    'IO_PORT "led[0]" IO_TYPE=LVCMOS33 DRIVE=8 SLEW_RATE=FAST PULL_MODE=UP;')
            run(cli, root, code, "combined", text)
            run(cli, root, code, "input-drive", 'IO_PORT "rst" DRIVE=4;', False)
            run(cli, root, code, "conflict", 'IO_PORT "rst" PULL_MODE=UP PULL_MODE=NONE;', False)
            run(cli, root, code, "absent", 'IO_PORT "missing" PULL_MODE=UP;', False)
            if code.startswith("GW1NS"):
                run(cli, root, code, "wrong-package", 'IO_LOC "clk" H5;', False)
            print(code, "OK", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    check(parser.parse_args().cli.resolve())
