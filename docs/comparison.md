# Choosing an FPGA workflow

A first LED, a design that needs to fit a smaller chip and a board built around a vendor processor subsystem call for different tools. Start with the [exact device and board revision](../results/boards/README.md), then decide where you want to spend your time.

**LogicRook Studio** brings HDL editing, 88 virtual panels, [100 reusable IP cores](../results/ip/README.md), waveforms, constraints and build reports into one desktop application. Use the same engine from the command line when you want to repeat a build. The beta supports [specific devices and packages](../README.md#optional-native-toolchains) at different levels. A virtual panel demonstrates logic in simulation. Studio's **Program** page can invoke external Lattice programmers on `PATH` (programming is disabled for experimental families), and the project has yet to validate its builds on physical boards.

## Open-source tools

| If you want to... | A good place to start | How LogicRook fits |
|---|---|---|
| Learn with switches, buttons and LEDs before buying hardware | [LogicRook's virtual Basys 3](../README.md#try-it-without-hardware) lets you step a counter and watch individual bits change. | Replace the example with your HDL, map its ports and [record a waveform](guide/simulation.md). |
| Design by connecting blocks | [Icestudio](https://github.com/FPGAwars/icestudio) makes the circuit diagram the starting point. Its visual approach is particularly helpful for teaching how signals connect. | [Studio's diagram editor](guide/design.md#wire-a-block-diagram) connects library blocks, checks widths and exports single-clock Verilog you can edit. |
| Put a soft processor next to your own hardware | [LiteX](https://github.com/enjoy-digital/litex) builds systems in Python with many processors, DRAM, Ethernet and a long list of boards. | [Studio's System builder](guide/system.md) is much smaller: one RISC-V core and simple blocks on two boards. It generates the Verilog bus and the C names from one page, and runs the result on a virtual board. |
| Build and upload a board example from the terminal | [Apio](https://fpgawars.github.io/apio/docs/quick-start/) gives a short path from selecting a board to building and uploading a project. | Use Studio for simulation and build inspection, or script the same project with [fpgaflow](guide/cli.md). Use a suitable external programmer for the board. |
| Select individual synthesis and routing passes or maintain your own build scripts | [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) packages a broad set of tools. Running [Yosys](https://github.com/YosysHQ/yosys) and [nextpnr](https://github.com/YosysHQ/nextpnr) directly gives you precise control over the flow. | Studio combines selected versions and patches with project settings, [build objectives](guide/build.md), reports and verification. Check the logs to see what ran. |

The engineering behind these projects is what makes open FPGA development practical. Our thanks go to the developers of Yosys, nextpnr, IceStorm, Trellis, Oxide, Project X-Ray, Apicula, Icarus Verilog, GHDL and the many other projects [credited here](../THIRD_PARTY_LICENSES.md). Their work gives us a way to understand a design all the way from the HDL to individual configuration bits.

## Vendor tools

The manufacturers' teams bring detailed device knowledge, IP and hardware debugging tools to their suites. For a design that depends on a particular hard block, board interface or timing model, check the manufacturer's support for the exact part and tool version.

| Tool | Where it is especially useful | What you can try in LogicRook |
|---|---|---|
| [AMD Vivado](https://www.amd.com/en/products/software/adaptive-socs-and-fpgas/vivado.html) | Connect AMD IP and custom modules in [IP Integrator](https://docs.amd.com/r/2024.2-English/ug994-vivado-ip-subsystems/Using-the-HDL-Instantiation-Flow-in-IP-Integrator), including processor-based systems. | Build [selected 7-series targets](../results/series7/README.md). The [Zynq example](../results/firmware/README.md) emulates a register interface. Use the AMD flow for processor configuration, DDR and boot integration. |
| [Altera Quartus Prime](https://www.altera.com/products/software-tools/quartus-prime) | Assemble systems in [Platform Designer](https://www.altera.com/products/software-tools/quartus-prime/platform-designer) and capture signals on a running device with [Signal Tap](https://docs.altera.com/r/docs/683819/26.1/quartus-prime-pro-edition-user-guide/signal-tap-debugging-flow). | Explore the [five Cyclone V board previews](../results/cyclonev/README.md) and inspect routed simulation and equivalence results. |
| Lattice [Radiant](https://www.latticesemi.com/latticeradiant) and [Diamond](https://www.latticesemi.com/latticediamond) | Work with the Lattice IP, implementation, timing and power tools for the supported device family. | Compare resource use and clock estimates on [supported Lattice targets](../README.md#bundled-lattice-targets). The benchmark below uses ECP5. |
| [GOWIN EDA](https://www.gowinsemi.com/upload/database_doc/1/document/5bfcfcab42d1c.pdf) | Use the manufacturer's device libraries, constraints and implementation flow. | Check the [Gowin part table](../results/gowin/README.md) before building. Pin lookup, routing and timing coverage vary by part. |

For example, you can test a portable UART in Studio and take the same HDL to your board's vendor tools. Keep board-specific clock generators and pin constraints separate so they are easy to replace. Recheck timing in the flow you plan to deploy.

## What we measured on ECP5

On December 14, 2026, we built each design three times with each toolchain on Windows 11 with an Intel Core i7-14700. Each build used a fresh directory, the same RTL, fixed pins, seed 1 and a 50 MHz target. The table shows the median time from synthesis through compressed bitstream generation. The previous build is included so you can see how LogicRook itself changed.

| Design | LogicRook Dec 14 | LogicRook Dec 13 | OSS CAD Suite Dec 13 | 50 MHz in all three flows |
|---|---:|---:|---:|---|
| AES | 78.4 s | 139.0 s | 91.1 s | Met |
| SHA-512 | 131.3 s | 331.3 s | 206.6 s | Missed |
| VexRiscv Full | 28.1 s | 44.9 s | 30.0 s | Met |
| JPEG inverse DCT | 33.7 s | 53.4 s | 84.0 s | Met |
| **Sum of medians** | **271.5 s** | **568.7 s** | **411.7 s** | **3 of 4** |

The December 14 build used **34.1% less build time** than the stock OSS CAD Suite flow and **52.3% less** than the previous LogicRook build by this measure. The two largest time savings against the stock flow came from SHA-512 and the JPEG block. Three details matter when applying these results to your own design.

- **Build time and clock speed measure different things.** SHA-512 built sooner but still missed the target. On VexRiscv, LogicRook's estimated clock rose to 93.79 MHz from the stock flow's 85.42 MHz at the cost of 245 more combinational cells (4,153 vs 3,908).
- **The JPEG measurement covers one block.** The full decoder failed during synthesis in all three Windows flows. The inverse DCT fit the larger 85F device.
- **These are historical software measurements.** Each flow used its own tool versions and settings. LogicRook reported engine elapsed time with verification checks disabled. The stock run measured process wall time. The sum estimates sequential work. These trials did not measure vendor suites, the latest checkout or clock speed on physical hardware.

The [full report](../results/external-ecp5-2026-12-14/README.md) includes resource counts and failure details. Review the [36 raw measurements](../results/external-ecp5-2026-12-14/runs.csv), [tool hashes](../results/external-ecp5-2026-12-14/manifest.json) and [replay script](../results/external-ecp5-2026-12-14/replay.py) to repeat the experiment.
