# Constraints and IP

A port is a logical signal at the edge of a module. A package pin is a physical connection. The constraint file binds the two and can also describe electrical properties and clocks.

## Assign ports to pins
<!-- topics: pins devices projects -->

Open **Constraints → Pin planner**. Confirm the module, device and package. If the port list is wrong, save the HDL and correct **Top** first. In the FIR copy, try searching for `din[0]`, then click pin A4 in the map to return to its row.

![FIR pin planner with I/O standards, assigned rows and the package grid](images/pins.png)

*Use the legend for direction. A hollow circle denotes a reserved or fixed pin. A solid neutral pin is available I/O. The count below the table helps spot missing ports.*

1. Select a port in the left table. Select a free I/O pin on the right or edit the pin field. Use **Deselect** to return to browsing.
2. If another port occupies the pin, review the affected port before confirming the move. Reassign any displaced port.
3. Set the I/O standard to match the board and bank. Verify the data sheet, bank supply, clock-capable pins, differential pairs and any reserved functions independently.
4. Choose **Apply to constraints**. Review the resulting text in the editor and **save the file**. Rebuild and inspect warnings. For an exercise, undo the change and save again before returning to the tutorial.

**Auto-assign** is for fit experiments. Neither a complete pin count nor successful placement validates an electrical connection. Never use the supplied benchmark pinout or a trial pinout as a board schematic.

## Let a pin float
<!-- topics: pins simulation cli -->

Write `z` in the source, for example `assign bus = enable ? value : 1'bz;`. A regular build finds every output that can float and gives its pin a value and an enable. The `z` can also come from a `case`, a nested choice, part of a word, several drivers on one net or a register. A register that stores `z` becomes two. A register `y` on an output appears in reports as `y_value` and `y_enable`.

A tri-state bus inside the design becomes ordinary logic. Its value is undefined while nothing drives it.

The build stops with a message in these cases:

| Case | What to write instead |
| --- | --- |
| A `z` passes through a shift, an index, a memory or an assignment to a selected bit | `enable ? value : 1'bz` for the output |
| A register stores `z`, shares its net with other drivers and is read again | A separate register, assigned to the net |
| Registers with different start values drive one net | The same start value for each |
| A module contains a `notif0` gate | `assign y = enable ? 1'bz : ~a;` |

These rules apply to Verilog sources. The [additional open routes](../../results/native/README.md#high-impedance-values) have a few more limits.

## Translate a constraint file
<!-- topics: constraints pins cli timing -->

**Constraints → Format converter** accepts PCF, LPF, PDC, SDC, XDC, CST, CCF or QSF as input. Choose the source format or load the project's file. Pick PCF, LPF, PDC, XDC, CST, CCF or QSF as the destination, paste or review the input, click **Convert** and inspect the messages. Copy the output into a separate file. The native CLI also accepts SDC as a destination (`fpgaflow constraints --to sdc`).

For example, the FIR project uses LPF. One port has these statements.

```text
LOCATE COMP "clk" SITE "A2";
IOBUF PORT "clk" IO_TYPE=LVCMOS33;
```

The location can be expressed as `set_io clk A2` in PCF. Format conversion cannot tell you which pin on another package serves the same board function. Check each bus index, the clock units and any lost properties. A 40 MHz clock has a 25 ns period, computed as 1,000 divided by MHz.

A translated clock does not guarantee support for generated clocks, false paths, multicycle paths, I/O delays or electrical properties. Review dropped statements before trusting timing. The [detailed constraints reference](../constraints.md) describes the Linux/WSL flow. Its strict-mode switches are specific to that command.

## Generate a PLL
<!-- topics: ip timing projects -->

Open **IP catalog → Clocking**. Pick the target family and module name. Enter the actual reference frequency, the requested output, language and reset option. Check the calculated frequency, error, oscillator and divider limits. Adjust the request if the generator cannot find an acceptable configuration.

![Clocking wizard showing an ECP5 25 to 100 MHz PLL and HDL preview](images/ip.png)

*This is a separate example using 25 MHz in and 100 MHz out. Those values are independent of the FIR build target. Read the generated port names in Preview.*

Choose **Add to project**, review any overwrite prompt and inspect the file. Instantiate the generated module in your top, connect clock, reset and lock signals as the preview specifies, and include the new file in `SRCS` if the project lists sources explicitly. Review how downstream logic comes out of reset. Recheck the resulting clock domains in Timing. A generated file has no circuit effect until connected.

## Add a core or a memory image
<!-- topics: ip constraints projects simulation -->

Studio and the code that generates modules use [MPL 2.0](../../LICENSE). The 100 reusable cores, configured Verilog and VHDL outputs, and the three pipelined alternatives use [ISC](../../lib/ip/LICENSE). Keep the included notice with the HDL when copying or sharing it. You can use the cores in proprietary hardware projects.

Open **IP catalog** and choose **Library** to browse 100 modules. Search by name, function or category. Select a result and check the Verilog preview, including bus widths, signedness and reset polarity. **Add to project** adds the displayed source. Instantiate it in the top module and connect its ports. Source files already in your project stay separate from the catalog.

![IP library with the debouncer selected and its generated Verilog preview](images/ip-library.png)

For example, search for **quadrature** and add **Quadrature Decoder**. Connect clk and an active-high synchronous rst. Feed ab from synchronized input signals. A test sequence of 00, 01, 11, 10, 00 on consecutive clocks after reset should give position 4. A jump from 00 to 11 should assert invalid. Check the waveform before routing to board pins.

The 92 fixed modules are editable Verilog. Eight generators have **Configure** controls. The library preview shows defaults. Set the real input frequency in the generator before using a clock-dependent core. The portable catalog is shared by Lattice, 7-series and Gowin. Clocking, Constraints and Memory tabs here are Lattice-specific.

For **population_count**, **fir_smoother** and **signed_product**, compare the default against **Extra pipeline stage**. The alternate version accepts one input per clock and returns each result one clock later than the default. Connect clk on the pipelined population counter. Delay any corresponding valid flag too. The [routed comparison](../../results/ip/README.md) shows the complete test circuits. On iCE40 HX8K, the FIR median rose from 141.84 to 234.03 MHz. On Basys 3, the split multiplier used an extra DSP and ran more slowly. Measure your design before keeping the change.

**IP cores** offers a synchronous FIFO, dual-port RAM, UART, SPI master, I2C master, button debouncer, PWM generator and reset synchronizer. Choose a unique module name, language and parameters. Read the interface and any warnings before adding it. For a FIFO, test empty reads, writes through full and reset behavior. For serial interfaces, check the clock divider against the actual input clock.

**Constraints** in the catalog helps author constraint text. Load an existing file before editing its tables. Compare the preview with the original before replacing it, especially hand-written lines. The separate Pin planner is useful for checking assignments against the package.

**Memory** prepares initialization data. Set width and depth, load or enter data, inspect the first and last addresses and preview the output format. Add the initialization file to the project and reference its exact filename from your ROM or RAM. **Copy Verilog** provides a loading example. Simulate a read from a known address. Check that the build can locate the same file, including on another machine.

## Wire a block diagram
<!-- topics: ip -->

Open **IP catalog** and select **Diagram**. The starter connects a clock enable to an eight-bit Gray counter and shows the low four bits as a hexadecimal digit. The enable pulses every 25 million clocks. At 100 MHz the count advances four times per second. The display decodes the Gray value, so the first digits are 0, 1, 3 and 2.

![Clock enable, Gray counter and seven-segment decoder connected in the Diagram editor with the counter selected](images/diagram.png)

1. Select b1 and change **Divide by** to 4 for simulation. Expand **Verilog preview** to inspect graph_top. Clock and synchronous active-high reset are shared.
2. Select b2. Its enable should read b1.tick. Choose **Constant 1** to count every cycle, or switch back to b1.tick. Outputs are labeled u for unsigned or i for signed followed by the bit width.
3. Select b3 and inspect digit. It takes bits 3 through 0 of b2.gray. Set **First bit** to 4 to show bits 7 through 4. The blank input is tied low. Only unsigned buses can be sliced.
4. Filter the catalog, choose a core and use **+ Add block**. Select its inputs below the diagram. Unconnected inputs become external ports. Outputs are available to other blocks and on graph_top. A link cannot create feedback or drive an input twice. Asynchronous reset inputs stay external. Version 1 supports one clock domain and default IP parameters apart from the clock divider.
5. Use **Save diagram** to keep a versioned JSON file. Use **Open** to restore it. Save before changing projects. **Export Verilog** creates a standalone file. **Add to project** puts graph_top.v into the open project. The file includes each referenced module once. Remove duplicate module definitions from your project before compiling.

For a quick check, load the exported file in **Virtual FPGA** with **Generic FPGA** selected. Choose **Custom ports** with top graph_top and map clk rst led=b2_gray. Step four clocks at a time. See the [CLI example](cli.md#build-a-block-diagram) for scripted exports.
