# LogicRook implementation roadmap

The order is 1, 2, 3, 4, 5, 7, 6. Each phase below distinguishes what can be used today from the work that remains. A survey result, a pin map, a simulator model, a successful route and a test on physical hardware answer different questions. No physical hardware has been tested here.

## 1. Board discovery and virtual FPGA

The [ranked survey](../results/boards/README.md) covers 122 board lines. The top 50 are visible in New project and through the CLI. All 50 have a **Simulate** button. The 70 build presets cover 60 distinct board lines, including 33 of the top 50. The other 17 have simulation-only profiles. Counting different chips and revisions gives 87 named panels. A generic interactive FPGA is available separately.

The [virtual board tutorial](guide/simulation.md#try-a-virtual-board) covers switches, buttons, LEDs, supported displays, UART output and VCD capture. The build matrix covers 64 Blinky designs, 33 UART Hello designs and 16 additional VHDL and SystemVerilog builds. All virtual panels have been exercised with Icarus. A preset declares only the pins it uses. Before publishing hardware measurements, record a tester, exact board revision, bitstream hash and observed behavior.

## 2. Portable IP

The [IP catalog](../results/ip/README.md) has 100 editable modules, including eight generators. Use the Studio Library and CLI to export the same Verilog. Simulation, generic synthesis and family mapping are separate checks. The [routed comparison](../results/ip/README.md) measures extra pipeline stages on three cores across four families. All 24 versions have simulation, three place-and-route seeds and implementation checks. Select the alternate stage per design in Studio or the CLI. A faster clock can require more logic, another DSP or a longer latency.

## 3. Remaining boards and simulation

KC705, Red Pitaya and ZC706 now use differential clock inputs. ZC706 needs its 156.25 MHz user clock. Both MicroZed sizes use a specific Rev.4 carrier. Their [board notes](../results/boards/README.md#validation-and-limits) explain which oscillators and I/O were tested in software. DE10-Nano, DE1-SoC, DE0-CV, DE0-Nano-SoC and DE10-Standard have Cyclone V preview profiles. The [17 simulation-only boards](../results/boards/README.md#simulation-only) still need compatible Intel, older Spartan or UltraScale+ tools or platform integration for hardware builds. No physical constraints are generated for those models.

The [virtual board](guide/simulation.md#connect-a-custom-design) accepts multi-file Verilog, SystemVerilog and synthesizable VHDL through GHDL. Name the ports or add an optional UART, SPI loopback, I2C byte store, pixel sink, synchronous RAM or GPIO connector. Simulation tests cover full transactions, malformed transfers, a 64 by 48 pixel frame, and mixed-language UART output on KC705. These models are independent of physical connector wiring.

## 4. Logic analyzer

The [Analyzer page](guide/simulation.md#look-inside-a-running-design) attaches a live analyzer to iCE40 and ECP5 designs. It records up to 32 named bits and 4096 samples, and changes triggers over the UART without a new build. [Routed netlists for three boards](../results/scope/README.md#live-analyzer) reproduced the RTL in two captures each. The same page captures from the virtual board. Other families, several clocks in one capture and a JTAG link are not supported.

The [starter analyzer](guide/simulation.md#capture-signals-with-the-logic-analyzer) records eight probes, a configurable masked trigger and 0 to 255 pre-trigger samples. Studio reads the same 267-byte packet from virtual UART or a binary capture. All [33 UART presets](../results/scope/uart.csv) reproduced the stock counter packet in simulation at the board clock with an independent 115,200 baud receiver. [Four routed board comparisons](../results/scope/README.md) measure the RAM and clock costs. All eight reference and instrumented designs passed implementation checks, including Tang Nano 9K with its single-port memory. All four analyzer netlists reproduced the complete serial packet. The hardware milestone is open until a physical board sends a correct trace.

## 5. Graphical design

[Studio Diagram](guide/design.md#wire-a-block-diagram) has the 100 default catalog interfaces and a versioned, single-clock graph. The CLI shares the validator and exporter. The [comparison](../tests/ip/check_graph.py) elaborates all 100 IPs, checks the counter example against 4,096 cycles of reference behavior and builds a Basys 3 example with implementation checks. Graph version 1 excludes feedback and multiple clock domains.

## 7. Family expansion

The [GateMate preview](../results/gatemate/README.md) supports CCGM1A1 and CCGM1A2 in FBGA324. The EVB preset selects A1. A2 needs its own CCF. Two A2 counters passed routed simulation, formal equivalence and configuration CRC checks. Blinky, counter and PWM each passed an RTL test, three routing runs and both routed simulation and formal equivalence on the selected route. [Cyclone V](../results/cyclonev/README.md) supports 417 order codes through external nextpnr-mistral. Mixed logic designs for 55 image ID and package combinations passed routed simulation and formal checks. Five Terasic boards have dedicated presets. Fifteen testbenches and 45 routes produced 15 RBF images. All 15 selected images passed routed simulation and formal equivalence with the updated pin-state exporter. The timing model omits speed grades and there has been no physical test. Longer comparisons also checked PWM at the original clock divider on GateMate EVB A1 and DE10-Standard. Each preview has installation instructions and a repeatable software audit.

## 6. Processors and firmware

The [System builder](guide/system.md) connects PicoRV32, memory, GPIO, PWM, UART, SPI, I2C and your own Verilog blocks on the HX8K Breakout and the ULX3S. It names every register in C, compiles the program and loads it over the serial line without a new build. The [routed netlists of both boards](../results/system/README.md) ran complete sessions, with and without the analyzer. Other boards, external memory, a debugger and several bus masters are not supported. The hardware milestone is open until a physical board runs a loaded program.

The [processor labs](../results/firmware/README.md) include a PicoRV32 starter with rebuildable C firmware on the iCE40 HX8K Breakout. The boot test checks RAM, LEDs and UART. Studio can run the same image on the virtual board. The separate Zynq-7000 example exercises Cortex-A9 register accesses in emulation and replays them against the PL model. It assumes a configured processor, clock and interconnect. Boot, DDR and physical peripheral validation require hardware.

[Additional open implementations](../results/native/README.md) cover 4,846 targets across 533 models through `build --native`. These routes use different software checks, and all exports remain unverified. The existing EOS-S3 driver is also available through this command.

## Where to update the project

| Change | Authoritative files | Checks and documentation |
|---|---|---|
| Board ranking | [Survey snapshot](../lib/board_survey.tsv) | [Board report generator](../scripts/report_boards.py), New project and CLI |
| Board variant, pins or polarity | [Presets](../lib/boards.tsv), [simulation only](../lib/virtual_boards.tsv), [panel wiring](../lib/virtual_io.tsv) | [Build matrix](../tests/nextpnr/check_board_projects.py), virtual tests and board report |
| Simulator, adapters and instruments | [Window and session](../gui/src/virtual_fpga.rs), [generated testbench](../gui/src/virtual_fpga/panel.rs), [adapters](../gui/src/virtual_fpga/adapter.rs) and [models](../lib/sim/panel.sv) | [Virtual tutorial](guide/simulation.md), screenshot capture and tests |
| IP source, generator or name | [Fixed modules](../lib/ip/index.rs), [generators](../gui/src/wizards.rs), [shared library](../gui/src/ip.rs) | [Vectors](../tests/ip/vectors.json), [simulation](../tests/ip/check_catalog.py), [mapping](../tests/ip/map_catalog.py), [routing](../tests/ip/route_catalog.py) and [directory](../scripts/report_ip.py) |
| Capture and UART transport | [Buffer](../lib/debug/ff_scope.v), [starter and decoder](../gui/src/scope.rs), [Tang memory model](../gui/src/engine/gowin/bsram.rs) | [Serial and routing checks](../tests/nextpnr/check_scope.py), [virtual serial port](../tests/nextpnr/check_scope_port.py), [measurements](../results/scope/README.md) and waveform guide |
| Live analyzer | [Core](../lib/debug/ff_live_scope.v), [settings, protocol and client](../gui/src/scope), [debug build](../gui/src/engine/scope_build.rs), [page](../gui/src/scope_ui.rs) | [Core, file and routed checks](../tests/nextpnr/check_live_scope.py), [measurements](../results/scope/README.md#live-analyzer) and analyzer guide |
| Diagram | [Graph](../gui/src/graph.rs), [editor](../gui/src/graph_ui.rs), [interfaces](../lib/ip/ports.json) | [Port extraction](../scripts/graph_ports.py), [simulation and build](../tests/ip/check_graph.py) and diagram guide |
| GateMate A1 and A2 | [Parts](../lib/gatemate.tsv), [tools and CCF](../gui/src/engine/gatemate.rs), [routed model](../gui/src/engine/gatemate/netlist.rs) | [Implementation check](../tests/nextpnr/check_preview_boards.py), [installation and evidence](../results/gatemate/README.md) |
| Family-level synthesis | [Native engine](../gui/src/engine/synthesis.rs), [Studio](../gui/src/synth_ui.rs) | [34 mapping configurations](../results/synthesis/README.md) |
| External bitstreams | [Native engine](../gui/src/engine/vendor.rs), [Studio](../gui/src/vendor_ui.rs) | [Driver status](../results/bitstreams/README.md), [Quartus](../results/quartus/README.md), [EOS-S3](../results/quicklogic/README.md) |
| Lattice order codes | [Package resolver](../gui/src/engine/lattice_parts.rs) | [52 counter builds](../results/lattice-parts/README.md) |
| Cyclone V | [Parts](../lib/cyclonev.tsv), [QSF and pad checks](../gui/src/engine/cyclonev.rs), [routed model](../gui/src/engine/cyclonev/netlist.rs) | [Tool setup](../scripts/build_mistral.py), [implementation and audit](../results/cyclonev/README.md) |
| System builder | [Core, loader and blocks](../lib/system), [description, generator, compiler and loader](../gui/src/system), [build](../gui/src/engine/system_build.rs), [page](../gui/src/system_ui.rs) | [Core, block, C and routed checks](../tests/system/check_system.py), [measurements](../results/system/README.md) and [tutorial](guide/system.md) |
| Processors | [Soft core and firmware](../lib/firmware/rv32), [Zynq PL interface](../lib/firmware/zynq), [templates](../gui/src/workspace.rs) | [Boot and build](../tests/firmware/check_processor.py), [register replay](../tests/firmware/check_zynq.py), [lab guide](../results/firmware/README.md) |
| UI and guide | [Guide catalog](guide/tools/catalog.py), [capture views](guide/tools/capture.rs) | [Maintenance map](guide/map.md) and [update workflow](guide/maintain.md) |
