# System builder measurements

The [System builder](../../docs/guide/system.md) connects a RISC-V processor, memory, a console and your own hardware blocks. These [results](size.csv) are for its example project: the processor, the console and one block that fades eight LEDs. No physical board has run a system.

| Board | Build | Clock MHz | Estimated MHz | Logic use | Block RAM | Memory |
|---|---|---:|---:|---|---|---:|
| HX8K Breakout | Normal | 12 | 52.67 | 3374 of 7680 logic cells | 21 of 32 ICESTORM_RAM | 8 KB |
| HX8K Breakout | With analyzer | 12 | 60.93 | 4568 of 7680 logic cells | 23 of 32 ICESTORM_RAM | 8 KB |
| ULX3S | Normal | 25 | 73.89 | 3127 of 83640 TRELLIS_COMB | 19 of 208 DP16KD | 32 KB |
| ULX3S | With analyzer | 25 | 69.07 | 4077 of 83640 TRELLIS_COMB | 20 of 208 DP16KD | 32 KB |

All four builds met the clock and passed the 2,000-cycle comparison and the formal check. They use one seed, so a small difference in the clock estimate means little. The analyzer records 30 probes and 256 samples.

A program of 1 KB loads in 0.10 s at 115200 baud. Filling the memory takes 0.78 s on the HX8K and 3.09 s on the ULX3S. These times are calculated from the bytes on the line and the clocks per bit of the board. The simulated load agreed within 1%. The delay of a USB adapter adds to them.

## What the routed check does

Each routed netlist runs beside the source in one Icarus simulation, at the bit rate of the real board. Both get the same serial input. The serial output and the LED outputs must be equal on every clock.

The session starts the example program, identifies the system, types a key, loads another program and runs it. The text and every reply are compared with the expected ones. With the analyzer, the session also captures twice on the shared serial line, once while the program prints. Every sample must follow the previous one.

The loaded program tests interrupts. Its last step needs a test block that the example does not have, so it stops there with a fault, and the check expects this. Interrupts of a block and writes of single bytes to a block are covered by the source simulation and the formal check, not by this session.

To prove that the comparison works, the check also exchanges two bits of the memory in a copy of the HX8K netlist and requires a failure.

## Repeat the checks

Use an empty directory, a current CLI and the native toolchain with Icarus on the path. The routed run and the audit take about 75 minutes each on a 28-thread desktop. The last command also needs a [C compiler for RISC-V](../../docs/guide/system.md#change-the-c-program).

    python tests/system/check_system.py --work core-run --rtl
    python tests/system/check_system.py --work core-run --peripherals
    python tests/system/check_system.py --work core-run --joined
    python tests/system/check_system.py --work system-run --cli gui/target/release/fpgaflow.exe --routed
    python tests/system/check_system.py --work system-run --cli gui/target/release/fpgaflow.exe --audit

    python tests/system/check_system.py --work c-run --cli gui/target/release/fpgaflow.exe --c --cc clang

The first three test the processor system with its loader, the library blocks and the shared serial line in the source. The audit repeats the routed sessions on the saved netlists and compares the table. Refresh size.csv from system-run after changing the core, the example or the toolchain. `--c` compiles small C programs and runs them on the simulated processor.

A test on hardware should follow the [procedure for the analyzer](../scope/README.md#physical-validation): record the board, its revision and the hash of the exact image, then load a program and compare its text.
