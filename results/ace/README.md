# Experimental Speedster22i implementation

The [ACE driver](../../scripts/build_ace.py) maps Verilog or SystemVerilog with Yosys `synth_achronix`, then uses a separately installed Achronix ACE for placement, routing, final DRC, timing analysis and STAPL export. **No ACE installation was available.** The mapped design was checked with real Yosys. The Tcl commands and report handling have only run against simulated ACE responses. No vendor image or hardware result is claimed.

## Choose the exact part

The [catalog](../../lib/synth_other.tsv) has three Speedster22i models. HD680 and HD1000 appear in the [production announcement](https://www.achronix.com/press-releases/achronix-announces-production-availability-speedster22i-product-family). HD1500 is a catalog candidate only. Production availability and ACE library support for that model are unconfirmed. For every build the full part must match the chosen model, appear in ACE’s `get_part_names` list and match `get_current_partname` after routing. There is no fallback device.

The [HD1000 development kit guide, page 11](https://www.achronix.com/sites/default/files/docs/Speedster22i_DevelopmentKit_User_Guide_UG034_v1.12.pdf#page=11) identifies AC22iHD1000-F53C3. Use the actual name in your installed library. The driver implements the batch workflow described in the [Speedster22i ACE user guide](https://www.achronix.com/sites/default/files/docs/ACE_User_Guide_for_Speedster22i_FPGAs_UG001.pdf), especially pages 314, 318–320, 535–536, 543, 557, 560, 576, 581 and 595–598.

```sh
fpgaflow bitstream counter.v --top top --device HD1000 --part AC22iHD1000-F53C3 --constraints pins.pdc --sdc clock.sdc --tool /opt/ace/bin/ace -o speedster-run
```

The standalone equivalent is

```sh
python scripts/build_ace.py --source counter.v --top top --device AC22iHD1000-F53C3 --pdc pins.pdc --sdc clock.sdc --ace /opt/ace/bin/ace --out speedster-run
```

**Use only HDL and constraints you trust, because ACE runs the Tcl commands in PDC and SDC files.** Use standalone sources in compilation order and an SDC with `create_clock`. The driver passes the SDC on unchanged. Give each port bit a fixed ball and an explicit I/O standard. The following lines illustrate syntax only. Select balls and voltages from the board schematic.

```tcl
set_placement {p:clk} {b:A1} -fixed
set_property IOSTANDARD {"LVCMOS18"} {p:clk}
```

The PDC may only hold such assignments, one per line, and whole-line comments. Only PADIN, PADOUT, LUT4 and DFF primitives are allowed. Initialized registers can fail Yosys legalization. Bidirectional I/O, include trees, hard IP and placement of internal cells are outside this flow.

The script creates a fresh project, disables FPGA download and stops the run after final timing analysis. It calls `write_bitstream` explicitly. Check the pin report, placement, timing reports and logs. An exported `design.jam` has a PROGRAM action and a CRC trailer. The adapter does not recompute the STAPL CRC, prove timing closure or verify the board’s electrical configuration.

Run `python tests/nextpnr/test_ace.py` for input, Tcl and export checks. Set `ACE_TEST_YOSYS` to the synthesis executable for the additional real mapping test. These [tests](../../tests/nextpnr/test_ace.py) use Tcl through Python’s Tk bindings.
