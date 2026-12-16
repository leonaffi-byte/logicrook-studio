"""Elaborate the default IP catalog into the block editor's port definitions."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "lib/ip/ports.json"


def ports(module):
    raw = module["ports"]
    clock = "clk" if "clk" in raw else None
    reset = "sync_high" if "rst" in raw else "async_high" if "arst_in" in raw else None
    result = dict(clock=clock, reset=reset, inputs=[], outputs=[])
    for name, port in raw.items():
        if name in ("clk", "rst"):
            assert port["direction"] == "input" and len(port["bits"]) == 1
            continue
        assert port["direction"] in ("input", "output")
        assert not port.get("offset") and not port.get("upto")
        result[port["direction"] + "s"].append(
            dict(name=name, width=len(port["bits"]), signed=bool(port.get("signed"))))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--yosys", default="yosys")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "rtl"
        subprocess.run([args.cli, "ip", "--export-all", folder], check=True,
                       stdout=subprocess.DEVNULL)
        files = sorted(folder.glob("*.v"))
        script = "read_verilog -sv " + " ".join(p.name for p in files) + "; proc; write_json ports.json"
        subprocess.run([args.yosys, "-q", "-p", script], cwd=folder, check=True)
        modules = json.loads((folder / "ports.json").read_bytes())["modules"]
        assert set(modules) == {p.stem for p in files}
        entries = [json.dumps(name) + ": " + json.dumps(ports(modules[name])) for name in sorted(modules)]
        data = "{\n  " + ",\n  ".join(entries) + "\n}\n"
    if args.check:
        if OUT.read_text(encoding="utf-8") != data:
            raise SystemExit("Stale block definitions. Regenerate with scripts/graph_ports.py")
    else:
        OUT.write_bytes(data.encode())
    print(len(entries), "catalog interfaces checked")


if __name__ == "__main__":
    main()
