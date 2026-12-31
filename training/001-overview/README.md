# LogicRook Studio in two minutes

Virtual boards, waveforms, verified builds, RISC-V and analyzer.

[Watch the video](https://logicrook.dev/videos/001-overview/) (1:48)

## Files

This lesson needs no files.

## Steps

1. **Start page: projects left, tools right**

   FPGA tools often need gigabytes of software before you begin. LogicRook puts your projects and examples on the left. On the right sits the tool card, with a green Toolchain ready light below.

2. **Try 87 virtual boards with no hardware**

   No board is needed to start. Open Virtual FPGA to simulate 87 named boards like this Basys 3 from RTL. Step the clock and flip a switch to watch LEDs and digits react.

3. **Edit HDL, simulate and inspect waveforms**

   Open a project in the editor for Verilog, SystemVerilog or VHDL with live checks. Click Simulate to run Icarus or GHDL. The waveform viewer shows hex buses and measures signal edges with two cursors.

4. **Build for a chip with verified reports**

   Click Build to compile the design and verify it against your source. Reports gives a Verified verdict once timing, routed simulation and formal checks pass. Usage bars and seeds sit below.

5. **Trace timing paths and inspect Chip view**

   Open Timing to read the slowest path in nanoseconds. Switch to Chip view to inspect placed cells and routes on the die. The side inspector lists resources and traces the critical path.

6. **Put a RISC-V system on the FPGA**

   When a design needs software beside logic, System adds a PicoRV32 core with memory and peripherals. Connect the virtual board for a live console, and reload C code without rebuilding the FPGA.

7. **Capture internal signals with the analyzer**

   To look inside a running circuit, open the Analyzer, pick internal signals and set an edge trigger. The probes and trigger are ready. Connect and arm to capture a waveform while your Verilog stays untouched.

8. **Native, optional and 51 synth families**

   Click the chip bar for bundled Lattice parts or optional Artix-7, Gowin and Cyclone V flows. Synthesis and bitstreams maps 51 family labels, and the native fpgaflow CLI runs the same builds.
