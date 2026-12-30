# LogicRook Studio training kit

69 short lessons, about 82 minutes in all. Each folder holds the steps of one lesson, the full spoken text and the files that go with it.

New to FPGAs? Work through the first four chapters in order. If you have used other FPGA tools before, start with [Create your first project](103-first-project/README.md) and then pick what you need.

To follow a lesson, copy its `start` folder to a place of your own and open the project in Studio. The boards in the videos are simulated, so you can do everything here without hardware. The recordings show version 1.0.0-beta.5 on Linux.

The example designs are under the [ISC license](LICENSE), so you can use them in your own course. `picorv32.v` is by Claire Xenia Wolf and carries its own notice.

## Getting started

Open the program, set up a project and pick your chip.

| Lesson | What you do | Length |
|---|---|---|
| [Start the program and check the tools](101-first-start/README.md) | Confirm the tools are installed before you start a design | 1:17 |
| [Find your way around the window](102-window-tour/README.md) | Follow a design from top to bottom and use the main shortcuts | 1:29 |
| [Create your first project](103-first-project/README.md) | Start a board project from a template and check the created files | 1:22 |
| [Start from a working example](104-copy-example/README.md) | Copy a built-in example, inspect its settings and run Simulate | 1:10 |
| [Open a design you already have](105-open-folder/README.md) | Turn an existing folder of Verilog files into a project | 1:11 |
| [Pick the chip and the package](106-choose-chip/README.md) | Switch target device, package, speed grade and clock frequency | 1:06 |
| [Install data for a chip family](107-chip-data/README.md) | Download chip routing data for the families you target | 0:59 |

## Writing code

Type less, find things quickly and fix mistakes early.

| Lesson | What you do | Length |
|---|---|---|
| [Type less with snippets and completion](201-type-less/README.md) | Build a Verilog counter with snippets, completion and shortcuts | 1:16 |
| [Find your way in a larger design](202-navigate/README.md) | Jump between files, definitions, symbols and line numbers | 1:12 |
| [Search and replace in every file](203-search-replace/README.md) | Rename a signal across a whole project and verify the result | 1:10 |
| [Read an error and fix it](204-fix-error/README.md) | Use F7 and Problems to catch syntax errors and hidden warnings | 1:11 |
| [Arrange the window](205-arrange-window/README.md) | Hide and resize panes, toggle the console, and set font and theme | 1:18 |
| [What design.cfg does](206-design-cfg/README.md) | Edit the file that sets your top module, sources, clock and chip | 1:15 |
| [Work in VHDL](207-vhdl-project/README.md) | Organize a VHDL package, entity and testbench, check and simulate | 1:09 |

## Simulation

Check a design before you build it and read what the waveform shows.

| Lesson | What you do | Length |
|---|---|---|
| [Run your first simulation](301-first-simulation/README.md) | Check a design in simulation without writing a testbench | 1:20 |
| [Generate a testbench](302-generate-testbench/README.md) | Build a starter testbench for any module and drive real inputs | 1:26 |
| [Write a test that checks itself](303-self-checking-test/README.md) | Check expected outputs in code so a test prints PASS or fails | 1:13 |
| [When a test fails](304-failing-test/README.md) | Read a failure line, find the moment in the waveform, and fix it | 1:01 |
| [Measure time in a waveform](305-measure-time/README.md) | Find out how often a signal really fires | 1:07 |
| [Read buses as numbers, text or curves](306-read-buses/README.md) | Display multi-bit signals in the format that makes sense | 1:19 |
| [Save your waveform layout](307-wave-layout/README.md) | Arrange signals once and bring that exact view back on later runs | 1:08 |
| [Simulate the routed design](308-post-route-sim/README.md) | Run your testbench against the placed and routed netlist | 1:16 |

## Virtual boards

Switches, displays and serial lines on the screen. You need no hardware.

| Lesson | What you do | Length |
|---|---|---|
| [Run a design on a virtual board](401-first-board/README.md) | Try switches, buttons, LEDs and digits without hardware | 1:16 |
| [Find your board](402-find-board/README.md) | Search presets and Top 50, then open a virtual board panel | 1:05 |
| [Put your own design on the board](403-own-design-board/README.md) | Map custom Verilog port names to Generic FPGA and edit live | 1:07 |
| [Read the serial output](404-serial-output/README.md) | Set clocks per bit and read UART text on a virtual board | 1:00 |
| [Send bytes to your design](405-send-bytes/README.md) | Drive UART RX with Send byte, read the reply and handle busy | 0:57 |
| [Talk to a virtual SPI or I2C chip](406-spi-i2c/README.md) | Write and read back the virtual I2C memory at address 0x50 | 1:13 |
| [See a video signal as a picture](407-video-signal/README.md) | Stream a 64 by 48 pixel pattern to the virtual board video panel | 1:08 |
| [Record the board as a waveform](408-record-board/README.md) | Capture virtual board actions to a VCD and trace every clock edge | 1:04 |

## Pins, clocks and blocks

Connect the outside world and use parts that already exist.

| Lesson | What you do | Length |
|---|---|---|
| [Connect ports to pins](501-pin-planner/README.md) | Map signals to package pins and write the constraint file | 1:21 |
| [Reuse a pin file from another tool](502-convert-constraints/README.md) | Translate XDC, PCF or LPF constraints and check dropped lines | 1:07 |
| [Make a new clock with a PLL](503-pll/README.md) | Pick a target frequency, check the error and wire up locked | 1:15 |
| [Add a FIFO to your design](504-fifo/README.md) | Set width and depth, wire up full and empty, and verify in sim | 1:07 |
| [Use a module from the library](505-ip-library/README.md) | Search 100 ready-made cores, check ports and verify in sim | 1:06 |
| [Draw a design as blocks](506-block-diagram/README.md) | Place blocks, wire buses and check rules before exporting | 1:02 |
| [Turn a diagram into Verilog](507-diagram-export/README.md) | Save the diagram JSON, export Verilog and check it in the editor | 0:54 |
| [Fill a memory from a file](508-memory-file/README.md) | Load hex data, edit words, copy the snippet and simulate | 0:55 |
| [Let a pin float](509-floating-pin/README.md) | Drive 1'bz on a shared line and verify tri-state in sim and build | 1:04 |

## Build and results

Turn a design into a chip image, read the reports and make it better.

| Lesson | What you do | Length |
|---|---|---|
| [Build a design for a chip](601-first-build/README.md) | Turn Verilog into a chip image and check every stage | 1:20 |
| [Read the build report](602-read-report/README.md) | Understand resources, speed and Verified versus Unverified | 1:22 |
| [Try more seeds for a better result](603-effort-seeds/README.md) | Use Effort and Seeds when a design misses timing by a little | 1:17 |
| [Why the second build is so quick](604-reused-results/README.md) | See what gets restored, what reuses synthesis and what reruns | 1:11 |
| [Make a design smaller](605-smaller-design/README.md) | Use the Minimum area objective to cut logic cell usage | 1:12 |
| [Read a timing path](606-timing-path/README.md) | Find the slowest path, read cell and wire delays and jump to code | 1:29 |
| [Fix a design that is too slow](607-fix-timing/README.md) | Split a long logic path with a pipeline register to meet timing | 1:32 |
| [See your design on the chip](608-chip-view/README.md) | Explore placed logic, pins, density and critical paths on the die | 1:09 |
| [Compare two builds](609-build-history/README.md) | Track LUTs and clock speed across runs in build history | 1:09 |
| [When a build stops](610-build-errors/README.md) | Find which stage stopped, read the error, fix it and rebuild | 1:07 |
| [Save a result and share a project](611-save-share/README.md) | Export reports, copy the bitstream and bundle a project archive | 1:10 |
| [Check an image before you use it](612-program-page/README.md) | Inspect bitstream size, target, checksum and verification status | 1:13 |

## Your own small computer

A RISC-V processor inside the FPGA and a C program that you can change.

| Lesson | What you do | Length |
|---|---|---|
| [Build a small RISC-V computer](701-first-system/README.md) | Create a RISC-V system and run it on the virtual board | 1:20 |
| [Change the C program](702-change-c/README.md) | Edit main.c and reload it without rebuilding the FPGA | 0:56 |
| [Add a register of your own](703-add-register/README.md) | Expose a hardware register to C, write it and read it back | 1:00 |
| [Add lights and a dimmer](704-gpio-pwm/README.md) | Add GPIO and PWM peripherals and drive LEDs from C | 1:15 |
| [Connect your own Verilog block](705-own-block/README.md) | Attach a custom Wishbone module and call it from C | 1:18 |
| [Find a mistake in the C program](706-c-error/README.md) | Read a C compiler error in Problems, jump to it and reload | 0:53 |
| [Test the system and build it](707-system-to-fpga/README.md) | Run the system testbench and build an image for the FPGA | 1:06 |

## Look inside with the analyzer

Record internal signals while the design runs.

| Lesson | What you do | Length |
|---|---|---|
| [Capture signals from a running design](801-first-capture/README.md) | Probe internal signals on the virtual board without editing code | 1:17 |
| [Wait for the right moment](802-triggers/README.md) | Combine edge and bus triggers without rebuilding the design | 1:26 |
| [Choose how much to record](803-capture-settings/README.md) | Balance the 32-bit limit, sample depth, block RAM and pre-trigger | 1:37 |

## The command line

Check, simulate and build without the window.

| Lesson | What you do | Length |
|---|---|---|
| [First steps in the terminal](901-cli-first/README.md) | Check your CLI tools, search boards and create a starter project | 1:06 |
| [Check and simulate from the terminal](902-cli-simulate/README.md) | Run lint, simulate a testbench, build and inspect the outputs | 1:00 |
| [Use builds in your own scripts](903-cli-scripts/README.md) | Check build exit codes so a script stops on failed runs | 1:02 |
| [Work without internet](904-cli-offline/README.md) | Install a chip database from a file and build offline | 0:55 |

## Other chips

Tang Nano, older CPLDs and other Lattice families.

| Lesson | What you do | Length |
|---|---|---|
| [Move a design to another chip](1001-retarget/README.md) | Retarget portable Verilog from iCE40 to ECP5 and compare results | 1:15 |
| [Build for a Tang Nano 9K](1002-tang-nano/README.md) | Use OSS CAD Suite to create and build a Gowin project | 1:15 |
| [Build for an older CPLD](1003-older-chips/README.md) | Fit a Verilog design to an XC9572XL and inspect the JEDEC output | 1:10 |
| [MachXO2 and Nexus chips](1004-machxo-nexus/README.md) | Build one design for both families and see what differs | 1:34 |

## Planned & Scripted Next Batch (10 P0 Lessons — Ready to Record)

Complete recording scripts and verified project kits ready for the next batch of course videos. These lessons are not yet rendered or published in `website/src/videos/lessons.json`.

| Lesson | What you do | Files | Target |
|---|---|---|---|
| [LogicRook Studio in two minutes](001-overview/README.md) | Channel overview: virtual boards, simulation, verified builds, System Builder and analyzer | Script only | 2:00 |
| [Install LogicRook Studio on Windows](002-install-windows/README.md) | Verify full or app-only ZIP with `Get-FileHash`, run `fpgaflow.exe doctor` and add optional LLVM | Script only | 1:45 |
| [Install LogicRook Studio on Linux and macOS](003-install-linux-macos/README.md) | Install via `scripts/install.sh --from-archive` on Linux or `.dmg` + Homebrew on macOS | Script only | 1:55 |
| [Add UART, SPI, I2C and timer interrupts](708-system-peripherals-irq/README.md) | Extend a ULX3S RISC-V system with UART, SPI, I2C, `on_interrupt` and automated `system.json` tests | `start/` + `finish/` | 1:55 |
| [Portable 8-probe logic analyzer (`ff_scope`)](804-portable-scope/README.md) | Customize `ff_scope` probes and bit-mask trigger on Basys 3 and verify the 267-byte `FFS1` packet | `start/` + `finish/` | 1:45 |
| [Build for a Basys 3 (Artix-7 with OpenXC7)](1101-basys3-artix7/README.md) | Install OpenXC7, check UG471 bank voltages, add XDC `DRIVE`/`SLEW` and build with `fast-build` | `start/` + `finish/` | 1:55 |
| [Spartan-7, Zynq-7000 PL and Kintex-7](1102-series7-families/README.md) | Inspect package pins with `fpgaflow devices --pins` and retarget Arty S7-50 to PYNQ-Z2 | `start/` + `finish/` | 1:50 |
| [Optimize Gowin designs (`Minimum area` and `Fast build`)](1201-gowin-optimize/README.md) | Compare Gowin objectives and arithmetic/DSP packing on a Tang Nano 20K 4-tap signed FIR filter | `start/` + `finish/` | 1:50 |
| [Build for Intel Cyclone V (DE10-Nano and DE1-SoC with Mistral)](1202-cyclonev-mistral/README.md) | Build `nextpnr-mistral`, apply QSF location-only rules and retarget PWM from DE10-Nano to DE1-SoC | `start/` + `finish/` | 1:55 |
| [Compare synthesis across 51 FPGA families](1301-cross-vendor-synth/README.md) | Compare cross-vendor LUT, ALM and DSP mapping on a portable MAC + FSM with `fpgaflow synth` | `start/` + `finish/` | 1:50 |
