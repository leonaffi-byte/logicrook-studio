"""Check the exported PicoRV32 lab, its C boot image and a clean board build."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    parser.add_argument("--check", action="store_true", help="Compare the checked-in result")
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(parents=True)
    project = work / "processor"
    cli = args.cli.resolve()
    subprocess.run([cli, "boards", "--create", "ice40hx8k", project, "riscv"], check=True)
    for name in ("boot_image.v", "hello.c", "board.h", "build_rom.py", "link.ld"):
        assert (project / name).read_bytes() == (ROOT / "lib/firmware/rv32" / name).read_bytes()
    assert (project / "picorv32.v").read_bytes() == (ROOT / "designs/rv32i_ecp5/picorv32.v").read_bytes()
    subprocess.run([args.iverilog, "-g2012", "-s", "tb_demo", "-o", work / "test.vvp",
                    *sorted(project.glob("*.v"))], check=True, timeout=60)
    run = subprocess.run([args.vvp, work / "test.vvp"], stdout=subprocess.PIPE, check=True, timeout=60)
    assert b"FPGAFlow" in run.stdout and b"PASS: boot" in run.stdout
    out = work / "out"
    subprocess.run([cli, "build", project, "--seeds", "1", "--rebuild", "-o", out],
                   check=True, timeout=300)
    result = json.loads((out / "flow.json").read_bytes())
    assert result["verdict"] == "Verified" and result["timing"]["state"] == "met"
    assert result["check"]["state"] == result["formal"]["state"] == "pass"
    assert not result["reused"] and result["selected_seed"] == 1
    assert hashlib.sha256((out / "design.bin").read_bytes()).hexdigest() == result["sha256"]
    record = {k: result[k] for k in ("device", "package", "selected_seed", "timing",
                                     "utilization", "verdict", "sha256")}
    record["boot_rom_sha256"] = hashlib.sha256((project / "boot_image.v").read_bytes()).hexdigest()
    data = json.dumps(record, indent=2, sort_keys=True) + "\n"
    (work / "processor.json").write_bytes(data.encode())
    if args.check:
        assert record == json.loads((ROOT / "results/firmware/processor.json").read_bytes())
    print("Boot ROM, RAM, MMIO, UART, timing, implementation and bitstream hash checked")


if __name__ == "__main__":
    main()
