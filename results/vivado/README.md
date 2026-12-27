# Vivado bitstream export

[build_vivado.py](../../scripts/build_vivado.py) runs a separately installed, licensed Vivado on a clocked RTL design. It accepts full Vivado part names under the Virtex-7, UltraScale and UltraScale+ entries in [the Xilinx catalog](../../lib/synth_xilinx.tsv). The catalog has 106 candidate models across these nine families. Installed part data and license coverage determine which can actually build. No vendor binaries or part data are included. This optional script leaves the native synthesis and open implementation flows unchanged.

**Test status.** A Tcl fixture exercised the batch script on Windows and Ubuntu in WSL. No Vivado installation was available for a vendor run, no bitstream from this flow has been validated and no hardware was used. Output is always **unverified**.

## Run a build

Use a Vivado command prompt or shell with the matching tool environment. Supply your own top module and constraints for the exact part and board. For example, this command uses a Zynq UltraScale+ MPSoC part name.

```sh
python scripts/build_vivado.py --device xczu7ev-ffvc1156-2-e --top top --source top.sv --xdc board.xdc --out zynq-build
```

- Pass `--vivado` with the path to the Vivado launcher when it is absent from PATH. Use a new output directory each time.
- Repeat `--source` in compilation order for standalone Verilog, SystemVerilog or VHDL-2008 files. The script stages copies under generated file names. Relative includes, data files, IP projects, block designs and external library setup are outside this interface.
- **Use only HDL and constraints you trust, because Vivado runs the Tcl commands in an XDC file.** The driver copies the file unchanged and does not check its contents. It loads it with `read_xdc` and never with `-unmanaged`, so Vivado itself should accept only the [XDC commands](https://docs.amd.com/r/2026.1-English/ug903-vivado-using-constraints/Entering-XDC-Constraints) and, of the general Tcl commands, [`set`, `list` and `expr`](https://docs.amd.com/r/2023.1-English/ug903-vivado-using-constraints/About-XDC-Constraints). That limit comes from AMD's guide and was not tested here. Set `PACKAGE_PIN` and `IOSTANDARD` explicitly on every external port bit. Supply clock constraints and appropriate board timing constraints. Do not waive or downgrade errors to obtain a bitstream.
- The output covers programmable logic. Processor setup, board boot images, programming and hardware tests are separate tasks.

## What must pass

The driver limits model selection to the catalog and asks [Vivado get_parts](https://docs.amd.com/r/2022.1-English/ug835-vivado-tcl-commands/get_parts) for one exact match. It compares the name, device and package, then checks the synthesized part again. A base name or wildcard cannot authorize a substitute package.

The [non-project flow](https://docs.amd.com/r/2026.1-English/ug892-vivado-design-flows-overview/Non-Project-Mode-Tcl-Script-Example) checks I/O assignments before placement, optimizes, places and routes. It requires [complete routing without route errors](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/report_route_status), no error or critical warning in the bitstream DRC deck, a clock and nonnegative finite slack on the worst reported setup and hold paths. Review [the timing summary](https://docs.amd.com/r/en-US/ug835-vivado-tcl-commands/report_timing_summary) for unconstrained paths and missing or incorrect exceptions. A positive slack value only applies to paths covered by timing constraints.

The new output directory holds `build.tcl`, `vivado.log` and the reports available from that run. On success, review `io.rpt`, `utilization.rpt`, `routing.rpt`, `timing.rpt` and `drc.rpt`. The script publishes `design.bit` only after a successful Vivado exit, completion marker, nonempty reports and checks of the [.bit container](https://www.fpga-faq.com/FAQ_Pages/0026_Tell_me_about_bit_files.htm), device/package field, payload length and synchronization word. These checks cannot establish functional equivalence, electrical compatibility or full timing coverage.

## Tests

Run `python tests/nextpnr/test_vivado.py -v` with Python and either `tclsh` or Python's Tkinter module. Offline tests exercise a synthetic .bit file, exact target checks, pin and clock errors, negative slack, incomplete routing, DRC failures, missing reports, failed exits and preservation of previous output.

For an opt-in real build, set `TEST_VIVADO` to the launcher path, `TEST_PART` to the exact part and `TEST_XDC` to a trusted XDC for a scalar input `clk` and output `led`. Constrain the clock period and the electrical properties and pin locations of both ports. The test builds a 24-bit counter in a temporary folder and discards the image.
