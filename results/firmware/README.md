# Processor labs

## PicoRV32 on the iCE40 HX8K Breakout

Choose **Lattice HX8K Breakout** in **New project** and select **RISC-V**. The CLI equivalent is below. Both include the C source, register access helpers, linker script, rebuild tool, Verilog ROM, CPU, top, board pins and testbench. The CPU source comes from [the existing benchmark](../../designs/rv32i_ecp5/picorv32.v). Keep the source notice when copying it.

    fpgaflow boards --create ice40hx8k cpu-lab riscv
    fpgaflow build cpu-lab --rebuild --seeds 1 -o cpu-out

Open the generated project in Studio. Run the testbench. The first fetch is at zero. The processor tests RAM and LED readback, then sends FPGAFlow followed by carriage return and newline. The testbench accelerates the UART divider and checks every frame. To run at the actual divider, open **Virtual FPGA**, select **Lattice HX8K Breakout** and load the top Verilog file. The CLI calls it demo.v. Keep boot_image.v and picorv32.v beside the top. Choose 100000 cycles/s, press Run and look for LED value 0xA5 and the serial message. Reset to restart.

| Byte address | Access | Purpose |
|---|---|---|
| 0x00000000 to 0x000003FF | Read | Little-endian instruction and constant ROM. Reset vector at zero |
| 0x00000400 to 0x000007FF | Read and write | 1 KiB RAM with byte enables. The first word holds the test pattern. The initial stack pointer is 0x800 and the stack grows down |
| 0x10000000 | Read and write | LED register in bits 7 to 0 |
| 0x10000004 | Write | UART byte in bits 7 to 0. A write waits while busy |
| 0x10000008 | Read | UART busy in bit 0 |

Unmapped reads return zero. Unmapped and ROM writes are ignored. A processor trap lights every LED. Failed register readback sets 0xEE. The UART uses 104 clocks per bit at 12 MHz. There is no C runtime, heap or operating system. Keep constants in ROM and initialize mutable data explicitly. The linker rejects programs larger than the ROM and sections that need startup copying or zeroing.

### Change the C program

Edit hello.c in your project and run **python build_rom.py** there. Reset the virtual board, reload the top and run again. The default testbench expects the original message and LED pattern. Update its expected bytes if you change either. The rebuild tool accepts --cc and --ld. It was tested using Ubuntu 24.04 Clang 18.1.3 and LLD 18 with RV32I, the ILP32 ABI, no relaxation and a fixed linker layout. The bundled ROM lets you start without installing a cross compiler.

The [build evidence](processor.json) records the seed, target, timing, utilization and hashes. The 111-byte program and HX8K implementation passed the boot test, the routed comparison and formal check. The post-route test covers 2,000 cycles. It cannot observe the full message at the hardware baud rate. The separate interactive test captures all ten bytes. No physical board was tested.

    python lib/firmware/rv32/build_rom.py --check
    python tests/firmware/check_processor.py --cli gui/target/release/fpgaflow.exe --work rv-run --check
    cargo test --manifest-path gui/Cargo.toml --bin fpgaflow-studio run_riscv_on_virtual_board -- --ignored

## Zynq-7000 software and PL register interface

The [Cortex-A9 probe](../../lib/firmware/zynq/probe.c) calls a [small register header](../../lib/firmware/zynq/pl.h) and expects a configured, accessible device-memory base address. Its companion [AXI4-Lite slave](../../lib/firmware/zynq/ff_pl_regs.v) has a read-only interface ID of 0x46465031 at offset 0 and an eight-bit LED register at offset 4. Unsupported offsets and writes to the ID register return SLVERR. The routine returns zero after successful readback, one for the wrong peripheral ID and two for a mismatched write.

The [software test](../../tests/firmware/check_zynq.py) compiles the function for a Cortex-A9 in ARM state with a soft-float ABI. It emulates a direct call with a prepared stack and a register window at 0x40000000. The test checks successful access, an ID mismatch without a write and faulty readback. It then replays the three successful transactions against the RTL. The [bus tests](../../tests/firmware/pl_tb.sv) cover address and data in both orders, simultaneous transfers, byte strobes, response backpressure, reset during an incomplete write and invalid offsets.

    python -m pip install unicorn==2.1.4
    python tests/firmware/check_zynq.py

This is a component-level test. The example address is a simulation choice. A real system must configure the processing system, clocks, resets, PL bitstream, interconnect, AXI protocol conversion and address mapping before calling the routine. Reading an unmapped address may fault. Consult [AMD UG585](https://docs.amd.com/r/en-US/ug585-zynq-7000-SoC-TRM/PL-AXI-Interface-Note) and the board design. A PL-only image does not supply a first-stage loader. Boot ROM, DDR bring-up and physical peripherals have not been validated.

## Versions and licenses

The firmware and simple register helpers in this project use the [project ISC license](../../LICENSE). The bundled PicoRV32 file carries its own ISC notice. Its precise revision is the copy tracked with the benchmark. [LLVM 18.1.3](https://github.com/llvm/llvm-project/blob/llvmorg-18.1.3/LICENSE.TXT) uses Apache-2.0 with LLVM exceptions. The ARM emulator uses [Unicorn 2.1.4](https://github.com/unicorn-engine/unicorn/tree/2.1.4) as a separately installed development dependency. The engine uses GPLv2. No vendor BSP, external HAL, LLVM binary or Unicorn library is embedded in these templates.
