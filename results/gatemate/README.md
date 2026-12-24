# GateMate EVB A1 and dual-die A2 preview

The **gatemate-evb** preset targets the Cologne Chip CCGM1A1 in FBGA324 on the evaluation board. The [device datasheet](https://colognechip.com/docs/ds1001-gatemate1-datasheet-latest.pdf#page=167), [board schematics](https://colognechip.com/docs/ds1003-gatemate1-evb-3v1-a1-schematics-latest.pdf#page=26) and [LiteX board mapping](https://github.com/litex-hub/litex-boards/blob/9a5961a645f9933d8e36d4e41c268bbf9f836734/litex_boards/platforms/colognechip_gatemate_evb.py) identify the package and wiring. The ten preset sites are the 10 MHz clock on IO_SB_A8, eight active-low LEDs on IO_EB_B1 to IO_EB_B8 and the active-low button on IO_EB_B0. The virtual panel runs without an external installation.

## Install and run

Keep LogicRook's bundled Yosys and its GateMate data together. Install [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build#installation) separately. Point FPGAFLOW_GATEMATE at its root before launching Studio or the CLI. If unset, the resolver tries the configured Gowin suite, then the bundled directory and the [local suite discovery paths](../gowin/README.md#local-tools-for-all-318-order-codes). The suite must contain nextpnr-himbaechel and gmpack under bin and a matching share/nextpnr/himbaechel/gatemate/chipdb-CCGM1A1.bin or chipdb-CCGM1A2.bin. The external executables and database are not bundled by this change. Review the [suite's component licenses](https://github.com/YosysHQ/oss-cad-suite-build), [nextpnr ISC license](https://github.com/YosysHQ/nextpnr/blob/main/COPYING) and [Project Peppercorn ISC license](https://github.com/YosysHQ/prjpeppercorn) before redistribution.

In Windows PowerShell, substitute your installation directory.

    $env:FPGAFLOW_GATEMATE = "F:\Tools\oss-cad-suite"
    fpgaflow boards --create gatemate-evb gate-test counter
    fpgaflow build gate-test --seeds 3 --rebuild -o gate-out

Choose the same board in **New project** for Studio. Run the generated testbench in Simulation. Use the supplied CCF file. The preview accepts one quoted Net and Loc assignment per line. The clock accepts the additional SCHMITT_TRIGGER=true setting. The build requires explicit assignments. Unsupported sites, conflicting assignments, reversed directions, auto-pins and unconstrained pins are rejected. The EVB preset is limited to A1.

## Custom A1 projects

Set BOARD=custom in design.cfg to use all 162 FBGA324 sites. Without that line A1 retains the EVB restrictions. Select CLK and FREQ explicitly. IO_SB_A5 through IO_SB_A8 feed the clock selector. Banks EA, EB, WA, WB, WC, NA, NB, SA and SB each have A0 through A8 and B0 through B8. Check the board configuration circuit before using shared WA pins. See [DS1001](https://colognechip.com/docs/ds1001-gatemate1-datasheet-latest.pdf), November 2026, pages 20 and 165.

    Net "clk" Loc = "IO_SB_A6" | SCHMITT_TRIGGER=false | PULLUP=true;
    Net "d" Loc = "IO_EA_A0" | PULLDOWN=true;
    Net "q[0]" Loc = "IO_EA_B0" | DRIVE=9 | SLEW=FAST;

Use DRIVE values 3, 6, 9 or 12 and FAST or SLOW slew for outputs. Input options accept true or false. The checks compare requested properties and physical GPIO and IOSEL locations with the routed JSON. They cannot establish bank voltage, electrical performance or board safety. Bidirectional pads and tri-state outputs use separate resolved nets with weak external stimulus in simulation. Formal checks compare data, enables and read paths. The bidirectional simulation excluded 1% of output samples where the reference RTL was unknown.

The [A1 examples](features.csv) exercise all 162 sites in one design, all four clock choices across the suite, a 9 by 9 product mapped to LUTs and carry logic, and initialized 2048 by 8, 2048 by 10 and 4096 by 10 memories. For padded 8-bit words, the proof ignores a disconnected write mask only if the gold mask is zero and neither read port has a consumer for that lane in either netlist. The decoder accepts one 20K half or a 40K block with synchronous port A writes and port B reads of equal width on one clock. ECC, cascading, two independent memories in one block and extra output registers remain outside this model. The proof compares modes and initialization exactly. For arbitrary common read values it checks the clocks, enables, addresses, masks and data that determine future contents. Unknown modes prevent verification.

The static PLL example uses PLL0, CLK0, a 10 MHz IO_SB_A8 reference and 50 MHz output in SPEED mode. See [the exact instantiation](../../tests/nextpnr/check_gatemate.py). The decoder checks all packed parameters, the reference path and disabled controls. Simulation supplies an ideal fivefold clock to the RTL and routed models. Formal checks compare configuration, reference and downstream logic with a common clock signal. Lock, phase, jitter, startup, analog behavior and dynamic control are unverified. No hard multiplier model is claimed.

    python tests/nextpnr/check_gatemate.py --cli gui/target/release/fpgaflow.exe --features feature-run

The [Cyclone V instructions](../cyclonev/README.md#extended-designs) include the companion tests and injected faults.

## CCGM1A2 in FBGA324

Use a project with `DEVICE=CCGM1A2`, `PACKAGE=FBGA324`, a top module and a clock frequency. The dual-die flow uses the A2 graph and the A2 device argument. Provide the actual board's CCF file. The A1 EVB preset does not describe A2 board wiring.

    Net "clk" Loc = "IO_SB_A8" | SCHMITT_TRIGGER=true;
    Net "out_a" Loc = "IO_WC_A2";
    Net "out_b" Loc = "IO_EA_B8";

This preview uses IO_SB_A8 as the clock input. Data inputs and outputs may use GPIO banks EA, EB, NB, SA and WC. See the [GPIO allocation guide](https://www.colognechip.com/docs/ug1004-gatemate1-a2-gpio-allocation-latest.pdf#page=7) and [Peppercorn package map](https://github.com/YosysHQ/prjpeppercorn/blob/94b7d3f/gatemate/chip.py#L218). These banks have a single die connection. The other shared sites, bank WA and bidirectional data are unsupported. Electrical settings were exercised on A1 only. Check board wiring and electrical compatibility separately.

    python tests/nextpnr/check_gatemate.py --cli gui/target/release/fpgaflow.exe

The [counter trials](counter.csv) use the same RTL and 10 MHz target on both parts. The EB mapping drives outputs in one bank. The split mapping uses all five GPIO banks, including sites on both dies. The A1 EVB preset refuses this second pinout. A2 passed 2,000 routed simulation cycles and formal equivalence on both mappings. The routed model includes the [CPE Y2 and X/Y routing muxes](https://github.com/YosysHQ/prjpeppercorn/blob/94b7d3f/gatemate/die.py#L3601).

The A2 image check verifies the two device paths, die directions, configuration writes, status commands and header and payload CRCs using the [Peppercorn framing](https://github.com/YosysHQ/prjpeppercorn/blob/94b7d3f/libgm/src/Bitstream.cpp). The two images contained 183 and 319 commands. This check cannot establish that the encoded logic is correct. The installed gmunpack v1.15-2-g94b7d3f matched the checked Peppercorn head. Splitting the stream into two die paths failed both with the original commands and with single-die path and status framing. The Windows executable exited with 0xC0000005 after CMD_CHG_STATUS even for the A1 control. Image readback remains unverified. Neither image has been tried on hardware.

## A1 software evidence

The [records](builds.csv) use LogicRook Yosys 0.70+post 28ba3cb9 with synth_gatemate -luttree, nextpnr-himbaechel 0.11.1-164-g43d068fb and gmpack v1.15-2-g94b7d3f. Each of three starter testbenches passed in Icarus. All nine routed timing estimates exceeded 10 MHz. The selected configuration of each project produced a bitstream.

All three selected routes passed 2,000 cycles of comparison against the original RTL and formal equivalence against synthesis. At the default divider the first PWM duty change comes after 16,384 clocks. A [longer test](pwm.json) checked all eight LEDs against the RTL for 66,048 clocks and observed 388 transitions on LED 0.

The [routed model](../../gui/src/engine/gatemate/netlist.rs) decodes the cells produced by the [nextpnr packer](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/himbaechel/uarch/gatemate/pack_cpe.cc). It translates the LUT trees, carry chains, flip-flops, routing paths, buffers and I/O modes used by the examples into logic for Yosys with `+/gatemate/cells_sim.v`. In a packed two-stage adder the lower stage drives OUT1 and supplies carry to the upper stage. An unconnected LUT input is allowed only when its value cannot affect the result. Unknown modes or connected pins outside the model prevent verification.

A verified example returns exit code **0**. Missing verification returns **3**. The checks cover logic in the routed netlist. They do not decode the packed bitstream or test a physical board. Reported frequency is a tool estimate for the example. The resource table uses physical capacities reported by nextpnr. For internal cell counts without their own capacity, inspect route.report.json.

    python tests/nextpnr/check_preview_boards.py --family gatemate --cli gui/target/release/fpgaflow.exe --work gate-run
    python tests/nextpnr/check_preview_boards.py --family gatemate --cli gui/target/release/fpgaflow.exe --work gate-run --audit

Specify --iverilog and --vvp when they are outside PATH. The audit regenerates the starter files, replays all three testbenches and checks the reports against image hashes. Review gate-run/builds.csv before refreshing this folder.

## Source fingerprints

SHA-256 of the inputs used for the package map and routed decoder, in file order.

- [DS1001, November 2026](https://colognechip.com/docs/ds1001-gatemate1-datasheet-latest.pdf) 3634D568A26BA6894637805C1533507C2BB779AD619CECB58A3005E4D6D940CF
- [Peppercorn gatemate](https://github.com/YosysHQ/prjpeppercorn/tree/94b7d3f8b92e49ff820b752d6cb90ad8e426ccc5/gatemate)
    - chip.py 2F5135793CC8C1F5180B45D802F3C244550607156B39E51B903BE31A59A805D6
    - die.py 2757FBFD38A3BF4EAF4660D3B3FEC25576A699459B9718D0A42DB5541C326877
- [nextpnr GateMate](https://github.com/YosysHQ/nextpnr/tree/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/himbaechel/uarch/gatemate)
    - pack_bram.cc F4676CB5AF351E5133AE4FF25B722E8263D0AD16C6F76017391A16C1C7AB8B9B
    - ccf.cc 6997E8FA17BDABF83218C0C15DEBD35A861829C51B330714531A96232E858C7B
    - pack_io.cc B11E905C63736896F3C49914978013045B47F16684F28F422FE5C105F46398CA
    - pll.cc C879DE814C57963D2BEE765955577A03C0061B22BE6B07C521CB0EAE6A2CCA80
    - pack_clocking.cc 2FEBD581434666FCA576F8F5EE5F4678E0290B1DC22EE0343379AFDBA17A9E52
