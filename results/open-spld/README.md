# Vendor-Free Small PLD (SPLD) Fitter (`scripts/open_spld.py`)

`scripts/open_spld.py` synthesizes Verilog with Yosys and emits standard JEDEC
(`.jed`) fuse maps for 284 order codes across 29 devices and 25 layouts of
classic SPLDs, using only the Python standard library and Yosys.

Every supported layout is independently cross-checked against MAME `jedutil`
(24 layouts) or against the Galette-verified `GAL20RA10` prefix (`PAL20RA10`,
3,210 fuses matching `GAL20RA10` fuses `0..3209` bit-for-bit). Every generated
image is marked `"status": "unverified"` because it has not been verified on
physical silicon.

## Covered Families (284 order codes, 29 devices, 25 layouts)

| Family | Devices | Layouts | Fuses | Packages | Independent Decoder |
|---|---|---|---|---|---|
| 20-pin Small Comb PAL | PAL10H8, 10L8, 12H6, 12L6, 14H4, 14L4, 16H2, 16L2, 16C1 | 9 | 320–512 | DIP20, CERDIP20, PLCC20, SOIC20 | MAME `jedutil` |
| 24-pin Small Comb PAL | PAL12L10, 14L8, 16L6, 18L4, 20L2, 20L10 | 6 | 480–1,600 | DIP24, CERDIP24, PLCC28, PLCC28_AB | MAME `jedutil` |
| 24-pin XOR Registered PAL | PAL20X4, PAL20X8, PAL20X10 | 3 | 1,600 | DIP24, CERDIP24, PLCC28, PLCC28_AB | MAME `jedutil` |
| Programmable-Polarity PAL | AmPAL18P8 | 1 | 2,600 | DIP20, CERDIP20, PLCC20, LCC20 | MAME `jedutil` (`AMPAL18P8`) |
| Async Registered PAL | PAL20RA10 | 1 | 3,210 | DIP24, CERDIP24, PLCC28, PLCC28_AB | `GAL20RA10[:3210]` (Galette) |
| ICT PEEL | PEEL18CV8, PEEL22CV10A | 2 | 2,696 / 5,828 | DIP20/24, PLCC20/28, SOIC20/24 | MAME `jedutil` (`18CV8`, `PAL22V10`) |
| Signetics / Philips FPLA | 82S153/PLS153/PLS153A, 82S100/PLS100, 82S101/PLS101 | 3 | 1,842 / 1,928 | DIP20/28, CERDIP20/28, CDIP28, PLCC20/28 | MAME `jedutil` (`PLS153`, `82S100`/`PLS100`, `82S101`/`PLS101`) |

## Excluded Families (No Independent Second-Source Fuse Map)

The following candidate families were investigated and intentionally excluded
because no independent open-source decoder or conflict-free second source is
available:

- **Altera EP310 / EP320**: absent from MAME `jedutil`, prjcombine, and Galette; no independent decoder available.
- **Ricoh EPL10P8..EPL16RP4**: disabled behind `#if defined(ricoh_pals)` in MAME 0.264 `jedutil` and not enabled in the reference binary.
- **Signetics / Philips PLS173 and PLS105**: not implemented in MAME `jedutil`.
- **PAL20C1**: MAME `jedutil.cpp` maps pins 18 and 19 to two disjoint 8-row halves (`0..280` and `320..600`), which conflicts with the datasheet's shared 16-row complementary output structure; excluded rather than guessing.

## Package & Pin Rules

- **20-pin packages** (`DIP20`, `CERDIP20`, `PLCC20`, `LCC20`, `SOIC20`) map physical pins `1..20` 1:1.
- **24-pin packages** (`DIP24`, `CERDIP24`, `SOIC24`) map physical pins `1..24` 1:1.
- **28-pin PLCC (`PLCC28`) on 24-pin layouts** uses the JEDEC 28-to-24 mapping (physical pins `1, 8, 15, 22` are NC and rejected).
- **`PLCC28_AB`** is the older pinout of the MMI and AMD `NL` codes. Pins `5, 8, 11, 19` are NC, and the 24 signals follow in order (AMD 1990 pp. 2-154 and 2-191). `PAL20RA10-20CFN` has the JEDEC pinout and `PAL20RA10CNL` has this one.
- **28-pin FPLAs** (`DIP28`, `CERDIP28`, `CDIP28`, `PLCC28` for 82S100/PLS100/82S101/PLS101) map physical pins `1..28` 1:1. Pin 19 is dedicated active-low `/CE`.
- **PAL20X4 / 20X8 / 20X10**: pin 1 is dedicated rising-edge `CLK`, pin 13 is dedicated active-low `/OE` for registered pins. Registered pins use 2+2 XOR product-term decomposition (`cover_xor`); combinational outputs have 3 data product terms plus 1 OE term.
- **PEEL18CV8 / PEEL22CV10A**: support programmable polarity, global asynchronous clear/reset (`AC`/`AR`), synchronous preset (`SP`), and explicit register `init` values (`0` or `1`, via power-up reset `Q=0` + output polarity).
- **PLS153 / PLS100 / PLS101**: share identical product terms across outputs in the programmable OR plane (32 shared PTs on PLS153 + 10 OE PTs; 48 shared PTs on PLS100/PLS101).

## Order Codes

A code is listed only if the page named here prints it, or prints the rule that forms
it, and the same document shows the pinout. The makers use different suffixes, so
`PAL10H8CN` (MMI) and `PAL10H8NC` (National) are both real, but `PAL10H8ACN` is not.

| Codes | Rule | Source |
|---|---|---|
| Small 20-pin PAL, MMI | `CN` `CJ` `CNL` `CSG`, standard grade only | AMD/MMI 1988 p. 5-56, pinouts pp. 5-57, 5-58 |
| Small 20-pin PAL, National | none, `A` or `A2`, then `NC` `JC` `VC` (no `AVC`) | National 1990 p. 2-13 |
| Small 24-pin PAL, MMI | `CNS` `CJS` | AMD/MMI 1988 p. 5-147 |
| Small 24-pin PAL, National | none or `A`, then `NC` `JC` `VC` | National 1990 p. 2-55, PLCC pinout p. 2-54 |
| PAL20L10, 20X4, 20X8, 20X10, AMD | `A` grade only, `CNS` `CJS` `CNL` | AMD 1990 p. 2-192, pinouts p. 2-191 |
| PAL20L10, 20X4, 20X8, 20X10, National | none or `A`, then `NC` `JC` `VC` (no PLCC for PAL20L10) | National 1990 p. 2-72, PLCC pinout p. 2-70 |
| AmPAL18P8 | `B` `A` `AL` `L` `Q`, then `PC` `DC` `DE` `JC` `LC` `LE` | AMD/MMI 1988 p. 5-203, AMD 1990 p. 2-99 |
| PAL20RA10 | `-20` with `CNS` `CJS` `CFN`, standard with `CNS` `CJS` `CNL` | AMD 1990 p. 2-155, pinouts p. 2-154 |
| PEEL18CV8 | `P` `J` `S`, `I` for industrial, speed. `-5` only as `PEEL18CV8J-5` | ICT 1994 pp. 1-10, 1-11, 3-10 |
| PEEL22CV10A | `P` `J` `S`, `I` for industrial, speed or `L-15` | ICT 1994 pp. 1-12, 1-13 |
| 82S153 | `N82S153N`, `N82S153F`, `S82S153F` | Signetics 1981 p. 63 |
| 82S100, 82S101 | `N` commercial with `N` `F` `I`, `S` military with `F` `I` | Signetics 1981 p. 3, 1977 p. 17 |
| PLS153, PLS153A | `PLS153N`, `PLS153AN`, `PLS153AA` | Signetics 1987 pp. 4-11, 4-17 |
| PLS100, PLS101 | `N` (DIP) and `A` (PLCC) | Signetics 1987 pp. 6-4, 6-5 |

These codes are left out:

- MMI 24-pin `CNL`: its drawing names no pins.
- PEEL22CV10A-5: its data sheet (p. 3-37) is marked "Advanced".
- Military PAL codes and the National `XV` codes.

## Data Books

| Book | SHA-256 of the file |
|---|---|
| [AMD PAL Device Data Book, 1990](https://bitsavers.org/components/amd/programmable_logic/1990_AMD_PAL_Device_Data_Book_Bipolar_and_CMOS.pdf) | `9f399aec80a1b7531b3476ab0d6e9d1cc0036ce397092bc28b0a3ca77b87f5f9` |
| [AMD/MMI PAL Device Data Book, 1988](https://bitsavers.org/components/amd/_dataBooks/1988_AMD_PAL_Device_Data_Book.pdf) | `4aac0fca854549d518272dbd99f87a89dc713fed947bc0ee563448a9c5fda7e6` |
| [National Programmable Logic Devices Data Book and Design Guide, 1990](https://bitsavers.org/components/national/_dataBooks/1990_National_Programmable_Logic_Devices_Data_Book_and_Design_Guide.pdf) | `bae85095a415b05c3015947b3981ff10b221b19b46e9eb3cf24a82dbcb8ffc19` |
| [ICT PEEL Products Data Book, 1994](https://bitsavers.org/components/ict/1994_ICT_PEEL_Products_Data_Book.pdf) | `b0660c6c2b63bbd6933cdbaf92bb17fdcf5776b3481ac0fdee9d2a71ade96e8c` |
| [Signetics Integrated Fuse Logic, 1981](https://bitsavers.org/components/signetics/_dataBooks/1981_Integrated_Fuse_Logic.pdf.pdf) | `39a07527b09dfc118227116430724975409c5064f4735163e323d24bbfc6cc27` |
| [Signetics Programmable Logic Data Manual, 1987](https://bitsavers.org/components/signetics/_dataBooks/1987_Signetics_pldData.pdf) | `16a02a2b52aac8455b879a2a241927f08bcd056e84260204109ed15bbb3eadf0` |
| [Signetics Field Programmable Logic Arrays, 1977](https://bitsavers.org/components/signetics/_dataBooks/1977_Signetics_Field_Programmable_Logic_Arrays.pdf) | `2890562aa1e2e51c3c02b912e2dff05fb7a3f120c16363a8c5f0dccb9c218708` |

## Timing

The [timing table](../../scripts/open_spld_timing.py) holds the worst-case values of each
speed grade, with the page for the grades of this fitter. All 284 codes have a row.
Commercial codes use the commercial columns, and industrial and military codes use theirs.
The GAL, PAL and ATF15xx fitters use the same table. A grade without a source reports
`"available": false`.

`summary.json` has a `timing` object with these bounds. A value is `null` if the design
has no such path or the data sheet does not give a delay that it needs. `notes` gives the
reason for the second case.

| Key | Path |
|---|---|
| `input_to_output_ns` | Input pin to output pin, including output enable terms |
| `output_enable_ns` | Input pin to output enable or disable |
| `reset_to_output_ns` | Asynchronous reset or preset pin to output pin, also through later logic |
| `clock_to_output_ns` | Clock pin to output pin, also through later logic |
| `setup_ns` | Input pin to clock, with the synchronous preset |
| `max_clock_mhz` | Register to register, never above the fMAX of the data sheet and rounded down |

`estimated_mhz` appears only for designs with a register-to-register path. Each extra pass
through the array adds a full array delay.

- If a data sheet does not guarantee the clock-to-feedback delay (the AMD books), a path from a register through logic to a pin is counted as tCO plus tPD.
- Where two pages disagree, the slower value is used. The S82S153 is 60 ns on p. 63 and 55 ns on p. 65 of the 1981 book.
- The standard PAL16C1 is 40 ns from MMI (1988 p. 5-59) and 35 ns from National (1990 p. 2-5). The code suffix selects the row.
- A register that clocks or resets another register is not estimated.
- The dedicated clock enable, `/OE` and `/CE` pins are not part of the estimate.
- The values are data sheet limits, not measurements on a chip.

## Usage Example

```bash
python scripts/open_spld.py --device PEEL18CV8P-15 \
  --source results/open-spld/peel.v --pcf results/open-spld/peel18.pcf \
  --top top --yosys yosys --out build/peel18
```

## Verification Sweep

`results/open-spld/sweep.csv` records all 284 order codes built through Yosys,
round-tripped through `open_spld.py`, and independently cross-checked via
`tests/nextpnr/test_open_spld.py --sweep`.
