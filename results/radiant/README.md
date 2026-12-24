# Optional Lattice Radiant bitstream builds

**Experimental and unverified.** This adapter drives a separately installed, licensed Lattice Radiant toolchain. The development system had Diamond, iCEcube2 and the open Nexus tools. No Radiant installation was found on Windows or Linux, so no Radiant build or hardware test was performed. Use a release that enables the exact device for implementation and bitstream export. Some releases require additional access for particular parts. Check the [Radiant release notes](https://www.latticesemi.com/radiant) before choosing a device.

The [part table](../../lib/radiant_parts.tsv) lists 119 exact order codes across nine previously synthesis-only models. The [Certus-NX data sheet, section 6.2](https://www.latticesemi.com/api/document/download?id=52890#page=154) supplies 109 commercial, industrial and automotive orders for LFD2NX-9, 15, 17, 25, 28, 35 and 65. The [CrossLink-NX-33 and CrossLinkU-NX data sheet](https://www.latticesemi.com/api/document/download?id=53543#page=97) supplies ten orders for LIFCL-33 and LIFCL-33U. These are part numbers from the data sheets. Radiant itself must accept each part. No other die is substituted.

## Build

Run this command from the source tree with your own HDL and PDC files. Choose an output directory that does not exist yet.

```sh
python scripts/build_radiant.py --device LFD2NX-17-8MG121I --source counter.v --top counter --pdc pins.pdc --out radiant-counter --radiant /path/to/radiant/bin/lin64/radiantc
```

On Windows, use Radiant's `bin/nt64/pnmainc.exe`. Configure `--radiant`, set `FPGAFLOW_RADIANT` to the executable path, or place the executable on PATH. Diamond's similarly named tool cannot run this flow. Repeat `--source` in compilation order for standalone Verilog, SystemVerilog or VHDL files. Source files are staged under generated names. File-relative includes, memory files, custom libraries, IP blocks and project scripts are unsupported.

Give each physical port bit one location and one LVCMOS standard. Specify at least one positive clock period in nanoseconds on a scalar input. Use single-line commands, braced names and whole-line comments. These example values show the syntax only. Consult your board schematic for real locations, bank voltages and periods.

```tcl
ldc_set_location -site {A1} [get_ports {clk}]
ldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports {clk}]
ldc_set_location -site {B2} [get_ports {led[0]}]
ldc_set_port -iobuf {IO_TYPE=LVCMOS33} [get_ports {led[0]}]
create_clock -name {sys} -period 20.0 [get_ports {clk}]
```

## Checks and limits

The [adapter](../../scripts/build_radiant.py) stages a fresh project and runs LSE synthesis, map, place and route, and Bitgen through the [Radiant Tcl console](https://www.latticesemi.com/api/document/download?id=54984#page=19). It uses the [project command reference](https://www.latticesemi.com/api/document/download?id=53415#page=195) and [Radiant's implementation filenames](https://www.latticesemi.com/api/document/download?id=55426#page=33). The post-route timing report must be present before export. The adapter checks for the exact RDF device, assigned pin and buffer rows in the PAD report and named clocks in the TWR report. Report format variations may cause a refusal. Review the retained reports for warnings, clock periods, unconstrained paths and timing violations. Seeing a clock in a report does not establish timing closure.

Before publishing `design.bit`, the adapter checks the LSCC signature, plain Nexus preamble, Verify ID command, device ID and final Program Done command against the [Nexus sysCONFIG guide, appendix B](https://www.latticesemi.com/api/document/download?id=52790#page=123). [Table B.6](https://www.latticesemi.com/api/document/download?id=52790#page=136) supplies the nine IDCODEs. Only conventional, unencrypted, single-device images with an explicit IDCODE are accepted. The checks do not decode the complete frame contents, prove functional equivalence or verify electrical compatibility. `radiant.json` records a SHA-256 hash and marks the result unverified. The adapter never runs a programmer.

## Offline tests

Run `python tests/nextpnr/test_radiant.py -v`. Seven tests cover the exact catalog, Tcl generation and stage ordering, PDC validation, mocked process failures, report mismatches, image framing and refusal to overwrite outputs. Tcl execution uses stub commands when Python's Tcl interpreter is available. Separately, an open-tool LIFCL-17 stream from the installed Oxide packer passed the envelope check with its own IDCODE and was refused against LFD2NX-17's IDCODE. That test exercises the parser only.
