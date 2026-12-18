# Simulation and waveforms

Simulation lets you watch a circuit respond to inputs before deploying it. Start with [the FIR walkthrough](first-build.md#3-simulate-before-building) to inspect signals, then [run the counter test](projects.md#write-a-self-checking-test) to see how a failing expectation stops a run.

## Try a virtual board
<!-- topics: panel boards system -->

A [System project](system.md) runs on the virtual board from its own page, with a console and program loading.

1. Open **Virtual FPGA** on the start page or in Simulation. In New project, select a development board first to open that profile directly. Use bundled Icarus Verilog and vvp, or put both programs on PATH. A source checkout can run this panel without the synthesis toolchain. VHDL panels also need GHDL. No cable, device database or bitstream is needed.
2. Pick **Digilent Basys 3**. Click **Step +1**. The first clock lights L0 and the rightmost digit shows 1. Press S15 to flip the top bit even while paused. Press S0 and step to sample the changed digit. Hover over a control to see its package pin.
3. Press **Clear switches**, then **Run** at 10 cycles/s. Hold U to stop counting, then press C to clear. **Pause** freezes the clock. Clicking a button while paused pulses it for one clock. **Reset** stops the simulator and restarts the design on the next step. Switch positions survive reset.
4. Select **Tang Nano 9K**. The panel now uses a 27 MHz clock, two buttons and six active-low LED lines. The demo inverts the output so a lit indicator represents a low level. S1 clears and S2 holds. Choose **Generic FPGA** for eight switches, two buttons, eight LEDs and a startup reset.

![Basys 3 at count 13 with L3, L2 and L0 lit and hexadecimal d on the rightmost digit](images/virtual-board.png)

*The LEDs show 8 + 4 + 1. The rightmost digit reads d, the hexadecimal representation of 13. The project behind the panel keeps its own target.*

Playback speed controls how many simulated cycles Studio requests each second. The clock period in HDL follows the board oscillator. LED readings show the last sample in a batch. Active-low seven-segment displays show the most recent enabled scan of each digit within the clock batch. Use a larger batch to see multiple digits on a multiplexed design. Unknown or floating LED signals appear in the warning color. Use a waveform for short pulses.

### Explore more boards

Open **New project → Top 50** and choose **Simulate** next to any board. Run **fpgaflow boards --virtual** to see the full list from a terminal. The [catalog](../../results/boards/README.md#simulation-only) identifies each model and its limits. Studio provides 87 named panels and the generic FPGA. The 17 simulation-only entries can run your HDL. They do not generate physical constraints.

Try **DE10-Lite** and press its first button to clear the counter. The keys are active low, so pressing one drives a zero. The larger DE2 and DE2-115 panels expose the low 16 switches and red LEDs. On Ultra96 and Analogue Pocket, Q labels identify internal probes. On KV260 the indicators represent external Pmod signals. These are RTL simulations of the selected signals. They omit the processor, power management and peripherals unless your design models them explicitly.

### Run your own code

Edit the supplied **virtual_top** or load a trusted Verilog or SystemVerilog top file in **Panel demo** mode. Keep the port names and widths shown under the controls. Buttons and switches drive electrical levels. The source shows the polarity masks. The display uses seg bit 0 for A through bit 6 for G, with bit 0 of an selecting the rightmost digit. Editing stops the simulation. Each board keeps its draft during this Studio session. **Save copy** persists the current source. **Restore demo** discards the current draft.

For a generated Verilog project, select its board and load the source named after the project. CLI starters use **demo.v**. Studio recognizes the generated top and enables **Generated project**. For a custom module with the same ports, select that option manually. This adapter connects clk, led and the complementary clk_n when the board uses one. It also monitors uart_tx when the generated 8N1 transmitter provides CLKS_PER_BIT. For Blinky, lower DIV_BITS to 2 in the scratch copy, run at 100 cycles/s and wait for the 16 reset cycles. No project files change until you save. The virtual board models selected digital controls. Its extra inputs and displays are outside the physical Blinky constraints. The panel does not emulate a CPU, DDR, electrical timing or a programming cable.

### Watch the serial output

Generate a UART Hello project with a preset such as Tang Nano 9K. Open the corresponding virtual board, load its Verilog source, choose **100000 cycles/s** and press **Run**. The UART TX monitor samples the middle of each data bit according to CLKS_PER_BIT. Look for a repeating Hello. **Clear** empties the visible history. The terminal keeps the latest 2048 characters. The generated Hello design has only a transmit line.

### Connect a custom design

1. Select **Generic FPGA** and open **Load file**. Choose the source that defines your top module. **Add source files** attaches other Verilog or SystemVerilog modules. Add .vh or .svh headers to include their directories. Studio reads supporting files again at compile time. Click the cross on a filename to remove it.
2. Choose **Custom ports**. Set **Top module** and edit the map. A space separates signals. Use a bare panel name when the HDL port has the same name, or use panel=port. For example, clk=sys_clk rst_n=reset_n led=lights drives sys_clk and reset_n and observes lights. Use the bus widths shown below the controls. Omit unused signals. Only clk is required. The adapter pulses rst high and rst_n low for one startup clock.
3. For VHDL, load the top .vhd or .vhdl file first. Check the lowercase entity name. Add any VHDL dependencies in analysis order. GHDL synthesizes VHDL-2008 to Verilog before Icarus runs it. This supports synthesizable logic only. Generated differential projects also need fpgaflow_ibufds.v beside the top file. Studio attaches it when present. Check port widths and UART clocks per bit after changing generics.
4. Reset after changing supporting files. **Save copy** writes only the top source. The port map and list of dependencies stay in this Studio session.

To try a serial echo without a board, save this as echo.v and load it on **Generic FPGA**.

```verilog
module echo(input sys_clk, input rx, output tx, output [7:0] lights);
    assign tx = rx;
    assign lights = {8{rx}};
endmodule
```

Set **Top module** to echo, enter clk=sys_clk led=lights uart_rx=rx uart_tx=tx and set **UART clocks/bit** to 8. Choose 1000 cycles/s. Send decimal 65 with **Send byte**, then press **Run**. After 81 clocks the monitor should show A. Sending while paused advances one clock. Sending again before the stop bit completes drops the second byte and adds a busy message.

### Try the external models

The buttons under the port map insert the signal names. Rename the right side as needed. **Bus activity** shows recent messages. Use a recorded waveform for exact timing or fast traffic.

| Model | Panel signals and behavior |
|---|---|
| UART | uart_rx drives an 8N1 byte into the design. uart_tx samples the return line. Use the same clocks per bit as the design. |
| SPI | spi_cs_n selects active low. spi_miso returns spi_mosi while selected. The monitor samples on rising spi_sck and logs complete MSB-first bytes or short transfers. |
| I2C | Open-drain scl and sda have simulated pull-ups. Address 0x50 selects a 256-byte memory. Write an offset, then data. A repeated start followed by a read returns bytes from the current offset. The offset wraps at 255. There is no clock stretching. |
| RAM | ram_addr and ram_din are eight bits each. A high ram_we stores on the rising clock. The eight-bit ram_dout returns the preceding contents at that address. Memory starts at zero. |
| GPIO | Toggle eight expansion bits through gpio_in. Changes on gpio_out appear in the log. Either direction can be used separately. |
| Video | With video_valid high, send one RGB332 byte per clock on video_rgb. Assert video_sof with the first pixel. Supply 64 pixels per row and 48 rows, from top left. An early frame start reports a short frame. |

These are digital models. The RAM has no DDR controller and the video sink expects a pixel stream. They cannot validate a board connector, voltage or video cable.

### Inspect the circuit at a clock edge

Before the first step, enable **Record waveform**. If the checkbox is unavailable, press **Reset**. Press **Run**, operate the switches, then **Pause**. Use **Save VCD and open** to keep the capture and inspect the internal signals in the waveform viewer. Choose a new filename. Recording stops around 16 MiB. Reset, closing the panel, editing HDL or changing the board discards an unsaved recording.

## Look inside a running design
<!-- topics: analyzer waveforms -->

The **Analyzer** page adds a logic analyzer to your design. You pick signals by name, choose a trigger and read the capture as a waveform. You can change the trigger and capture again without a new build. Your source files stay as they are. It works with iCE40 and ECP5 and needs the native toolchain. No physical board has been used to test it.

### Try it on the virtual board

1. Create the [RISC-V project](projects.md#run-firmware-without-a-board) for **Lattice HX8K Breakout** and open **Verify → Analyzer**. Studio reads the design and lists its signals.
2. Expand **core**. Tick **cpu_state**, **mem_valid** and **mem_addr**. One capture holds up to 32 bits, so Studio takes only the low bits of mem_addr. Change the two numbers beside a probe to choose other bits.
3. Set **mem_valid** to **Rising edge**. Leave the other triggers empty. Under **Capture**, choose **Lattice HX8K Breakout** as the board. Studio then fills in **Clock** with clk at 12 MHz. Keep 1024 samples with 256 before the trigger.
4. Choose **Virtual board** and press **Connect**. Studio simulates the design together with the analyzer. Press **Arm**. The capture opens as a waveform with a trigger mark at sample 256.
5. Select **Setup**, change mem_valid to **Falling edge** and press **Arm** again. The signals, zoom and position of the waveform stay the same.

**Trigger now** captures without waiting for the trigger. **Stop** cancels the wait. After you change probes, clock or depth, the virtual board asks you to connect again. **Show board** opens the panel with the LEDs and switches. In this simulation, registers without a reset start at 0, and unknown memory bits are recorded as 0. Use an ordinary simulation to find uninitialized values.

For a bus, type a value such as 0x1F, 31 or 0b01x. An x ignores a bit, and every condition must hold on the same clock. Edges need a one-bit probe. To catch an edge on one bit of a bus, probe that bit separately.

### Capture from a real board

1. Choose the board in **Capture**. The iCEstick, HX8K Breakout and ULX3S presets have passed every check in software. The iCEBreaker and ECP5 Evaluation Board presets are untested. For another iCE40 or ECP5 board, choose **Other board** and enter its two UART pins from the schematic.
2. Enter the real frequency of the capture clock. Studio does not take it from the timing target. It sets the serial speed and the time scale.
3. Press **Debug build**. This is a separate image with the analyzer inside, and it goes through the normal simulation and formal checks. Reports and history name it as a debug image.
4. Load the image with **Program the board**. Back on the Analyzer page, choose the serial port, then **Connect** and **Arm**.

A debug build is larger and slower than the normal one. With 30 probes and 256 samples on an iCEstick, the analyzer took the counter example from 36 to 1180 of 1280 logic cells. Eight probes took 795. See the [measured cost on three boards](../../results/scope/README.md#live-analyzer). Use fewer probes if the image does not fit. The normal **Build** never includes the analyzer.

In a [System project](system.md) the analyzer shares the serial line with the console. Both pages stay connected, and **take_uart** is not needed.

The capture clock can come from a PLL. Studio has no simulation model for an iCE40 PLL, so a design with one is reported as not fully verified, with or without the analyzer. It cannot run on the virtual board.

All probes are recorded on one clock. A probe from another clock can show values that never existed together, and Studio warns about it.

Captures are saved as .ffs files in **.scope/captures** in the project. The other files in .scope tell Studio which probes a loaded image has. Keep them for as long as you use the image.

### Edit the settings as text

Studio saves the setup in **scope.json** in the project folder. The [command line](cli.md#capture-with-the-live-analyzer) reads the same file.

```json
{
  "version": 1,
  "board": "ice40hx8k",
  "clock": "clk",
  "clock_hz": 12000000,
  "depth": 1024,
  "pre": 256,
  "take_uart": true,
  "probes": [
    { "name": "core.cpu_state", "msb": 7, "lsb": 0, "trigger": "xxxxxxxx" },
    { "name": "core.mem_valid", "msb": 0, "lsb": 0, "trigger": "r" }
  ]
}
```

This example is for the RISC-V project. Its own serial port uses the same pins, so the analyzer takes them over in the debug image.

| Entry | Meaning |
|---|---|
| board | A preset ID from **fpgaflow boards**. It supplies the UART pins. |
| pins | Replaces the preset pins, for example { "tx": "8", "rx": "9", "io": "LVCMOS33" }. TX is the output of the FPGA. iCE40 ignores io. |
| clock, clock_hz | The capture clock and its real frequency in Hz. It must be at least 0.92 MHz. |
| depth, pre | 256, 1024 or 4096 samples, and how many of them come before the trigger. |
| take_uart | Set to true to disconnect the design's own serial port in the debug image and use its pins. |
| probes | Signal names with the bit numbers of the source. All probes together have 1 to 32 bits. |
| trigger | One letter per bit, msb first. x ignores the bit, 0 is low, 1 is high. One-bit probes also accept r for rising, f for falling and e for either edge. |

### When a capture does not work

| Message | What to do |
|---|---|
| No response | Check that the debug image is loaded, the port is the right one and the capture clock runs at the frequency you entered. |
| This image was not built from this project | Make a debug build in this project and load it. The probe list in .scope is needed to name the signals. |
| The board runs an image with other probes, clock or depth | Make a new debug build, load it and connect again. Or restore the setup of the loaded image. |
| The capture was cut short | The board was reset, programmed or unplugged while it was sending. Press **Arm** again. |
| The analyzer needs a pin that the design uses | Press **Let the analyzer use the UART** to disconnect the design's port in the debug image, or choose other UART pins. |
| The debug image needs too many block RAMs | Use the depth suggested in the message or fewer probes. |
| A signal is missing from the list | Press the refresh button after changing the source. Names with unusual characters are not listed. |
| Waiting for the trigger | Use **Trigger now** to see the current values, then correct the trigger. |

## Capture signals with the logic analyzer
<!-- topics: waveforms boards -->

This starter project places a small eight-probe analyzer in your source code. It works on every UART preset, including Gowin and AMD boards. On iCE40 and ECP5 the [Analyzer page](#look-inside-a-running-design) is easier.

1. To try an existing trace, download the [example from simulation](../../results/scope/icestick.ffs) and drop it into Studio. Expand **scope**. Add probes, trigger, overrun and any individual bits. The bus starts at 0x10 and reaches 0x50 at the trigger.
2. To capture your own, create an **iCEstick** project named lab and select **Logic analyzer**. The example samples an eight-bit counter. Run its testbench to check the entire 267-byte packet. For the virtual board, select iCEstick, load lab.v and keep ff_scope.v beside it. The panel attaches the second file automatically.
3. Choose **100000 cycles/s** and **Run**. The UART carries binary data, so the text includes nonprinting characters. After about 280,000 clocks, use **Save capture and open**. Save a .ffs file. The viewer shows 256 samples, including 64 clocks before the trigger. Use **Reset** to arm again.
4. Edit the probes connection in lab.v to choose eight synchronous bits. A one in trigger_mask compares that bit with trigger_value. Zero ignores it. The first match after PRE previous samples triggers capture. Choose PRE from 0 through 255. Keep the mask and value stable. Clock period is in picoseconds. Set CLKS_PER_BIT to the input clock in Hz divided by 115200, rounded to the nearest integer.
5. An arm pulse while busy drops the new request and raises overrun until the next accepted arm or reset. The packet reports the value when the status byte starts transmission. The sample buffer wraps while waiting for the trigger. Wrapping is expected and never overwrites the completed capture.

To exercise the listener without a cable, try the [virtual serial port test](../../results/scope/README.md#test-the-serial-listener-without-hardware) on Linux or WSL. It replays the included iCEstick frame and checks the saved capture.

For a physical trial, check the board, clock and UART wiring first. Install pySerial and run **python scripts/read_scope.py --port COM4 --check-demo icestick trace.ffs**, substituting the serial port. Start the listener before programming because the demo arms once on power-up. For an existing binary UART log, use **--raw capture.bin** instead of the port option. Use **--check-demo** with the exact board ID for the unmodified counter. The reader checks the declared period, trigger position, overrun flag and all 256 samples. Omit the option when capturing your own probes. Open the resulting .ffs file in the waveform viewer. Physical operation is still unverified. The [UART test results](../../results/scope/README.md#analyzer-starters-on-all-uart-boards) cover the default analyzer on all 33 transmit-capable presets. The [build comparison](../../results/scope/README.md) lists the measured software checks and resource costs.

The transport is 115200 baud, 8N1. Bytes 0 to 3 contain ASCII FFS1. Byte 4 is the trigger index and byte 5 is the overrun flag. Bytes 6 to 9 hold the unsigned clock period in picoseconds, least significant byte first. Bytes 10 to 265 contain the samples from oldest to newest. Byte 266 is the XOR of all preceding bytes. Corrupt lengths, headers or checksums are rejected.

## Choose a model
<!-- topics: simulation verification projects -->

| Simulation tab | What it runs | What you need |
|---|---|---|
| RTL | Verilog or SystemVerilog with Icarus | Design sources and either a testbench or generated input stimulus |
| Post-route | The implementation's Verilog netlist | A completed build with an available routed netlist and compatible models |
| VHDL | VHDL-2008 using GHDL | A testbench entity and a suitable stop time |

Open **Simulation**, choose the mode, then the **Testbench**. **Automatic** looks for a matching project testbench. For Verilog without one, Studio can generate inputs. Use a clear testbench filename such as `counter_tb.v` or `tb_counter.v`. Other recognized stems are `tb`, `test_*` and `*_test`. When several tests exist, pick the one you want explicitly. Keep unrelated top-level test modules out of the selected run.

A VHDL-only project can select VHDL automatically. Check the testbench **entity** name, especially when it differs from the file stem. Supply a stop time such as `100us` long enough to reach the checks. A simulator stopping at the time limit can leave a test incomplete.

Press **F5**. Review the first error in the Simulation console if compilation stops. Stop a runaway clock generator with the run control. A test should finish explicitly after its last check. For Verilog, print `PASS` only after all expectations pass and use `$fatal` on failure so automation gets an error. A success exit from an automatically stimulated design alone says nothing about whether the outputs were expected.

## Read a waveform
<!-- topics: waveforms simulation editor -->

![Signal selection, time ruler, format choices and cursors in Simulation](images/simulation.png)

*The tree on the left contains available signals. The signal and value columns show the current selection at cursor A. The ruler gives the time scale.*

1. Open a VCD from **Start → Open VCD waveform** or the viewer's folder button, or run a simulation. A VCD records signal value changes over time.
2. Filter by a signal name. Expand the scope for the design instance and add the clock, reset, one input and the output. The testbench and the design may both contain names such as `clk`. Check the scope.
3. Pick **Hex** for compact buses, **Bin** to inspect a bit, **Dec** for unsigned values, **Signed** for two's complement or **ASCII** for character data. A radix changes only the display. `x` means unknown and `z` means high impedance.
4. Drag to pan and use **Ctrl+wheel** to zoom. Fit the whole run before concluding it is empty. Click for cursor A. Right-click or Shift+click for B and read the interval. Clear B with **Esc** in the viewer.
5. Use **Layout → Save layout** to keep a project preset in `waveform_preset.json`. **Save layout as** and **Load layout** let you reuse arrangements. Store the VCD separately if you need to preserve actual values.

## Compare source and routed behavior
<!-- topics: simulation verification build -->

Run a deterministic test at RTL, save its waveform, build the same revision and run **Post-route**. Compare external ports after reset using the same inputs. Synthesis can rename or remove internal signals. If the post-route option is unavailable, make a fresh build and check for `post_pnr.v` in the actual build folder. A report export may contain only a subset of the working files.

The automatic **Post-route simulation check** during a build is a different job. It compares outputs from two models under the same stimuli. A user-written testbench can check whether either model satisfies the intended specification. See [how Studio assigns a verdict](analysis.md#interpret-the-verdict).
