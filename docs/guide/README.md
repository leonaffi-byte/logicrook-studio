# LogicRook Studio handbook

LogicRook Studio brings HDL editing, simulation, IP, verification and FPGA implementation into one workspace. [Compare Studio with other FPGA tools](../comparison.md) to choose a workflow for your board.

Start with a virtual board, or build for supported Lattice, AMD/Xilinx 7-series and Gowin devices. GateMate A1 and A2 and 417 Cyclone V order codes also have preview builds. See [additional builds with open tools](cli.md#build-with-open-tools) for exact packages and required software. For other families, [map your design to a netlist](cli.md#synthesize-for-a-device) or [build a bitstream with external tools](cli.md#build-a-bitstream-with-external-tools). You can run the simulator and export a bitstream for a build preset without connecting hardware.

**[Start the FIR walkthrough](first-build.md)** for a complete first run. For a new design, try [creating a project and writing a self-checking test](projects.md). Open [the offline handbook](index.html) from disk for full-text search, page navigation and full-size screenshots. On GitHub, follow the Markdown links below.

![Projects with four built-in examples and the toolchain status](images/projects.png)

*Begin with the Toolchain panel on the right. Choose an editable example on the left. The number of examples depends on whether you have a release bundle or a source checkout.*

## Find a task
<!-- topics: setup projects editor simulation build reports pins program cli artix xilinx gowin boards panel ip processors system waveforms -->

| I want to… | Go to |
|---|---|
| Run a board without hardware and record a waveform | [Virtual board walkthrough](simulation.md#try-a-virtual-board) |
| Find a development board or check the Top 50 | [Board presets](projects.md#find-a-development-board) |
| Build a small RISC-V computer with your own hardware blocks and C program | [System builder](system.md) |
| Run C firmware on a virtual FPGA | [PicoRV32 starter and Zynq register example](projects.md#run-firmware-without-a-board) |
| Watch internal signals of a running design | [Analyzer](simulation.md#look-inside-a-running-design) |
| Add a small analyzer to your source on any UART board | [Logic analyzer](simulation.md#capture-signals-with-the-logic-analyzer) |
| Wire a counter to a display and export the Verilog | [Block diagram](design.md#wire-a-block-diagram) |
| Choose, configure or export a module | [IP library](design.md#add-a-core-or-a-memory-image) |
| Install the tools, choose a family or fix a missing database | [Setup and devices](setup.md) |
| Look up Xilinx 7-series parts or package pins | [Artix-7](setup.md#artix-7-with-openxc7) · [Spartan-7, Kintex-7 and Zynq-7000 PL](setup.md#spartan-7-kintex-7-and-zynq-7000) |
| Build for Gowin or check DSP timing | [Gowin setup](setup.md#gowin-with-oss-cad-suite) · [GW5A-25A filter](build.md#try-a-gw5a-25a-filter) |
| Follow one design through simulation, implementation and export | [First build](first-build.md) |
| Start from a board template, import RTL or understand `design.cfg` | [Projects and files](projects.md) |
| Find a symbol, fix a diagnostic, change pane contrast or restore a layout | [Editor and shortcuts](editor.md) |
| Assign pins, convert constraints, generate a PLL or initialize memory | [Constraints and IP](design.md) |
| Run a testbench and measure signals in a VCD | [Simulation and waveforms](simulation.md) |
| Reduce logic, improve timing or understand a cached result | [Build and optimization](build.md) |
| Read a report, trace the critical path or inspect a net | [Reports, timing and chip view](analysis.md) |
| Save evidence, hand off a project or prepare for hardware | [Export and programming](delivery.md) |
| Automate the same build from a terminal | [Command line](cli.md) |
| Resolve a failure or look up a term | [Troubleshooting and glossary](help.md) |
| Update a feature, screenshot or linked reference | [Maintenance map](map.md) and [author instructions](maintain.md) |

## What a build produces
<!-- topics: build verification program -->

Studio turns hardware description language (HDL) files into a circuit for a particular **device and package**. A constraints file connects the circuit's external signals to pins and describes clocks. Synthesis turns logic into device resources. Placement chooses locations, routing connects them, and packing produces the configuration file, also called the **bitstream**.

Studio reports whether the design met timing, whether a simulated routed circuit agreed with the source, and whether formal checks established equivalence within their models. A **Verified** result covers the software checks. Board wiring, voltages, startup, external interfaces and operation on silicon still need independent validation.

This edition follows the native Studio 1.0.0 source and CLI in this checkout. Screens show the dark Windows interface. Some build options depend on the backend, family and installed databases. [The repository overview](../../README.md) links to measured results and device coverage.
