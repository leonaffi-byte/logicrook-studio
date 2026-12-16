# GateMate EVB A1 preview

The **gatemate-evb** preset targets the Cologne Chip CCGM1A1 in FBGA324 on the evaluation board. The [device datasheet](https://colognechip.com/docs/ds1001-gatemate1-datasheet-latest.pdf#page=167), [board schematics](https://colognechip.com/docs/ds1003-gatemate1-evb-3v1-a1-schematics-latest.pdf#page=26) and [LiteX board mapping](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/colognechip_gatemate_evb.py) identify the package and wiring. The ten supported sites are the 10 MHz clock on IO_SB_A8, eight active-low LEDs on IO_EB_B1 to IO_EB_B8 and the active-low button on IO_EB_B0. The virtual panel runs without an external installation.

## Install and run

Keep LogicRook's bundled Yosys and its GateMate data together. Install [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build#installation) separately. Point FPGAFLOW_GATEMATE at its root before launching Studio or the CLI. If unset, the resolver tries the configured Gowin suite, then the bundled directory. The root must contain both tools under bin and share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin. The external executables and database are not bundled by this change. Review the [suite's component licenses](https://github.com/YosysHQ/oss-cad-suite-build), [nextpnr ISC license](https://github.com/YosysHQ/nextpnr/blob/main/COPYING) and [Project Peppercorn ISC license](https://github.com/YosysHQ/prjpeppercorn) before redistribution.

In Windows PowerShell, substitute your installation directory.

    $env:FPGAFLOW_GATEMATE = "F:\Tools\oss-cad-suite"
    fpgaflow boards --create gatemate-evb gate-test counter
    fpgaflow build gate-test --seeds 3 --rebuild -o gate-out

Choose the same board in **New project** for Studio. Run the generated testbench in Simulation. Use the supplied CCF file. The preview accepts one quoted Net and Loc assignment per line. The clock accepts the additional SCHMITT_TRIGGER=true setting. The build requires explicit assignments. Unsupported sites, conflicting assignments, reversed directions, auto-pins and unconstrained pins are rejected. A2 and third-party boards are outside this preview.

## Software evidence

The [records](builds.csv) use LogicRook Yosys 0.70+post 28ba3cb9 with synth_gatemate -luttree, nextpnr-himbaechel 0.11.1-164-g43d068fb and gmpack v1.15-2-g94b7d3f. Each of three starter testbenches passed in Icarus. All nine routed timing estimates exceeded 10 MHz. The selected configuration of each project produced a bitstream.

All three selected routes passed 2,000 cycles of comparison against the original RTL and formal equivalence against synthesis. At the default divider the first PWM duty change comes after 16,384 clocks. A [longer test](pwm.json) checked all eight LEDs against the RTL for 66,048 clocks and observed 388 transitions on LED 0.

The [routed model](../../gui/src/engine/gatemate/netlist.rs) decodes the cells produced by the [nextpnr packer](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/himbaechel/uarch/gatemate/pack_cpe.cc). It translates the LUT trees, carry chains, flip-flops, routing paths, buffers and I/O modes used by the examples into logic for Yosys with `+/gatemate/cells_sim.v`. In a packed two-stage adder the lower stage drives OUT1 and supplies carry to the upper stage. An unconnected LUT input is allowed only when its value cannot affect the result. Unknown modes or connected pins outside the model prevent verification.

A verified example returns exit code **0**. Missing verification returns **3**. The checks cover logic in the routed netlist. They do not decode the packed bitstream or test a physical board. Reported frequency is a tool estimate for the example. The resource table uses physical capacities reported by nextpnr. For internal cell counts without their own capacity, inspect route.report.json.

    python tests/nextpnr/check_preview_boards.py --family gatemate --cli gui/target/release/fpgaflow.exe --work gate-run
    python tests/nextpnr/check_preview_boards.py --family gatemate --cli gui/target/release/fpgaflow.exe --work gate-run --audit

Specify --iverilog and --vvp when they are outside PATH. The audit regenerates the starter files, replays all three testbenches and checks the reports against image hashes. Review gate-run/builds.csv before refreshing this folder.
