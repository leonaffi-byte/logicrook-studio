"""Build the IP directory from the installed CLI and check it against measured exports."""
import argparse
from collections import defaultdict
import csv
import hashlib
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/ip"


# Historical trials used identical RTL before the inline ISC footer was added.
# Accept only the exact license suffix, never arbitrary comments or RTL edits.
ISC = (ROOT / "lib/ip/LICENSE").read_text(encoding="utf-8")
NOTICE = ("\n// SPDX-License-Identifier: ISC\n" +
          "".join(("// " + s).rstrip() + "\n" for s in ISC.splitlines())).encode()


def measured_hashes(rtl):
    assert rtl.endswith(NOTICE), "Exported HDL needs its ISC notice"
    return {hashlib.sha256(content).hexdigest() for content in (rtl, rtl[:-len(NOTICE)])}


def read(file):
    with (OUT / file).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def routed(cli):
    data = read("routed.csv")
    keys = {(r["board"], r["module"], r["variant"]):r for r in data}
    core_names = ["population_count", "fir_smoother", "signed_product"]
    assert len(data) == len(keys) == 24
    report = """
## Routed comparisons

Three cores offer an extra pipeline stage. Select the implementation above its preview or run the command below. The population counter variant adds a clock input. Adjust the receiving circuit's valid signal for the extra cycle. Use one implementation at a time because they share a module name.

    fpgaflow ip --export-pipelined fir_smoother piped-fir

The [route records](routed.csv) compare 24 designs over three seeds each. Each test uses identical board constraints, an input shift register and a registered LED output that folds every result bit into the board's LED bus. Each version accepts a sample every clock. Clock estimates are the median post-route Fmax of the whole harness over seeds 1 to 3. Latency counts registers inside the core. The listed area comes from the selected implementation and includes the harness. The CSV includes separate carry, ALU, register, DSP and I/O counts where reported. Compare within each row only.

| Target | Core | Stages | Median MHz | Change | Area unit | Area |
|---|---|---|---|---:|---|---|
"""
    with tempfile.TemporaryDirectory() as folder:
        for core in core_names:
            target = Path(folder) / core
            subprocess.run([cli, "ip", "--export-pipelined", core, target],
                           stdout=subprocess.DEVNULL, check=True)
            expected = ROOT / "lib/ip/pipelined" / (core+".v")
            assert (target / (core+".v")).read_bytes() == expected.read_bytes()
    for bid in ["ice40hx8k", "ulx3s", "tang9", "basys3"]:
        for core in core_names:
            a,b = (keys[bid,core,variant] for variant in ("default", "pipelined"))
            for item in [a,b]:
                assert item["formal"] == item["simulation"] == "pass"
                assert item["vectors"] == "2048" and item["timing"] == "met"
                path = ROOT / "lib/ip" / ("pipelined" if item == b else "") / (core+".v")
                assert item["rtl_sha256"] in measured_hashes(path.read_bytes())
                assert float(item["median_mhz"]) == sorted(float(item[f"seed_{i}_mhz"]) for i in range(1,4))[1]
            assert int(a["stages"])+1 == int(b["stages"])
            assert a["pins_sha256"] == b["pins_sha256"] and a["area_unit"] == b["area_unit"]
            change = 100*(float(b["median_mhz"])/float(a["median_mhz"])-1)
            report += (f"| {bid} | [{core}](../../lib/ip/pipelined/{core}.v) | "
                       f"{a['stages']} to {b['stages']} | {a['median_mhz']} to {b['median_mhz']} | "
                       f"{change:+.1f}% | {a['area_unit']} | {a['area']} to {b['area']} |\n")
    return report+"""
Both the population counter and FIR benefited from the extra register in these runs. Splitting the product improved the HX8K result. The default product ran faster on the other three targets. On Basys 3 the split product occupied two DSP48E1 blocks and the original occupied one. Always measure the integrated design before switching.

Each implementation passes a separate 2048-sample Icarus scoreboard including signed extremes, a restart and a deterministic sequence. LogicRook also compares the routed design against RTL and checks formal equivalence of the implementation. These results are estimates for the exact board targets. No board measurements are included.

    python tests/ip/route_catalog.py --cli gui/target/release/fpgaflow.exe --work ip-routes
    python tests/ip/route_catalog.py --cli gui/target/release/fpgaflow.exe --work ip-routes --audit

Use a new work directory for each measurement. The audit rechecks the sources, bitstream hashes, seed coverage and simulation. Copy the audited routed.csv into results/ip and run the report generator again.
"""


def generate(cli):
    family_rows = read("mapping.csv")
    checks = read("checks.csv")
    mapping = {(r["module"], r["family"]): r for r in family_rows}
    reports = {r["module"]: r for r in checks}
    assert len(mapping) == len(family_rows) == 400
    assert len(reports) == len(checks) == 100
    families = ["ice40", "ecp5", "gw1n", "xc7"]
    summary = defaultdict(list)
    listing = subprocess.check_output([cli, "ip"]).decode("utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        destination = Path(tmp) / "ip"
        subprocess.run([cli, "ip", "--export-all", destination], check=True, stdout=subprocess.DEVNULL)
        for line in listing.splitlines():
            key, category, description = line.split(None, 2)
            rtl = (destination / (key + ".v")).read_bytes()
            digests = measured_hashes(rtl)
            row = reports[key]
            assert row["sha256"] in digests, f"Stale measurements for {key}"
            assert row["simulation"] == row["generic_synthesis"] == "pass"
            for family in families:
                assert mapping[key, family]["sha256"] in digests
                # Bit replication is pure routing. It can need zero primitive cells.
                assert mapping[key, family]["cells"] or key == "rgb565_expand"
            if category == "Configurable":
                path = "../../gui/src/wizards.rs"
            else:
                path = f"../../lib/ip/{key}.v"
                assert (OUT / path).read_bytes().replace(b"\r\n", b"\n") == rtl.replace(b"\r\n", b"\n")
            summary[category].append(f"| [{key}]({path}) | {description} |")
    assert len(listing.splitlines()) == len(reports)
    index = """# Portable IP library

**The exported HDL uses the [ISC license](../../lib/ip/LICENSE).** You can use the 100 cores and the three pipelined variants in commercial hardware. Keep the copyright and permission notice when copying the code. LogicRook Studio and its generator implementation use [MPL 2.0](../../LICENSE).

Open **IP catalog** in Studio or run the CLI. See [how to configure and use a core](../../docs/guide/design.md#add-a-core-or-a-memory-image).

    fpgaflow ip
    fpgaflow ip timing
    fpgaflow ip --export signed_product my-multiplier
    fpgaflow ip --export-all library

Each of the 100 names below exports a distinct Verilog module. The first eight use Studio's parameter editor. The others are source templates. Configure clocks, resets, widths and rates for your circuit. Check assumptions about input synchrony, latency, overflow and backpressure in the source.

## Measurements

[Simulation and generic synthesis](checks.csv) records the SHA-256 of each tested module. Measurements made before the inline ISC notice was added retain their original hashes. The report builder verifies the exact notice and checks the measured RTL byte for byte. [Family mapping](mapping.csv) lists primitive counts for standalone Yosys synthesis for iCE40, ECP5, GW1N and Xilinx 7-series. These are technology mapping results before placement. LUTs, carry cells, DSPs and memories have different capacities on different families. Counts cannot establish a speedup, timing closure or operation on hardware.

For example, the default dual-port RAM uses one SB_RAM40_4K on iCE40, one DP16KD on ECP5, one DPX9B on GW1N and one RAMB18E1 on 7-series. A blank cell list for rgb565_expand means the tool implemented the bit replication as direct wiring. The iCE40 pass targets the generic family and does not enable device-specific DSP options.

Icarus runs directed tests on the exported Verilog. Tests include known CRC check values, negative arithmetic, reset sequences and serial loopback. Some timing parameters are shortened for simulation. Yosys uses the exported defaults. Tests cover selected inputs and configurations. Simulate the actual circuit and verify the target reports before deployment.

### Repeat the checks

Run these commands from the repository root with Icarus, vvp and Yosys on the path. The recorded mapping uses Yosys 0.71+243, revision f67048a5f. The family script records raw cell types and leaves out top-level pads where supported.

    python tests/ip/check_catalog.py --cli gui/target/release/fpgaflow.exe --report checks.csv
    python tests/ip/map_catalog.py --cli gui/target/release/fpgaflow.exe --report mapping.csv
    python scripts/report_ip.py --cli gui/target/release/fpgaflow.exe --check

Compare the new CSVs with the committed files. When updating the catalog, review the measurements, replace the two files in results/ip and regenerate the directory without the check flag.
"""
    index += routed(cli)
    for category, rows in summary.items():
        index += f"\n## {category} ({len(rows)})\n\n| Module | Function |\n|---|---|\n"
        index += "\n".join(rows) + "\n"
    return index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    page = OUT / "README.md"
    content = generate(args.cli)
    if args.check:
        if content != page.read_text(encoding="utf-8"):
            raise SystemExit("Update the IP directory with scripts/report_ip.py")
    else:
        page.write_bytes(content.encode())
