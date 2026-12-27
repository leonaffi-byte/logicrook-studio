# Libero SoC fabric export

[build_libero.py](../../scripts/build_libero.py) creates a new project for a clocked HDL design using a separately installed and licensed Microchip Libero SoC. It requests a **fabric-only DAT**. The driver never invokes device programming, configures a programmer or changes security settings.

**Test status.** The generated Tcl ran against simulated vendor commands on Windows and Ubuntu in WSL. No Libero installation was available. There is no vendor-produced DAT or hardware result from these tests. Every image is **unverified**.

## Run a build

Use a shell configured for Libero, its device data and licenses. A plain RTL project needs standalone HDL, an I/O PDC and a timing SDC. Pass the exact die, package, speed, part range and core voltage shown by Libero for your design. For example, the following command targets an MPF100T.

```sh
python scripts/build_libero.py --device MPF100T --package FCG484 --speed=-1 --range EXT --voltage 1.0 --top top --source top.v --pdc board.pdc --sdc clocks.sdc --out libero-build
```

- Add `--libero` with the installed launcher path if it is unavailable on PATH. Each run needs a new output directory.
- Repeat `--source` for standalone Verilog, SystemVerilog or VHDL sources. Inputs are staged under generated names. Relative includes, files for initializing memories, SmartDesign component libraries and processor configuration are outside this flow.
- **Use only HDL and constraints you trust, because Libero runs the Tcl commands in PDC and SDC files.** The driver copies both files unchanged. Supply an explicit primary `create_clock` in the SDC and all applicable I/O constraints and exceptions. Review timing coverage and warnings even when the command succeeds.
- Use one fixed `set_io` per port bit. The [PolarFire PDC guide](https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/swdocs/libero/pf_pdc_ug_2025_1.pdf#page=3) uses `-port_name`, `-pin_name`, `-fixed true` and `-io_std`. For [SmartFusion2 and IGLOO2](https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/core-docs/Libero/2022_2/tool/pdc_ug.pdf#page=11), use the positional port name, `-pinname`, `-fixed yes` and `-iostd`. The checker handles simple port names and numeric bus indices, brace quoting, line continuations and option/value pairs. It rejects duplicate, missing or changed assignments in the exported I/O PDC. It cannot independently count external ports or establish board electrical compatibility.

## Scope

The [catalog](../../lib/synth_other.tsv) contains 38 candidate base models and 70 aliases under `sf2` and `polarfire`. An alias passes through as the exact die string. A density label may require a specific suffix in Libero. The vendor tool decides whether the complete target combination is available. The driver uses SmartFusion 2, IGLOO 2, PolarFire or PolarFireSoC as the project family, including applicable Core and RT variants. [Microchip's 2025.1 release overview](https://www.microchip.com/en-us/about/media-center/blog/2025/advancing-fpga-design-with-libero-soc-design-suite-v2025-1) describes the expanded Core and RT device coverage. SoC entries target programmable logic only. The export excludes processor boot images, eNVM, sNVM and external flash images.

The driver follows the [Libero SoC 2025.1 Tcl reference](https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/swdocs/libero/libero_soc_tcl_cmd_ref_ug_2025_1.pdf#page=26) for the HDL project, linking constraints and invoking synthesis, place and route, timing verification and array data generation. [The PolarFire SoC video kit example](https://github.com/polarfire-soc/polarfire-soc-video-kit-reference-design/blob/master/MPFS_VIDEO_KIT_TSN_REFERENCE_DESIGN.tcl) illustrates the SoC family setting. Only PolarFire targets call `generate_design_initialization_data`. The [export command](https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/swdocs/libero/libero_soc_tcl_cmd_ref_ug_2025_1.pdf#page=68) requests the default trusted-facility FABRIC component.

Review `build.tcl`, `libero.log`, `states.txt`, `routed.pdc`, and any copied vendor reports and `tool.log`. An unsuccessful tool state, timing violation, missing completion record or inconsistent PDC prevents publication. The export directory must contain a single DAT named for the top. The driver checks the header and image lengths using [SPI-DirectC table 4-1](https://ww1.microchip.com/downloads/aemDocuments/documents/FPGA/core-docs/DirectC/2022_1/spi_directc.pdf#page=17) before publishing `design.dat`. This is a basic container check. It does not identify the silicon or prove the configuration implements the RTL.

Run `python tests/nextpnr/test_libero.py -v` using either `tclsh` or Python with Tkinter. The [fixture tests](../../tests/nextpnr/test_libero.py) check catalog selection, both pin syntaxes, stage order, failure handling, the DAT length guard and preservation of existing outputs.
