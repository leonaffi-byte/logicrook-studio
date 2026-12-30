# LogicRook Studio in two minutes

See how LogicRook Studio takes a design from HDL to virtual boards, verified bitstreams, RISC-V systems and live signal capture.

Status: Planned & scripted (ready to record — video not yet published). Target length: 2:00.

## Files

This lesson needs no project files.

## Scene beat table

| Time | On-screen visual | Caption | Focus |
|---|---|---|---|
| 0:00–0:14 | Studio Start page with green **Toolchain ready** badge, project list left and installed tool card right | Open-source FPGA IDE with tools bundled | Hook: open source, batteries included |
| 0:14–0:32 | **Virtual FPGA** open on Digilent Basys 3: toggle switches, watch LEDs and 7-segment hex digits respond; quick flash of UART text and video panel | Try designs on 87 virtual boards | Zero hardware required to learn and test |
| 0:32–0:48 | Editor with Verilog counter, press **F5** to simulate, open waveform viewer with hex bus values and A/B cursors | Write, check and simulate in one window | Fast edit-simulate loop with Icarus and GHDL |
| 0:48–1:06 | Press **Ctrl+B** on an ECP5 filter: 6 build stages turn green, then **Reports** shows `Verified`, timing path, die **Chip view** and **History** | Verified builds with timing, sim and formal checks | Built-in verification and multi-seed optimization |
| 1:06–1:24 | **System** page on ULX3S: PicoRV32 core, peripherals table, edit `main.c`, click **Load** and see new console text in seconds | Put a RISC-V system on the FPGA | Hardware blocks + C firmware reloaded over serial |
| 1:24–1:38 | **Analyzer** page: tick internal registers, set a rising-edge trigger, click **Arm** and inspect captured waveform around the trigger line | Capture internal signals with the analyzer | Live analyzer on iCE40/ECP5 and portable `ff_scope` |
| 1:38–1:50 | **Target device** picker scrolling iCE40, ECP5, MachXO2/3, Nexus, Artix-7, Gowin, Cyclone V and **Synthesis and bitstreams…** (51 family labels) | Target native, optional and cross-vendor chips | Breadth of families + native `fpgaflow` CLI |
| 1:50–2:00 | Course shelf (`logicrook.dev/videos/`) and training kit folder structure (`start/` and `finish/`) | 69+ short lessons, free training kit | Call to action: install and start Lesson 101 |

## Steps

1. **Open-source FPGA IDE with tools bundled (0:00)**

   Building for an FPGA usually means gigabytes of vendor tools, license files and a board on your desk before you can even start. LogicRook Studio puts the whole workflow in one open-source desktop app, with the synthesis, routing and simulation tools ready out of the box.

2. **Try designs on 87 virtual boards (0:14)**

   You don't need hardware to begin. Open Virtual FPGA and pick from 87 named boards, like a Basys 3 or a Tang Nano 9K. Flip switches, watch LEDs and seven-segment digits react, read UART text, talk to SPI and I2C models, or stream pixels to a live video panel.

3. **Write, check and simulate in one window (0:32)**

   Write Verilog, SystemVerilog or VHDL with completion and instant error markers. Press F5 to run Icarus Verilog or GHDL, inspect buses in the waveform viewer, measure intervals with cursors and save layouts you can reuse on every run.

4. **Verified builds with timing, sim and formal checks (0:48)**

   When you're ready for silicon, press Ctrl+B. LogicRook runs synthesis, multi-seed place and route, packing, static timing, post-route simulation and a formal equivalence check — and gives you a clear Verified verdict, critical paths and a die view you can inspect.

5. **Put a RISC-V system on the FPGA (1:06)**

   Need software alongside your logic? The System builder drops a PicoRV32 processor, memory and peripherals like GPIO, PWM, UART, SPI and I2C onto an HX8K or ULX3S. Edit C in the same window and reload the program in seconds without rebuilding the FPGA.

6. **Capture internal signals with the analyzer (1:24)**

   To see what happens inside a running circuit, open the Analyzer. Pick internal signals by name, set an edge or bus trigger and capture a waveform without changing your Verilog — or drop the portable eight-probe analyzer into any UART board.

7. **Target native, optional and cross-vendor chips (1:38)**

   iCE40, ECP5, MachXO and Nexus work right away. Add optional flows for Xilinx 7-series, Gowin, Cyclone V, GateMate and older CPLDs, or compare synthesis across 51 FPGA family labels — from the window or the native fpgaflow command line.

8. **69+ short lessons, free training kit (1:50)**

   This channel walks through every feature in short, focused lessons, with ISC-licensed start and finish files you can copy and follow along. Pick the install video for your operating system, and let's build your first design.
