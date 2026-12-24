# Anlogic Eagle 4 with Tang Dynasty

The optional [TD batch adapter](../../scripts/build_anlogic.py) prepares a fresh Verilog implementation and can invoke a separately installed Tang Dynasty (TD) command-line executable. **This is an unverified integration.** The development machine had Yosys but no TD installation. We checked the real RTL port list, constraint generation and adapter behavior. No vendor build or hardware test was performed.

## Choosing an exact device

The [Eagle 4 table](https://www.anlogic.com/en/product/fpga/saleagle/eg4) and the [LogicRook synthesis catalog](../../lib/synth_other.tsv) distinguish model and package. The adapter accepts the following exact names.

| Model | Exact aliases | Database selection |
|---|---|---|
| EG4S20 | `EG4S20BG256` | Direct mapping from the [Yosys TD example](https://github.com/YosysHQ/yosys/blob/main/examples/anlogic/build.tcl) and [LiteX implementation](https://github.com/enjoy-digital/litex/blob/master/litex/build/anlogic/anlogic.py) |
| EG4S20 | `EG4S20CG324`, `EG4S20BG256B` | Matching vendor project and exported flow required |
| EG4A15 | `EG4A15BG256` | Matching vendor project and exported flow required |
| EG4D20 | `EG4D20EG176`, `EG4D20EG176B` | Matching vendor project and exported flow required |
| EG4X15 | `EG4X15BG256` | Matching vendor project and exported flow required |
| EG4X20 | `EG4X20LG144` | Matching vendor project and exported flow required |

For the seven conditional targets, use **Project → Export Tcl File for Flow** on a trusted, up-to-date TD project for the exact chip. See section 2.4 of the [Anlogic TD software manual](https://justanotherelectronicsblog.com/wp-content/uploads/2018/11/TD_User_Guide_V4.2_english.pdf#page=17). Keep the matching `example.al` and `example.tcl` together and pass `--project example.al`. The adapter checks the EG4 device in the project and reads a literal database basename and package from the export. It requires one `open_project` pointing to the same file, one `import_device`, and a package spelling matching the suffix or full alias. Other formats are refused. The adapter never executes that Tcl, loads the original project into TD, or takes sources or settings from it. A stale export could still refer to the wrong database. Re-export after any device change.

## Try a Tang Primer counter

The [counter source](../quartus/counter.v) is a portable 24-bit Verilog design with two outputs. This example uses the 24 MHz clock and two LEDs from the [LiteX Tang Primer board definition](https://github.com/litex-hub/litex-boards/blob/master/litex_boards/platforms/sipeed_tang_primer.py). Confirm board revision and voltages independently. From the repository root, create `pins.adc` with these assignments.

```tcl
set_pin_assignment {clk} { LOCATION = K14; IOSTANDARD = LVCMOS33; }
set_pin_assignment {led[0]} { LOCATION = R3; IOSTANDARD = LVCMOS33; }
set_pin_assignment {led[1]} { LOCATION = J14; IOSTANDARD = LVCMOS33; }
```

Use one primary clock in `clock.sdc`.

```tcl
create_clock -name primary -period 41.667 [get_ports {clk}]
```

Run this preparation step with Yosys or `fpgaflow-synth` on PATH. Use `--yosys PATH` for another installation.

```sh
python scripts/build_anlogic.py --device EG4S20BG256 --top top --source results/quartus/counter.v --adc pins.adc --sdc clock.sdc --out td-inputs --prepare-only
```

For a full build, use a TD version supporting the [batch invocation](https://github.com/YosysHQ/yosys/blob/main/examples/anlogic/build.sh) and select another new directory. The native CLI accepts the ADC with `--constraints`. Use `--tool PATH` for a TD executable outside PATH. Exit status 3 indicates an unverified image.

```sh
fpgaflow bitstream results/quartus/counter.v --device EG4S20BG256 --top top --constraints pins.adc --sdc clock.sdc --out td-image
```

To invoke the adapter directly, use `--adc` and optionally `--td PATH`.

```sh
python scripts/build_anlogic.py --device EG4S20BG256 --top top --source results/quartus/counter.v --adc pins.adc --sdc clock.sdc --out td-run
```

Repeat `--source` for self-contained Verilog files in compilation order. The adapter combines them before running Yosys and TD. Yosys checks hierarchy and the exact set of assigned top-level port bits. Use one explicit site and LVCMOS standard per bit, with the ADC syntax above. Keep the clock a scalar input. Include trees, vendor IP, external initialization files, other ADC commands and additional SDC constraints are outside this flow.

TD performs its own synthesis, placement, routing, timing analysis and bit generation. Inspect `ports.log`, `td.log`, `design.area` and `design.timing`. The adapter checks for successful process completion, a Tcl completion marker, nonempty reports and [Anlogic bitstream framing](https://github.com/trabucayre/openFPGALoader/blob/master/src/anlogicBitParser.cpp) before exporting `design.bit`. It rejects conflicting full part names in the header. These checks do not establish device identity when the header lacks a part, actual pin placement, timing closure, functional equivalence or electrical safety. There is no programming step.

Run `python tests/nextpnr/test_anlogic.py` for [offline checks](../../tests/nextpnr/test_anlogic.py). Set `ANLOGIC_TEST_YOSYS` to the synthesis executable to include the actual port check. TD responses and container bytes used in the tests are synthetic fixtures.
