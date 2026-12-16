"""Run the ARM routine in Unicorn and replay the MMIO requests against the AXI RTL."""
import argparse
from pathlib import Path
import subprocess
import tempfile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_CPU_ARM_CORTEX_A9

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "lib/firmware/zynq"
BASE = 0x40000000
ID = 0x46465031


def emulate(code, device, faulty=False):
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A9)
    emu.mem_map(0x10000, 0x10000)
    emu.mem_map(BASE, 4096)
    emu.mem_write(0x10000, code)
    emu.mem_write(BASE, device.to_bytes(4, "little"))
    emu.reg_write(UC_ARM_REG_SP, 0x20000)
    emu.reg_write(UC_ARM_REG_R0, BASE)
    emu.reg_write(UC_ARM_REG_LR, 0x11000)
    log = []

    def mmio(cpu, access, address, size, value, _):
        assert size == 4 and address in (BASE, BASE + 4)
        if access == UC_MEM_READ:
            if faulty and address == BASE + 4:
                cpu.mem_write(address, bytes(4))
            value = int.from_bytes(cpu.mem_read(address, size), "little")
        log.append((int(access != UC_MEM_READ), address - BASE, value))

    emu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, mmio, begin=BASE, end=BASE+4095)
    emu.emu_start(0x10000, 0x11000, count=256)
    assert emu.reg_read(UC_ARM_REG_PC) == 0x11000
    return emu.reg_read(UC_ARM_REG_R0), log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="clang-18")
    parser.add_argument("--objcopy", default="llvm-objcopy-18")
    parser.add_argument("--arm-bin", type=Path, help="Use a separately compiled probe .text")
    parser.add_argument("--iverilog", default="iverilog")
    parser.add_argument("--vvp", default="vvp")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        if args.arm_bin:
            code = args.arm_bin.read_bytes()
        else:
            subprocess.run([args.cc, "--target=arm-none-eabi", "-mcpu=cortex-a9", "-marm",
                            "-mfloat-abi=soft", "-Oz", "-ffreestanding", "-Wall", "-Werror",
                            "-c", SRC / "probe.c", "-o", "probe.o"], cwd=p, check=True)
            subprocess.run([args.objcopy, "-O", "binary", "--only-section=.text",
                            "probe.o", "probe.bin"], cwd=p, check=True)
            code = (p / "probe.bin").read_bytes()
        status, trace = emulate(code, ID)
        assert status == 0 and trace == [(0, 0, ID), (1, 4, 165), (0, 4, 165)]
        assert emulate(code, 0) == (1, [(0, 0, 0)])
        assert emulate(code, ID, True)[0] == 2
        (p / "trace.txt").write_bytes("".join(f"{op} {addr:x} {data:x}\n"
                                             for op, addr, data in trace).encode())
        subprocess.run([args.iverilog, "-g2012", "-s", "pl_tb", "-o", "test.vvp",
                        SRC / "ff_pl_regs.v", HERE / "pl_tb.sv"], cwd=p, check=True, timeout=30)
        subprocess.run([args.vvp, "test.vvp"], cwd=p, check=True, timeout=30)


if __name__ == "__main__":
    main()
