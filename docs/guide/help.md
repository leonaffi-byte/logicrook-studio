# Troubleshooting and glossary

Start with the first failing stage. Keep a copy of the project, exact target, tool version and report before experimenting. A clean copy of a built-in example helps separate installation problems from project-specific errors.

## Installation and project problems
<!-- topics: setup databases devices projects editor layout -->

| Symptom | What to do |
|---|---|
| Security warning on first launch | Release binaries are currently unsigned. On Windows SmartScreen choose **More info → Run anyway**; on macOS allow the app in Privacy & Security after verifying the archive against `SHA256SUMS.txt`. |
| Toolchain missing | Run `fpgaflow doctor`. Check **Settings → Toolchain**, the sibling tool folder and any `FPGAFLOW_TOOLCHAIN` override. |
| Database unavailable or no download button | Confirm the release version. Choose [Install from file](setup.md#install-chip-data) with the matching pack. |
| A device is missing | Clear family and search filters, then enable Show unsupported. Check the exact part and package in `fpgaflow devices --long`. |
| Device settings revert | Save pending `design.cfg` edits, then change the target again. Confirm the folder is writable. |
| Missing module after adding a file | Refresh Files, check the case of the module name and include the file in `SRCS`. Look for duplicate basenames. |
| Results or Files vanished | Exit F11 focus, widen the window, use Ctrl+1 or Ctrl+2, or reset the editor layout in Appearance. |

## Simulation and implementation problems
<!-- topics: simulation waveforms lint console pins constraints ip build objectives timing verification cache system -->

| Symptom | Next check |
|---|---|
| No messages after F7 | Open Problems and Output with Ctrl+J. Clear filters and check the lint tools. |
| Simulation runs forever | Stop it, add a finish condition to the testbench or set a VHDL stop time. |
| Waveform empty or full of `x` | Check dump scope, time range, clock edges and reset. Confirm the intended testbench was compiled once. [Inspect signals](simulation.md#read-a-waveform). |
| Analyzer does not connect or capture | Follow the [list of analyzer messages](simulation.md#when-a-capture-does-not-work). |
| A C program does not compile, load or run | Follow the [list of System messages](system.md#fix-a-problem). |
| Stimulus only | Supply a test with expected values. See [the counter exercise](projects.md#write-a-self-checking-test). |
| Invalid or occupied pin | Match the package and port spelling, including bus indices. Resolve conflicts, apply and save. Check converter warnings. |
| PLL cannot meet the request | Confirm input clock, family, legal output range and divider solution. Review reset and lock handling. |
| An output floats in the source, but the build refuses it | See [Let a pin float](design.md#let-a-pin-float) for forms that work. |
| Objective disabled | Confirm ECP5, Xilinx 7-series (Artix-7, Spartan-7, Kintex-7, Zynq-7000 PL) or Gowin and the native toolchain. Effort changes placement trials independently. |
| Simulation check skipped on Windows | Icarus Verilog 13 (bundled on Windows) requires signals to be declared before use. Declare wires/regs above their first reference and rebuild. |
| Timing missed | Identify the failing domain and inspect [the critical path](analysis.md#trace-a-timing-miss). Keep the original target for comparisons. |
| Check mismatch or proof inconclusive | Inspect the first failing sample, initialization, unsupported primitives and logs. On 7-series, check [register startup](build.md#check-register-startup) before the first mismatch. Keep the failing report. A skipped check leaves the result unverified. |
| Unexpectedly short build | Look for restored or reused stages. Force a fresh build with Ctrl+Shift+B. |
| Programmer or serial port not detected | Install `openFPGALoader`, `iceprog` or `ecpprog` on `PATH`, close other serial terminals and check OS [USB drivers and serial ports](delivery.md#usb-drivers-and-serial-ports). |

## Sharing a failure
<!-- topics: reports export program cli -->

Include a minimal reproducer, version, platform, family, exact device and package, clock, source language, objective, effort and seed count. Record the command or Studio steps, expected behavior, actual verdict and first relevant diagnostic. Include the testbench for a simulation issue and the constraint file for a routing issue. Use **Copy excerpt** when available. Remove sensitive data and machine-specific paths before sharing.

If programming is unavailable, first check that a current image exists for the selected target. Review the [programmer prerequisites](delivery.md#hardware-workflow-and-limits). No hardware is needed for the other tutorials.

## Glossary
<!-- topics: build timing waveforms pins verification -->

| Term | Meaning |
|---|---|
| RTL | Register-transfer level. The source describes state and the logic between registers. |
| Top | The module or entity that forms the outside of the design. |
| Synthesis | Translating HDL into device primitives (LUTs, flip-flops, RAMs, DSPs) connected in a netlist. |
| Place & route (PnR) | Assigning each synthesized primitive to a physical site on the chip and wiring the connections between them. |
| Constraints | Files (PCF, LPF, PDC, XDC, CST, CCF, QSF, SDC) that bind top-level ports to physical pins, I/O voltages and clock frequencies. |
| Testbench | A non-synthesizable HDL module that drives inputs into your design during simulation and checks the outputs. |
| LUT / FF | Lookup table for logic / flip-flop for a bit of state. |
| BRAM / DSP | Dedicated memory / arithmetic blocks. |
| PLL | Phase-locked loop used to derive clocks. |
| Package | Physical part variant that defines pin locations. |
| Netlist | Components and their interconnections after synthesis or routing. |
| Seed | Starting choice for a placement trial. |
| Fmax / slack | Estimated maximum clock frequency / time left before a requirement is missed. |
| Hold violation | Data arriving at a capturing register too soon after the active clock edge. Lowering the clock frequency alone does not fix it. |
| Tri-state (`z`) | High-impedance output state where a pin floats instead of driving 0 or 1, used for bidirectional or shared buses. |
| VCD | Value Change Dump. A timestamped recording of changing signals. |
| Firmware | The C program that runs on a processor in the FPGA. |
| Bitstream | Configuration data for a specific FPGA implementation. |
| Equivalence | Agreement between compared models under the stated assumptions. |
