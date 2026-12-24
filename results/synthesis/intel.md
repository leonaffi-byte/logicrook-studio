# Intel FPGA synthesis and optional Quartus builds

The [Intel name table](../../lib/synth_intel.tsv) contains 57 device names and 578 exact part aliases. The native `fpgaflow synth` command accepts either spelling and maps logic to one of four experimental [Yosys Intel targets](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_intel.html). Package, speed, capacity and board wiring do not influence this family-level mapping.

| Family | Device names | Part aliases | Yosys family | Mapped LUT |
|---|---:|---:|---|---|
| MAX 10 | 32 | 262 | `max10` | `fiftyfivenm_lcell_comb` |
| Cyclone IV E | 9 | 158 | `cycloneive` | `cycloneive_lcell_comb` |
| Cyclone IV GX | 8 | 61 | `cycloneiv` | `cycloneiv_lcell_comb` |
| Cyclone 10 LP | 8 | 97 | `cyclone10lp` | `cyclone10lp_lcell_comb` |

```sh
fpgaflow synth tests/nextpnr/serial_crc.v --device EP4CE22F17C6 --top serial_crc -o mapped-crc
```

The [catalog generator](../../scripts/synth_intel_catalog.py) queried Quartus Prime Lite 23.1std.1 Build 993 with the [device Tcl API](https://www.intel.com/programmable/technical-pdfs/683432.pdf#page=149). It groups names returned by `get_part_list -family` using `get_part_info -device`. A prefix alone can be misleading. For example, Quartus groups `EP4CGX30CF23C6` under `EP4CGX30A`. Names include engineering samples listed by this release. The table does not indicate availability for purchase. The native synthesis command uses the checked-in table and runs without Quartus.

```sh
python scripts/synth_intel_catalog.py --check
python tests/yosys/test_synth_intel.py
```

Set `INTEL_TEST_TOOLS` to the LogicRook toolchain root to include [mapped simulation](../../tests/yosys/test_synth_intel.py). Yosys 0.70+post and Icarus passed 1,024 cycles of the [serial CRC](../../tests/nextpnr/serial_crc.v) against RTL on each family. In a separate synthesis probe the [eight-lane CRC](../../designs/crc8_hx1k/crc8.v) mapped to 857 family LUTs and 400 `dffeas` registers on each target and passed `check -assert`. These checks cover logic and registers. Yosys warns that Cyclone 10 LP block RAM mapping is unavailable. Its `synth_intel_alm -family cyclone10gx` probe failed on missing timing entries for `MISTRAL_NOT`, so the table excludes Cyclone 10 GX. See the separate [Cyclone V flow](../cyclonev/README.md).

## Optional Quartus SOF export

[build_quartus.py](../../scripts/build_quartus.py) is an explicit standalone path for producing an **unverified SOF** from HDL. It requires a separate Quartus Prime installation with the selected device family and an exact part alias from the table. It invokes Quartus synthesis, fitting, assembly and timing analysis from source. No Quartus files are distributed with LogicRook. The script never programs a board.

For a software example, save this counter as `top.v`.

```verilog
module top(input clk, output [1:0] led);
    reg [23:0] count = 0;
    always @(posedge clk) count <= count + 24'd1;
    assign led = count[23:22];
endmodule
```

Use `pins.qsf` with the clock and first two LEDs from the [DE10-Lite panel](../../lib/virtual_boards.tsv).

```tcl
set_location_assignment PIN_P11 -to clk
set_location_assignment PIN_A8 -to led[0]
set_location_assignment PIN_A9 -to led[1]
```

```sh
python scripts/build_quartus.py --device 10M50DAF484C7G --top top --source top.v --qsf pins.qsf --clock clk --mhz 50 --io-standard "3.3-V LVTTL" --out de10lite-run
```

Use `--quartus-sh` for an executable outside PATH. Repeat `--source` in compilation order for self-contained Verilog, SystemVerilog or VHDL files. The script gives each source a private filename. Include trees, external initialization files, IP projects and user Tcl are outside its scope. It accepts just the location syntax shown above, optionally braced port names, empty lines and whole-line `#` comments. Use a single scalar primary clock and one explicit I/O standard for all pins.

Choose a new output directory each time. The script checks the fitted part, total pin count, absence of virtual pins, user-assigned name and location of every pin, I/O standards and the reported base clock before exporting `logic.sof`. Inspect `quartus.log`, `logic.fit.rpt`, `logic.pin` and `logic.sta.rpt` for warnings. A generated image does not establish timing closure, I/O delays, power-up behavior, electrical compatibility, equivalence or hardware operation. Confirm board revision, wiring, bank voltages, configuration pins and unused pin behavior independently.

## Software build evidence

The [Quartus tests](../../tests/nextpnr/test_quartus.py) built these 50 MHz counters with Quartus Prime Lite 23.1std.1. The last two runs used artificial package pins selected from a preliminary fit. They have no board association.

| Part | HDL | Clock, LED0, LED1 | Standard | SOF bytes |
|---|---|---|---|---:|
| `10M50DAF484C7G` | Verilog | P11, A8, A9 (DE10-Lite) | 3.3-V LVTTL | 3,216,528 |
| `EP4CE22F17C6` | Verilog | R8, A15, A13 (DE0-Nano) | 3.3-V LVTTL | 703,984 |
| `10CL025YU256C8G` | SystemVerilog | E2, A6, L7 | 2.5 V | 703,990 |
| `EP4CGX15BF14C6` | VHDL | J7, A7, A8 | 2.5 V | 459,001 |

Two additional MAX 10 trials produced no exported image. Quartus automatically placed an omitted LED, which the script rejected. Assigning an LED to `PIN_Z99` failed fitting. The [broader sweep](../quartus/README.md) now covers 71 exact aliases across all 57 models. The remaining 507 aliases have no individual result in that sweep. No hardware was used.

Run `python tests/nextpnr/test_quartus.py` for the offline checks. To include compilation of the four examples and two invalid pin tests, set the `QUARTUS_SH` environment variable to the Quartus shell executable before running the same command.
