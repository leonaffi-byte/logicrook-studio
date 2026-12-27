# Projects and files

A project is a folder. Keep the synthesizable source, testbenches, constraints and configuration together. Make a working copy before changing a known-good example.

## Create a project
<!-- topics: projects devices editor -->

Choose **New project** or **Ctrl+N**. Enter a new folder name and a writable parent location. Use **Development board** to start from a preset, or **Device only** if you know the part, package and input clock. Match the exact revision of any board you eventually intend to use.

![New project dialog with a board, template and HDL choice](images/new-project.png)

*Work down the dialog. The path at the bottom shows the folder Studio will create. Blinky is the shortest example for a new project.*

| Template | What to inspect |
|---|---|
| Blinky | Follow the clock divider to the LED output. Look at the testbench before simulating an entire blink period. |
| Binary counter | Compare adjacent output bits. Each higher bit changes half as often. |
| Breathing LED (PWM) | Compare the pulse width with the changing duty cycle. |
| UART “Hello” | Check clock and baud parameters and inspect the serialized output. |
| System | Available for HX8K Breakout and ULX3S. Follow [the System tutorial](system.md#build-your-first-system). |
| Empty design | Supply your own ports and logic. Reconcile any template pins with those ports. |

Select Verilog, SystemVerilog or VHDL-2008, then **Create project**. Confirm **Top** matches the module or entity name. Run **F7** and inspect the generated testbench, if present, before **F5**. Use **Settings → Appearance → Projects folder** to change the default parent for future projects.

## Find a development board
<!-- topics: boards panel -->

Use **Presets** to search by board, device, package or profile ID. Check the exact variant, revision and oscillator. Choose **Virtual FPGA** above the list to try the selected board without creating files. The [virtual board walkthrough](simulation.md#try-a-virtual-board) starts with Basys 3.

**Top 50** is a discovery list ranked by GitHub repository mentions in the December 2026 snapshot. Counts can overlap and favor teaching boards. Click **Simulate** on any row. For a different chip or revision choose **Show presets** and select the exact variant. **Simulation only** means that the panel is available without a physical build target. A profile covers the oscillator, the listed LED pins and optional UART transmit. The virtual buttons and switches have separate mappings. Check the board schematic before connecting extra ports or programming hardware.

![Top 50 with buttons to simulate any board or show hardware presets where available](images/popular-boards.png)

*Try the DE10-Lite row to open a board that has a simulator model only. Search by family or chip to narrow the list. The [board report](../../results/boards/README.md) links to the underlying references.*

On **DE10-Nano**, **DE1-SoC**, **DE0-CV**, **DE0-Nano-SoC** and **DE10-Standard**, install the [Cyclone V preview tools](../../results/cyclonev/README.md) for a physical build. Keep the QSF assignments and the exact part. These builds cover the FPGA clock and LEDs only.

For **GateMate A2**, choose CCGM1A2 in FBGA324 and supply a matching CCF. The EVB preset belongs to A1. For the **GateMate EVB A1** preview, set up the [external GateMate tools](../../results/gatemate/README.md) before building. Virtual FPGA works separately. This profile uses the supplied CCF file. Start with Blinky, counter or PWM. After building, check both routed simulation and formal equivalence in the report. If a design uses an unsupported cell mode, the verifier identifies the missing model.

For KC705, ZC706 and Red Pitaya, leave the two clock pins and the generated differential input buffer together. VHDL projects include a Verilog wrapper. For ZC706 the user clock must be set to 156.25 MHz. MicroZed requires the Nikolov Rev.4 carrier. The [profile notes](../../results/boards/README.md#validation-and-limits) list oscillator assumptions, sources and tested configurations.

With a UART-equipped preset, choose **Logic analyzer** for a self-contained Verilog capture project. [Read a capture in Studio](simulation.md#capture-signals-with-the-logic-analyzer).

## Run firmware without a board
<!-- topics: processors panel system -->

To write C programs next to your own hardware blocks, use the [System builder](system.md). It generates the bus and the register names, and loads a changed program without a new build. The starter below is a fixed design with its program in ROM. Choose it to read a complete processor system in plain Verilog.

1. Choose **Lattice HX8K Breakout** in **Presets**. Use **RISC-V**, name the project cpu_lab and select **Create project**. Studio includes PicoRV32, Verilog, a ROM image and the C program that produced it.
2. Run the testbench to check memory, LED readback and the serial message. It accelerates the UART to shorten the test.
3. In **Virtual FPGA**, select the same board. Choose **Generated project** and load cpu_lab.v. Leave boot_image.v and picorv32.v in its folder. Run at 100000 cycles/s. Expect LEDs 7, 5, 2 and 0 to light and FPGAFlow to appear on the serial monitor.
4. To change the program, edit hello.c, run **python build_rom.py** in the project directory, reset the panel and reload the design. Update the testbench if you change the expected output. The [firmware lab](../../results/firmware/README.md) lists the tool versions and register addresses.

For Zynq-7000, use the [separate Cortex-A9 register example](../../results/firmware/README.md#zynq-7000-software-and-pl-register-interface). It tests a small C driver against an emulated register map and replays the accesses against an AXI4-Lite slave. It assumes the processing system and interconnect are configured. It does not boot a board.

## Open an existing design
<!-- topics: projects editor devices -->

Use **Ctrl+O** to select the folder or drop the folder or `design.cfg` onto Studio. Click **Files** to see sources, constraints and other files. Use the new-file button for a missing source, and refresh the file list after generating files outside Studio. Files displayed in the editor and files selected for synthesis can differ.

For a first import, put sources in the project root. Keep filenames distinct and avoid whitespace in `SRCS` entries. Tell Studio which module is the top, then match its port names to the constraints. Include testbenches as separate files. Choose a specific one in Simulation when the project has several.

## Understand design.cfg
<!-- topics: projects objectives build pins -->

This is the FIR project's configuration with the tutorial objective added. Use one assignment per line. Compare with the [original file](../../designs/fir_ecp5/design.cfg).

```ini
TOP=fir
FREQ=40
SRCS="fir.v"
CLK=clk
FAMILY=ecp5
DEVICE=25k
PACKAGE=CABGA256
SPEED=6
DIA_PART=LFE5U-25F-6BG256C
OBJECTIVE=balanced
```

| Field | Meaning |
|---|---|
| `TOP` | Case-sensitive top module or entity. This can differ from the file name. |
| `SRCS` | Space-separated design sources. When absent or empty, the native directory build scans top-level HDL files and excludes recognized testbench names. Keep explicit lists current when adding IP. |
| `CLK`, `FREQ` | Clock signal and target in MHz. Check any clock statements in your constraints for consistency. |
| `DEVICE`, `PACKAGE` | Device name or recognized alias and package. Studio may save the canonical device name. |
| `FAMILY`, `SPEED`, `DIA_PART` | Family, speed and full-part metadata found in repository examples. Check the actual resolved part in Reports. Choosing another device or package in Studio removes the old part number and a speed grade that does not fit. Do the same when you edit the file yourself. |
| `OBJECTIVE` | Native optimization setting for [ECP5](build.md#choose-an-ecp5-objective), [Xilinx 7-series](build.md#choose-an-artix-7-objective) or [Gowin](build.md#choose-a-gowin-objective). |

Save edits to `design.cfg` before using the device picker or editing the clock, top or objective. Studio writes these fields back to the file. A dirty configuration can prevent a settings update. Changing a target also means checking pin assignments, I/O standards, clocks and family-specific IP.

## Write a self-checking test
<!-- topics: projects simulation waveforms verification cli -->

Copy the [counter project](counter/design.cfg) with [counter.v](counter/counter.v) and [counter_tb.v](counter/counter_tb.v) into a writable folder named `counter`. Open the folder. This exercise has no board pin file. It is safe to complete entirely in simulation.

The design counts modulo four. Its reset is sampled at the rising edge.

```verilog
module counter(input clk, input rst, output reg [1:0] count);
    always @(posedge clk)
        if (rst) count <= 0;
        else     count <= count + 1'b1;
endmodule
```

The testbench supplies a 10 ns clock and checks the outputs on falling edges, after the rising-edge updates have settled. The simulated clock is an input stimulus. The project's 12 MHz field is a separate physical implementation target.

```verilog
`timescale 1ns/1ps
module counter_tb;
    reg clk = 0, rst = 1;
    wire [1:0] count;
    integer i;
    counter dut(.clk(clk), .rst(rst), .count(count));
    always #5 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, counter_tb);
        @(negedge clk);
        if (count !== 0) $fatal(1, "FAIL reset");
        rst = 0;
        for (i = 1; i <= 4; i = i + 1) begin
            @(negedge clk);
            if (count !== i[1:0]) $fatal(1, "FAIL step %0d", i);
        end
        $display("PASS");
        $finish;
    end
endmodule
```

1. In **Simulation**, select **RTL** and `counter_tb.v` or leave **Automatic** with this single testbench. Press **F5**. Look for `PASS` in the Simulation log.
2. Display `clk`, `rst` and `count` in decimal. Expect 0 after reset and then 1, 2, 3, 0 at the next four falling edges. The last check exercises wraparound.
3. In the working copy only, replace `1'b1` with `1'b0` in the design. Save and run again. The test should stop at `FAIL step 1`. Restore the increment, save and rerun until you see `PASS`.
4. For a trial implementation select **Auto-assign pins (trial build)** and press **Ctrl+B**. A trial build does not use a pin file for another device family. On iCE40, ECP5, MachXO and Nexus it also replaces pins that the package does not have. The build notes name them. Stop at the report. Arbitrary pin assignments are unsuitable for a board.

From the parent directory, `fpgaflow sim counter --vcd count.vcd` runs the same test. Use `fpgaflow build counter --auto-pins -o trial` for the optional build. A failing test tells you something different from an equivalence failure. Even a broken counter can be faithfully implemented.
