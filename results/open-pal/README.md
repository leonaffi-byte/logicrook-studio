# Fixed-output PAL16 and PAL20

LogicRook can fit standalone Verilog or SystemVerilog and generate a JEDEC file with Python, Yosys and the built-in PAL driver. Choose a [listed order code](../../lib/open_pal.tsv). The 302 orders cover 26 model names and eight logic layouts. Primary-datasheet worst-case timing (`tPD`, `tCO`, `tSU`, `fMAX`) is reported in `summary.json` under `timing` (and `estimated_mhz` for clocked designs with register-to-register paths) for 202 of the 302 codes: the sourced AMD, TI and bipolar Cypress grades. The other 100 (such as Cypress `PALC16*`) report `timing.available: false`. The -4 and -5 grades use the slower tCO of the Cypress book (4.5 and 5.0 ns, p. 2-8), because several codes are sold by both makers. The [timing notes](../open-spld/README.md#timing) list the keys and limits.

From the project root, with the native synthesis toolkit installed, try either example in a fresh output directory.

```sh
fpgaflow build --native --device PAL16L8-5PC --top top --constraints results/open-pal/16l8.pcf results/open-pal/l8.v -o pal-xor
fpgaflow build --native --device PAL20R8-5PC --top top --constraints results/open-pal/20r8.pcf results/open-pal/r8.v -o pal-shift
```

The CLI returns 3 with an **Unverified** image on successful readback. There is no programming step or hardware validation. Check the board against the exact order's datasheet. In particular, registered outputs require the physical active-low output enable to be asserted. If the HDL omits that control, the board must hold it low.

## Pin assignments and logic

Each PCF line specifies `set_io PORT NUMBER`. Use the physical number on the package. The [fitter](../../scripts/open_pal.py) converts pin numbers to logical DIP positions, rejects power and no-connect pins and records both maps in the report. For example, clock pin 1 on the DIP becomes pin 24 on a 28-pin PAL16-4 carrier. The older A/B PAL20 CNL carrier and the newer CFN and JC carriers have different maps. Check the drawing before reusing a PCF.

| Layout | Logic outputs in logical DIP order | Storage | Fuse count |
|---|---|---|---|
| PAL16L8 | 12 through 19 | Combinational | 2,048 |
| PAL16R4, R6, R8 | 12 through 19 | Center 4, 6 or 8 pins registered | 2,048 |
| PAL20L8 | 15 through 22 | Combinational | 2,560 |
| PAL20R4, R6, R8 | 15 through 22 | Center 4, 6 or 8 pins registered | 2,560 |

- The fixed inverter is included in the fit. An enabled combinational output has seven products for the complemented function and one for its enable. A register has eight products. Feedback-capable combinational pads may be used as inputs or bidirectional pads.
- Every fixed register must drive its matching output directly. Use one rising clock on logical pin 1. To control the entire bank from HDL, use the same active-low enable on every registered output, on logical pin 11 or 13. Registered PAL outputs power up HIGH (`1`) via the internal power-up reset and fixed inverting output buffer: explicit register `init=1` is accepted and `init=0` is refused. The fitter refuses unrelated enables, unsupported storage and designs that exceed its product budgets.
- Older PALs use device-specific programming voltages and algorithms. A shared logic map does not establish programming compatibility. The JEDEC contains the array with security disabled. No programmer algorithm, setup/hold, startup or electrical checks are provided.

## Checks and sources

The driver decodes each JEDEC file, checks both checksums and re-evaluates the programmed products, enables and next-state logic for all data and register combinations. The [software sweep](sweep.csv) also runs [MAME jedutil](https://github.com/mamedev/mame/blob/master/src/tools/jedutil.cpp) on every image and compares its equations with the sample design, including the active-low registered feedback. This independent check covers the logical array. Physical pin numbering is checked separately against package drawings. MAME is used only by the test.

```sh
python3 tests/nextpnr/test_open_pal.py
python3 tests/nextpnr/test_open_pal.py --yosys yosys --jedutil jedutil --sweep run.csv
```

The reference sweep used MAME 0.264 on Linux. The [catalog generator](../../scripts/open_pal_catalog.py) transcribes ordering tables from these publications.

- [AMD PAL16 family, 16492D](https://www.ardent-tool.com/datasheets/AMD_PAL16R8_Family.pdf) and [AMD PAL20 family, 16490D](https://www.ardent-tool.com/datasheets/AMD_PAL20R8_Family.pdf) give the valid combinations, package views and fuse diagrams.
- [Cypress 1994 programmable logic data book](https://bitsavers.trailing-edge.com/components/cypress/_dataBooks/1994_Cypress_Programmable_Logic_Data_Book.pdf), PDF pages 43 to 62, gives the additional bipolar grades and the PALC16 and low-power PALC16L series. The catalog collapses duplicate AMD and Cypress order strings.
- The TI [PAL16A family](https://www.ti.com/lit/ds/symlink/pal16r8am.pdf), [TIBPAL16 15 ns](https://www.ti.com/lit/ds/symlink/tibpal16l8-15m.pdf), [TIBPAL16 20 ns](https://www.ti.com/lit/ds/symlink/tibpal16r4-20m.pdf) and [TIBPAL20 20 ns](https://www.ti.com/lit/ds/symlink/tibpal20r8-20m.pdf) package addenda identify ceramic and military orders. Part markings alone are excluded.
