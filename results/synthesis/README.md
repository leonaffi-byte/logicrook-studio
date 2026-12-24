# Synthesize for a device

Use **Synthesis and bitstreams…** in Studio’s project menu to compare how a design maps to different FPGA families. Search for a part or an alias, select a row and choose **Synthesize**. **Export** copies the results to a new or empty directory. Your physical build target, constraints and last implementation report stay unchanged.

The native CLI has the same feature. From a source checkout with the toolchain installed, run

```sh
fpgaflow devices --family synth
fpgaflow devices --device XC6SLX9
fpgaflow synth tests/nextpnr/serial_crc.v --top serial_crc --device XC6SLX9 -o mapped-crc
```

You can also pass a project directory. The command reads `SRCS`, `TOP` and `DEVICE` from `design.cfg`. Override the target with `--device` and the top module with `--top`. Include headers when passing individual source files. VHDL requires GHDL.

## What the result means

A successful run produces a Yosys netlist in `synth.json`, a report with the mapper and top-level cell counts in `synthesis.json`, and a tool log in `synth.log`. The counts describe the mapped top module. Density, package, speed grade, pin assignments, timing, hard peripherals and board compatibility remain unchecked. Synthesis alone does not prove equivalence or generate a programming file.

The native catalog offers 416 synthesis targets across 51 family labels. These include 413 device models and three architecture or process profiles. Use a listed name or exact alias. Models with the same mapper share the family mapping.

- [AMD and Xilinx](xilinx.md) cover 264 models from Virtex and Spartan-II through UltraScale+.
- [Intel](intel.md) covers 57 base devices and 578 exact order codes. The [Quartus sweep](../quartus/README.md) produced 71 SOFs across all 57 models.
- [Other vendors](other.md) cover 95 targets from Achronix, Analog Devices, Anlogic, Efinix, Lattice, Microchip, NanoXplore and QuickLogic. Titanium and Topaz use logic mapping with block RAM inference disabled.

Use `fpgaflow devices --status external` to list 409 targets with a separate [external bitstream driver](../bitstreams/README.md). Use `--status synth-only` for the seven remaining targets. Many devices with physical flows also accept `synth`. For those, use `build` to run implementation. The older Python CLI does not include the native synthesis command.

## Reproduce the checks

[The counter test](../../tests/yosys/check_synthesis.py) exercises one target for each of the 34 mapper configurations. It checks the report against the netlist, records [register and cell counts](mappings.csv) and checks refusal of unsupported devices, invalid tops, accidental overwrites and physical builds for synthesis-only targets. It also checks SystemVerilog headers. Add `--vhdl` to exercise mixed-case VHDL entities with GHDL.

```sh
python tests/yosys/check_synthesis.py --cli gui/target/debug/fpgaflow --vhdl
```

On Windows, append `.exe` to the executable name. The Rust tests check every catalog name and alias. No hardware tests were performed.
