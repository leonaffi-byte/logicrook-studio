# Logic analyzer measurements

There are two analyzers. The [live analyzer](#live-analyzer) is attached to any iCE40 or ECP5 design by the Analyzer page. The [starter project](#starter-project) is an eight-probe analyzer in source form for every UART preset. Neither has captured from a physical board.

## Live analyzer

[Try it on the virtual board](../../docs/guide/simulation.md#look-inside-a-running-design). The [results](live.csv) compare a normal and a debug build of the counter project with seed 1. The debug build has 30 probes and 256 samples.

| Board | Clock MHz | Normal to debug MHz | Logic use | Additional block RAM |
|---|---:|---:|---|---|
| iCEstick | 12 | 194.72 to 83.52 | 36 to 1180 logic cells | 2 ICESTORM_RAM |
| HX8K Breakout | 12 | 172.15 to 73.56 | 39 to 1185 logic cells | 2 ICESTORM_RAM |
| ULX3S | 25 | 298.60 to 89.10 | 43 to 1097 TRELLIS_COMB | 1 DP16KD |

All six images met the clock and passed the 2,000-cycle comparison and the formal check. Each routed debug netlist then ran a complete serial session in Icarus at the divider of the real board: identify, set a trigger, arm, capture, set another trigger, arm and capture again. Its outputs equaled the RTL on every clock. A separate decoder checked all samples against the counter. The check also exchanges two probe wires in a copy of the iCEstick netlist and requires a failure.

The cost grows mostly with the number of probes, because every probe has its own trigger. Clock estimates cover the whole design and cannot predict the effect on another design. The iCEBreaker and ECP5 Evaluation Board pins come from their documentation and are untested.

Use an empty directory, a current CLI and the native toolchain with Icarus on the path. The routed run takes about 20 minutes.

    python tests/nextpnr/check_live_scope.py --work core-run --rtl
    python tests/nextpnr/check_live_scope.py --work core-run --cli gui/target/release/fpgaflow.exe
    python tests/nextpnr/check_live_scope.py --work live-run --cli gui/target/release/fpgaflow.exe --routed
    python tests/nextpnr/check_live_scope.py --work live-run --cli gui/target/release/fpgaflow.exe --audit

The first command simulates the capture core alone. The second checks both file formats. The audit repeats the simulations on the saved netlists and compares the table. Refresh live.csv from live-run after changing the core.

## Starter project

[Try the analyzer](../../docs/guide/simulation.md#capture-signals-with-the-logic-analyzer) or open the [simulated iCEstick packet](icestick.ffs) in Studio.

The [routed results](scope.csv) compare a counter driving LEDs and the TX pin with the same counter connected to the analyzer. Clock, reset logic, counter and board constraints match. A single seed measures this particular circuit. The reference does not serialize data. The difference includes the capture controller, buffer, trigger and UART. Clock estimates are for the entire design. They cannot predict the timing cost of attaching probes to a different design.

| Board | Clock MHz | Reference to capture MHz | Logic use | Additional block RAM |
|---|---:|---:|---|---|
| iCEstick | 12 | 277.80 to 102.26 | 19 to 201 logic cells | 1 ICESTORM_RAM |
| ULX3S | 25 | 364.30 to 139.47 | 21 to 382 TRELLIS_COMB | 1 DP16KD |
| Tang Nano 9K | 27 | 235.96 to 96.14 | 10 to 257 LUT4 | 1 BSRAM |
| Basys 3 | 100 | 419.29 to 223.36 | 13 to 206 LUT sites | 0 reported, distributed memory |

All eight generated images met the requested clocks and passed the 2,000-cycle post-route comparison and formal equivalence checks. For each of the four analyzers, an additional Icarus simulation runs the routed model at its board divider until the entire 267-byte UART frame has arrived. It compares every byte with the corresponding RTL capture. The table records the routed Verilog SHA-256 for each analyzer. The 12 RTL simulations also exercise pre-trigger limits of zero and 255, wrap and overrun. The Studio test checks the waveform at the trigger. There has been no physical capture.

## Analyzer starters on all UART boards

All [33 UART presets](uart.csv) produced the expected 267-byte frame in RTL simulation. Each test uses the preset clock and default transmitter divider. An independent receiver samples a start bit, eight data bits and a stop bit at 115,200 baud. The KC705 test drives complementary clock inputs. The reader verifies the checksum, period, trigger, overrun flag and every counter sample. Each run also rejects a corrupted checksum and a changed trigger sample with a recomputed checksum. Identical captures on boards with the same clock are expected.

These tests cover the generated logic. Only the four boards in the table above also have a routed packet comparison. A serial adapter, wiring and the physical oscillator still need a bench test.

## Tang Nano 9K RAM

The [decoder](../../gui/src/engine/gowin/bsram.rs) accepts zero-initialized SPX9 in 2048 by 9 mode with bypass output, normal writes, block select zero, OCE high and asynchronous reset held inactive. It checks every initialization word and reverses the scalar port naming used by [nextpnr](https://github.com/YosysHQ/nextpnr/blob/43d068fb38303d5b03f6c03e438f70b33508784c/himbaechel/uarch/gowin/pack_bsram.cc). The [simulation model](../../gui/src/engine/gowin/sp9.v) follows [Gowin UG285](https://cdn.gowinsemi.com.cn/UG285E.pdf). A floating ninth data bit is permitted only if its read output has no consumers. The original routing file stays unchanged.

The formal check compares the surrounding logic with arbitrary shared RAM outputs and proves equality of inputs, clocks, data, address and controls. It assumes identical configured blocks have identical behavior. It cannot prove a silicon implementation of the block itself. The test below mutates seven routed connections independently and requires a SAT counterexample for each change.

## Reproduce

Use an empty directory and a current CLI. Put Icarus and vvp on the path or specify --iverilog and --vvp. To test all UART starters without any place-and-route tools, run these two commands. The second compares a new run against the saved CSV.

    python tests/nextpnr/check_scope.py --cli gui/target/release/fpgaflow.exe --work uart-run --all-uarts
    python tests/nextpnr/check_scope.py --cli gui/target/release/fpgaflow.exe --work uart-run --all-uarts --audit

Refresh uart.csv from uart-run when the generator, UART data or board list changes. To compare implementation costs on the four boards, also install the iCE40, ECP5, Gowin and OpenXC7 tools.

    python tests/nextpnr/check_scope.py --cli gui/target/release/fpgaflow.exe --work scope-run
    python tests/nextpnr/check_scope.py --cli gui/target/release/fpgaflow.exe --work scope-run --audit
    cargo test --manifest-path gui/Cargo.toml --bin fpgaflow-studio scope_to_viewer -- --ignored
    python scripts/read_scope.py --raw scope-run/icestick/capture.ffs --check-demo icestick test.ffs

To run the RAM fault tests in PowerShell, point them at the selected routed netlist and synthesis JSON.

    $env:FPGAFLOW_SCOPE_TANG = (Resolve-Path scope-run/tang9/scope/out).Path
    cargo test --manifest-path gui/Cargo.toml --lib gowin::bsram -- --include-ignored

The audit regenerates the HDL, reruns the RTL and routed UART simulations and checks the routed reports, hashes and recorded table. Refresh scope.csv and icestick.ffs from that directory when changing the analyzer.

## Test the serial listener without hardware

On Linux or WSL with pySerial installed, the [serial test](../../tests/nextpnr/check_scope_port.py) connects the actual `--port` reader to a private pseudo-terminal. It injects noise and a damaged frame before sending a valid frame in pieces. The first command uses the included iCEstick recording. The second uses the four simulation recordings generated above.

    python3 tests/nextpnr/check_scope_port.py
    python3 tests/nextpnr/check_scope_port.py --work scope-run

With pySerial 3.5 under Ubuntu 24.04 in WSL the listener recovered all 267 bytes for iCEstick, ULX3S, Tang Nano 9K and Basys 3. This checks framing, recovery and saved bytes. The pseudo-terminal does not simulate electrical signaling or enforce the baud rate.

## Physical validation

Use a matching board revision with a confirmed UART connection. Create a stock analyzer project for that preset. Record the tester, board model and revision, tool versions, clock configuration and SHA-256 of the exact image. Before programming it, open a listener at 115200 8N1. For an iCEstick on COM4 use the following command.

    python scripts/read_scope.py --port COM4 --check-demo icestick physical.ffs

A valid frame has a correct checksum, a trigger at sample 64, no overrun, the declared period from the preset and all 256 expected counter samples starting at 0x10. The period is metadata. Measuring the actual frequency requires an independent reference. A valid frame with unexpected data is saved for diagnosis and the command returns an error. Preserve the file with the hardware record. A successful replay of a simulation file cannot establish physical operation.
