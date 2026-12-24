#!/usr/bin/env python3
"""Real, vendor-free Studio CLI smoke builds. Install the associated open tools first."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
CASES = {
    "ICE65L04F-LCB132C": ("top", "open-ice65/counter.pcf", "bin", ["open-ice65/counter.v"]),
    "XC2S50-TQ144": ("top", "open-virtex/xc2s50-tq144.pcf", "bit", ["open-virtex/top.v"]),
    "XC2S50E-TQ144": ("top", "open-virtex/xc2s50e-tq144.pcf", "bit", ["open-virtex/top.v"]),
    "XC4VLX25-FF668": ("top", "open-virtex4/blocks.pcf", "bit", ["open-virtex5/blocks.v"]),
    "XC5VLX110T-FF1136": ("top", "open-virtex5/blocks.pcf", "bit", ["open-virtex5/blocks.v"]),
    "XC5202-PC84": ("top", "open-xc4k/registered.pcf", "bin", ["open-xc4k/registered.v"]),
    "PEEL18CV8P-10": ("top", "open-spld/peel18.pcf", "jed", ["open-spld/peel.v"]),
    "XC6SLX4-TQG144-2": ("top", "open-spartan/samples/xc6slx9_tqg144.ucf", "bit",
                         ["open-spartan/samples/top.v", "open-spartan/samples/counter_core.v"]),
    "PAL16L8-5PC": ("top", "open-pal/16l8.pcf", "jed", ["open-pal/l8.v"]),
    "PAL20R8-5PC": ("top", "open-pal/20r8.pcf", "jed", ["open-pal/r8.v"]),
    "EP4CE22F17C7": ("top", "open-ep4/pins.tsv", "rbf", ["open-ep4/ring80.v"]),
    "GAL16VP8B-15LJ": ("top", "open-gal/16vp8.pcf", "jed", ["open-gal/top.v"]),
    "GAL18V10B-10LJ": ("top", "open-gal/18v10.pcf", "jed", ["open-gal/top.v"]),
    "GAL20VP8B-15LJ": ("top", "open-gal/20vp8-plcc28.pcf", "jed", ["open-gal/top.v"]),
    "PALCE22V10H-10JC": ("top", "open-gal/ce22v10-plcc28.pcf", "jed", ["open-gal/top.v"]),
    "GAL26CLV12D-5LJ": ("top", "open-gal/26cv12-plcc28.pcf", "jed", ["open-gal/top.v"]),
    "ATF22LV10C-10JU": ("top", "open-gal/22v10-plcc28.pcf", "jed", ["open-gal/top.v"]),
    "ATF1508AS-10JU84": ("top", "open-atf15/plcc84.pcf", "jed", ["open-atf15/registered.v"]),
    "EPM240T100C5": ("counter", "open-maxv/counter.pins", "pof", ["open-maxv/counter.v"]),
    "5M240ZT100C5": ("counter", "open-maxv/counter.pins", "pof", ["open-maxv/counter.v"]),
    "XCR3064XL-VQ44": ("top", "open-xpla/xcr3064xl-vq44.pcf", "jed", ["open-xpla/top.v"]),
    "XC9572-PC84": ("top", "open-pld/xc9572-pc84.pcf", "jed", ["open-pld/top.v"]),
    "XC95144XV-TQ100": ("top", "open-pld/xc95144xv-tq100.pcf", "jed", ["open-pld/top.v"]),
    "XC9572XL-VQ44": ("top", "open-pld/xc9572xl-vq44.pcf", "jed", ["open-pld/top.v"]),
    "LC4064V-5TN100C": ("top", "open-lc4k/wide.pcf", "jed", ["open-lc4k/wide.v"]),
    "LC4032V-5TN44C": ("top", "open-lc4k/t44.pcf", "jed", ["open-lc4k/top.v"]),
    "ATF1502AS-10JU44": ("top", "open-atf15/plcc44.pcf", "jed", ["open-atf15/top.v"]),
    "ATF1504AS-10JU44": ("top", "open-atf15/plcc44.pcf", "jed", ["open-atf15/top.v"]),
    "XA2C32A-6-VQ44": ("top", "openfpga/coolrunner.pcf", "jed", ["openfpga/xor.v"]),
    "XC7VX485TFFG1158-1": ("top", "open-xc7/counter-ffg1158.xdc", "bit", ["open-xc7/counter.v"]),
    "EP4CE22F17I7": ("top", "open-ep4/leds.tsv", "rbf", ["open-ep4/counter.v"]),
    "EOS3CLF512-WRN42": ("bram", "quicklogic/examples/bram.pcf", "bit", ["quicklogic/examples/bram.v"]),
    "EOS3FF512-WRN42": ("initbram", "quicklogic/examples/initbram.pcf", "bit",
                        ["quicklogic/examples/initbram.v"]),
    "EOS-S3-PU64": ("mult", "quicklogic/examples/mult.pcf", "bit", ["quicklogic/examples/mult.v"]),
    "EOS3CF512-PDN64": ("lutrom", "quicklogic/examples/lutrom.pcf", "bit", ["quicklogic/examples/lutrom.v"]),
    "EOS3FF512-PDN64": ("counter", "quicklogic/examples/counter.pcf", "bit", ["quicklogic/examples/counter.v"]),
    "ATF16V8B-15PU": ("top", "open-gal/16v8.pcf", "jed", ["open-gal/top.v"]),
    "GAL20V8B-10LP": ("top", "open-gal/20v8.pcf", "jed", ["open-gal/top.v"]),
    "ATF22V10C-10PU": ("top", "open-gal/22v10.pcf", "jed", ["open-gal/top.v"]),
    "GAL20RA10B-10LP": ("top", "open-gal/20ra10.pcf", "jed", ["open-gal/top.v"]),
    "EP4CE22F17C6": ("top", "open-ep4/leds.tsv", "rbf", ["open-ep4/counter.v"]),
    "XC2C32A-6-VQ44": ("top", "openfpga/coolrunner.pcf", "jed", ["openfpga/xor.v"]),
    "XC2C64A-7-VQ44": ("top", "open-xc2c/xc2c64a-7-vq44.pcf", "jed", ["open-xc2c/top.v"]),
    "XC3S200-FT256": ("top", "open-spartan3/xc3s200-ft256.pcf", "bit", ["open-spartan3/top.v"]),
    "XC3S50AN-TQG144": ("top", "open-spartan3/xc3s50an-tqg144.pcf", "bit", ["open-spartan3/top.v"]),
    "XC3S700A-FG484": ("top", "open-spartan3/xc3s700a-fg484.pcf", "bit", ["open-spartan3/top.v"]),
    "XC2V1000-FG256": ("top", "open-virtex2/xc2v1000-fg256.pcf", "bit", ["open-virtex2/top.v"]),
    "XC2VP30-FF896": ("top", "open-virtex2/xc2vp30-ff896.pcf", "bit", ["open-virtex2/top.v"]),
    "XC3SD1800A-CS484": ("top", "open-spartan3/xc3sd1800a-cs484.pcf", "bit", ["open-spartan3/top.v"]),
    "XC4VFX12-SF363": ("top", "open-virtex4/xc4vfx12-sf363.pcf", "bit", ["open-virtex4/top.v"]),
    "XC5VLX30-FF324": ("top", "open-virtex5/xc5vlx30-ff324.pcf", "bit", ["open-virtex5/top.v"]),
    "XC6VLX240T-FF1156": ("top", "open-virtex6/blocks.pcf", "bit", ["open-virtex5/blocks.v"]),
    "XQ6VLX130T-RF784": ("top", "open-virtex6/xq6vlx130t-rf784.pcf", "bit", ["open-virtex6/top.v"]),
    "XC7VX690T-FFG1761": ("top", "open-virtex7/blocks.pcf", "bit", ["open-virtex5/blocks.v"]),
    "XC7V585T-FFG1761": ("top", "open-virtex7/hr.pcf", "bit", ["open-virtex7/small.v"]),
    "XC6SLX25-FTG256": ("top", "open-spartan6/xc6slx25-ftg256.pcf", "bit", ["open-spartan6/top.v"]),
    "XC6SLX25T-CSG324": ("top", "open-spartan6/blocks.pcf", "bit", ["open-virtex5/blocks.v"]),
    "XC6SLX150T-FGG900": ("regs", "open-spartan6/regs.pcf", "bit", ["open-spartan6/regs.v"]),
    "XA6SLX100-FGG484": ("clocks", "open-spartan6/clocks.pcf", "bit", ["open-spartan6/clocks.v"]),
    "SLG46140V": ("top", "openfpga/registered.pcf", "txt", ["openfpga/registered.v"]),
    "SLG46620V": ("top", "openfpga/greenpak.pcf", "txt", ["openfpga/xor.v"]),
    "EPM3064ATC44-10": ("ctr", "open-intel/ctr.tsv", "pof", ["open-intel/ctr.v"]),
    "EPM7128EQC100-20": ("bus", "open-intel/bus.tsv", "pof", ["open-intel/bus.v"]),
    "10CL016YU256I7G": ("gray", "open-intel/gray.tsv", "rbf", ["open-intel/gray.v"]),
    "10CL016YU256C8G": ("gray", "open-intel/gray.tsv", "rbf", ["open-intel/gray.v"]),
    "LFD2NX-17-8MG121C": ("top", "open-lattice/counter.pdc", "bit", ["quartus/counter.v"]),
    "XC3S250E-CP132-4": ("top", "open-spartan/samples/xc3s250e_cp132.ucf", "bit",
                        ["open-spartan/samples/top.v", "open-spartan/samples/counter_core.v"]),
    "XC6SLX9-TQG144-2": ("top", "open-spartan/samples/xc6slx9_tqg144.ucf", "bit",
                         ["open-spartan/samples/top.v", "open-spartan/samples/counter_core.v"]),
    "XC6SLX9-TQG144-3": ("top", "open-spartan/samples/xc6slx9_tqg144.ucf", "bit",
                         ["open-spartan/samples/top.v", "open-spartan/samples/counter_core.v"]),
    "XC7VX485TFFG1761-2": ("top", "open-xc7/counter.xdc", "bit", ["open-xc7/counter.v"]),
}

HEAVY = ("XC7VX485T", "10CL", "LFD2NX", "EOS")


def build(cli, part, tmp):
    top, pins, ext, sources = CASES[part]
    folder = tmp / part
    cmd = [cli, "build", "--native", "--device", part, "--top", top, "--constraints",
           "results/" + pins, "-o", folder, *("results/" + f for f in sources)]
    if top == "lutrom":
        cmd.extend(["--no-clock", "--extra", "results/quicklogic/examples/lutrom.hex"])
    elif part.startswith("EOS"):
        cmd.extend(["--clock", "clk", "--freq", "20"])
    if part.startswith("LFD2NX"):
        cmd.extend(["--seeds", "2"])
    if part.startswith("XC3S250E"):
        cmd.extend(["--opt-goal", "area", "--seeds", "2", "--prom-bin"])
    if part == "XC6SLX9-TQG144-3":
        cmd.extend(["--effort", "high", "--seed", "3", "--seeds", "1",
                    "--startup-clk", "JtagClk", "--prom-bin"])
    start = time.monotonic()
    r = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       timeout=360)
    if r.returncode != 3 or not (folder / "bitstream.json").exists():
        print(part, "FAIL", r.returncode, r.stdout.decode(errors="replace")[-1200:], flush=True)
        return False
    report = json.loads((folder / "bitstream.json").read_bytes())
    data = (folder / ((top + "." if part.startswith("EOS") else "design.") + ext)).read_bytes()
    assert report["verdict"] == "Unverified" and report["part"] == part
    assert data and report["sha256"] == hashlib.sha256(data).hexdigest()
    if part.startswith("EOS"):
        result = json.loads((folder / "result.json").read_bytes())
        assert result["exported"] and not result["undecoded_blocks"]
        # The image has no RAM contents, so the build must deliver them and say so.
        notes = " ".join(report["notices"])
        if top == "initbram":
            ram = (folder / "initbram_ram.mem").read_bytes()
            assert hashlib.sha256(ram).hexdigest() == result["sha256"]["initbram_ram.mem"]
            assert "initbram_ram.mem" in notes and result["ram_init_words"] == 512
        else:
            assert "_ram.mem" not in notes and not (folder / f"{top}_ram.mem").exists()
        if top in ("bram", "mult"):
            block = "PB-RAM" if top == "bram" else "PB-MULT"
            assert result["blocks"][block] == 1, result["blocks"]
    elif (folder / "result.json").exists():
        result = json.loads((folder / "result.json").read_bytes())
        assert result["timing_met"] and result["exported"]
        assert result["startup_clk"] == report["settings"]["startup_clk"]
        prom = folder / "design.bin"
        if "--prom-bin" in cmd:
            payload = prom.read_bytes()
            assert len(payload) == int(result["bitstream_header"]["e_len"]) > 0
            assert payload == data[-len(payload):]
            assert hashlib.sha256(payload).hexdigest() == result["prom_bin_sha256"] == report["prom_sha256"]
        else:
            assert not prom.exists() and "prom_sha256" not in report
        if part == "XC6SLX9-TQG144-3":
            assert result["effort"] == "high" and result["startup_clk"] == "JtagClk"
            assert result["cor_register"] == "0x3d02"
            assert result["seed_search"]["selected_seed"] == 3
        else:
            assert result["startup_clk"] == "Cclk"
    elif part.startswith("10CL016"):
        info = json.loads((folder / "design.json").read_bytes())
        assert info["certificate"] == "c10lp strict" and info["source_known_cycles"] > 0
    elif part == "EP4CE22F17C7":
        summary = json.loads((folder / "summary.json").read_bytes())
        assert len(summary["lab_sites"]) >= 5 and summary["clock_tree_proven"]
    elif part == "ATF22LV10C-10JU":
        summary = json.loads((folder / "summary.json").read_bytes())
        assert summary["package"] == "PLCC28" and summary["pins"] != summary["logical_pins"]
    elif part.startswith("ATF1508"):
        summary = json.loads((folder / "summary.json").read_bytes())
        assert summary["registers"] == [10] and summary["combinations"] == 16
    elif part.startswith("ATF15"):
        summary = json.loads((folder / "summary.json").read_bytes())
        assert summary["registers"] == [5] and summary["output_enables"] == {"4": [1]}
        assert summary["combinations"] == 32
    elif part.startswith(("5M", "EPM240")):
        summary = json.loads((folder / "summary.json").read_bytes())
        assert summary["readback"]["vectors"] > 0 and summary["readback"]["proof"] == "passed"
    elif part.startswith("SLG"):
        summary = json.loads((folder / "summary.json").read_bytes())
        assert summary["equivalence"] == "proved"
        assert any("proved" in msg for msg in report["notices"])
    elif top == "bus":
        assert json.loads((folder / "design.json").read_bytes())["tristate_pins"] == 3
    print(part, len(data), report["sha256"][:12], f"{time.monotonic() - start:.1f}s", flush=True)
    return True


def contents_from_a_file(cli, tmp):
    """A memory file and an include beside the source give the same image as the same contents in the source."""
    part, folder = "XC5VLX110T-FF1136", tmp / "my core"
    folder.mkdir()
    head, tail = (ROOT / "results/open-virtex5/blocks.v").read_text(encoding="utf-8").split("  initial begin", 1)
    tail = tail.split("  end\n", 1)[1]
    words = [i * 40503 & 0xffff for i in range(1024)]
    (folder / "rom.hex").write_text("\n".join(f"{w:04x}" for w in words))
    (folder / "names.vh").write_text('`define ROM "rom.hex"\n')
    listed = "\n".join(f"mem[{i}] = 16'h{w:04x};" for i, w in enumerate(words))
    (folder / "file.v").write_text('`include "names.vh"\n' + head + 'initial $readmemh(`ROM, mem);\n' + tail)
    (folder / "list.v").write_text(head + "initial begin\n" + listed + "\nend\n" + tail)
    images = []
    for name in ("file", "list"):
        out = tmp / f"contents {name}"
        r = subprocess.run([cli, "build", "--native", "--device", part, "--top", "top", "--constraints",
                            "results/open-virtex5/blocks.pcf", "-o", out, folder / f"{name}.v"],
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=360)
        assert r.returncode == 3, r.stdout.decode(errors="replace")[-1200:]
        images.append((out / "design.bit").read_bytes())
    assert images[0] == images[1], "a memory file gives another image"
    print("memory file and include: same image as the contents in the source", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cli", type=Path, required=True)
    p.add_argument("--only", action="append", choices=CASES, default=[])
    p.add_argument("--jobs", type=int, default=2, help="light builds at once (default 2)")
    args = p.parse_args()
    cli = args.cli.resolve(strict=True)
    failed = []
    with tempfile.TemporaryDirectory(prefix="lr open cli ") as tmp:
        # Use known-good HDL and UCF for the package. The refusal must be
        # about the speed grade, even if the local Silinx kit is missing.
        _, pins, _, sources = CASES["XC6SLX9-TQG144-3"]
        invalid = Path(tmp) / "invalid-grade"
        r = subprocess.run([cli, "build", "--native", "--device", "XC6SLX9",
                            "--part", "XC6SLX9-TQG144-4", "--top", "top",
                            "--constraints", "results/" + pins, "-o", invalid,
                            *("results/" + f for f in sources)], cwd=ROOT, capture_output=True)
        assert r.returncode not in (0, 3) and not invalid.exists()
        assert b"matching exact part" in r.stderr + r.stdout, r
        for part in ["10M50DA", "XC2C32A", "10CL016YU256I9G"]:
            folder = Path(tmp) / part
            r = subprocess.run([cli, "build", "--native", "--device", part, "--top", "top",
                                "--constraints", "results/openfpga/coolrunner.pcf",
                                "results/openfpga/xor.v", "-o", folder], cwd=ROOT, capture_output=True)
            assert r.returncode not in (0, 3) and not folder.exists(), part
        if not args.only:
            contents_from_a_file(cli, Path(tmp))
        parts = args.only or list(CASES)
        # Router databases for these need several GB. Never run two together.
        heavy = [p for p in parts if p.startswith(HEAVY)]
        with ThreadPoolExecutor(max(1, args.jobs)) as pool, ThreadPoolExecutor(1) as single:
            jobs = {p: (single if p in heavy else pool).submit(build, cli, p, Path(tmp)) for p in parts}
            for part, job in jobs.items():
                try:
                    good = job.result()
                except Exception as error:
                    print(part, "FAIL", repr(error), flush=True)
                    good = False
                if not good:
                    failed.append(part)
    if failed:
        raise SystemExit(f"failed: {failed}")


if __name__ == "__main__":
    main()
