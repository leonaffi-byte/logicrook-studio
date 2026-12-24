# Optional Efinix bitstream build

**Experimental, vendor execution unverified.** No Efinity installation was found in the
Windows or WSL test environment. The standalone driver accepts projects for the 8 Trion,
14 Titanium and 7 Topaz models listed in [the synthesis catalog](../../lib/synth_other.tsv).
The installed Efinity version, device database and license determine which packages and
timing models can actually compile. No model has been validated here on silicon.

## Build

Activate your licensed Efinity environment and run the adapter with a Python interpreter
that can also run the vendor's `scripts/efx_run.py`. Use a trusted project. HDL, SDC and
vendor project options may access other files or run code. The build directory isolates
generated files and provides no security sandbox.

```sh
python scripts/build_efinity.py --project board/blinky.xml --device Ti60F225 --out build/ti60-1 --efx-run /path/to/efinity/scripts/efx_run.py
```

The driver also checks `FPGAFLOW_EFX_RUN`, PATH, then `EFINITY_HOME/scripts/efx_run.py`.
The output directory must be new. A failed attempt can leave diagnostics in that directory.
Use another directory for a retry.

* Supply the case-sensitive packaged device name as it appears in the project.
  The driver checks the catalog model, family, XML device and companion
  `blinky.peri.xml` device together. It retains the project's top and timing model.
  Efinity validates package availability. The driver has no independent package database.
* Use the separate Interface Designer flow. Assign GPIO sites and I/O standards in
  the companion file. Include one project SDC with a direct `create_clock` command.
  Check pins, bank voltages, timing exceptions and clock coverage for the actual board.
* Use a simple project name, default work directories and explicitly listed project-local
  Verilog, SystemVerilog or VHDL files. The adapter stages the XML pair, listed HDL
  (including listed .vh/.svh files) and SDC. Generated IP, file lists, external sources,
  unlisted include files, other assets and unified-flow projects are outside this subset.
  Absolute location metadata in older XML files is redirected in the staged copies.

The [Efinity CLI guide, compilation commands](https://www.efinixinc.com/docs/efinity-command-line-v1.0.pdf#page=6)
documents `efx_run.py blinky.xml --flow compile` for synthesis, place and route and
flash HEX generation. The adapter never requests programming. It requires a successful
process plus new map, pinout, P&R and timing reports and the named HEX file under
`project/outflow`. See the [Efinity file reference](https://www.efinixinc.com/docs/efinity-ug-v16.1.pdf#page=147).
It exports the unchanged flash image as **design.hex** and records the target, command
and SHA-256 digest in `build.json`. Review `efinity.log` and the reports for warnings and
timing closure. An exported image does not establish positive slack or correct board wiring.

The image check expects one hex byte per line, rejects short or blank payloads and
cross-checks a decoded Device field when present. This is a format sanity check only.
See [openFPGALoader's Efinity HEX reader](https://github.com/trabucayre/openFPGALoader/blob/master/src/efinixHexParser.cpp).
XML field names follow Efinix's [Titanium project](https://github.com/Efinix-Inc/evsoc/blob/HEAD/cam_single/Ti60F225_dsi/edge_vision_soc.xml)
and [matching periphery design](https://github.com/Efinix-Inc/evsoc/blob/HEAD/cam_single/Ti60F225_dsi/edge_vision_soc.peri.xml).
These examples illustrate the XML structure and include IP beyond this driver's subset.

## Offline tests

`python tests/nextpnr/test_efinity.py -v` runs six tests using a temporary stand-in
Python process. They exercise model matching, project and constraint checks, staging,
command arguments, stale files, failed runs, missing reports and malformed images.
The fixtures produce no usable FPGA configuration.
