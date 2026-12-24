# AMD and Xilinx synthesis targets

The [synthesis table](../../lib/synth_xilinx.tsv) adds 264 models in 25 families. The 31 existing [Artix-7](../../lib/artix7.tsv) and [other 7-series](../../lib/series7.tsv) models keep their own catalogs and physical flows. Virtex-7 adds 11 synthesis targets.

Separate experimental [Vivado and ISE drivers](../bitstreams/README.md) accept a full part via `bitstream --part`. The drivers have been tested offline only.

For synthesis, use the base name or a listed alias, for example `XC6SLX9` or `6slx9`. Matching ignores case and requires the entire name. Arbitrary package or speed suffixes are refused. Each row selects a Yosys family for programmable logic. The mapper does not model processors, RF converters, transceivers, HBM or other hard IP. There is no Versal mapper in the tested build.

## Part references

See AMD's [UltraScale overview, including the Spartan device table](https://docs.amd.com/api/khub/documents/dGU6Y~1b8XPqDFk5ulti6g/content#page=7), [Kria carrier card guide](https://docs.amd.com/r/en-US/ug1091-carrier-card-design/Supported-I/O-Standards) and [Kria device comparison](https://docs.amd.com/api/khub/documents/lwwUFdfst1gWnYUxm9b4PA/content#page=3). K24 and K26 are grouped with Zynq UltraScale+ MPSoC. Document numbers below identify the family data sheets.

| Yosys `yfam` | Marketing Families | Count | Primary AMD / Xilinx Documentation |
| :--- | :--- | ---: | :--- |
| `xcup` | Spartan UltraScale+ | 9 | DS890 (*UltraScale Architecture and Product Data Sheet: Overview*), DS930 (*Spartan UltraScale+ DC and AC Switching Characteristics*), UG1704 (*Spartan UltraScale+ Libraries Guide* — confirms LUT6, `DSP48E2`, `RAMB18E2`/`RAMB36E2`) |
| `xcup` | Artix UltraScale+ | 5 | DS890, DS931 (*Artix UltraScale+ FPGA Data Sheet*) |
| `xcup` | Kintex UltraScale+ | 7 | DS890, DS922 (*Kintex UltraScale+ FPGA Data Sheet*) |
| `xcup` | Virtex UltraScale+ | 17 | DS890, DS923 (*Virtex UltraScale+ FPGA Data Sheet*, covers standard, 58G PAM4, and HBM2 variants `VU3P`–`VU57P`) |
| `xcup` | Zynq UltraScale+ MPSoC | 27 | DS891 (*Zynq UltraScale+ MPSoC Data Sheet: Overview*, Tables 1–3: CG, EG, EV), DS925, Kria K24 and K26 |
| `xcup` | Zynq UltraScale+ RFSoC | 16 | DS889 (*Zynq UltraScale+ RFSoC Data Sheet: Overview*: Gen 1, Gen 2, Gen 3, and DFE `ZU63DR`–`ZU67DR`), DS926 |
| `xcu` | Kintex UltraScale | 7 | DS890, DS892 (*Kintex UltraScale FPGA Data Sheet*) |
| `xcu` | Virtex UltraScale | 7 | DS890, DS893 (*Virtex UltraScale FPGA Data Sheet*) |
| `xc7` | Virtex-7 | 11 | DS180 (*7 Series FPGAs Data Sheet: Overview*), DS183 (*Virtex-7 T and XT FPGAs*) |
| `xc6s` | Spartan-6 | 13 | DS160 (*Spartan-6 Family Overview*: LX and LXT), DS162 |
| `xc6v` | Virtex-6 | 17 | DS150 (*Virtex-6 Family Overview*: LXT, SXT, HXT), DS153 (*Virtex-6 CXT*) |
| `xc5v` | Virtex-5 | 26 | DS100 (*Virtex-5 Family Overview*: LX, LXT, SXT, TXT, FXT) |
| `xc4v` | Virtex-4 | 17 | DS112 (*Virtex-4 Family Overview*: LX, SX, FX) |
| `xc3sda` | Spartan-3A DSP | 2 | DS610 (*Spartan-3A DSP FPGA Family Data Sheet*) |
| `xc3sa` | Spartan-3A, Spartan-3AN | 10 | DS529 (*Spartan-3A FPGA Family*), DS557 (*Spartan-3AN FPGA Family*, identical logic fabric + in-system SPI flash) |
| `xc3se` | Spartan-3E | 5 | DS312 (*Spartan-3E FPGA Family Data Sheet*) |
| `xc3s` | Spartan-3, Spartan-3L | 11 | DS099 (*Spartan-3 FPGA Family*), DS313 (*Spartan-3L Low Power FPGA Family*, identical logic fabric with lower static power) |
| `xc2vp` | Virtex-II Pro (incl. Pro X) | 11 | DS083 (*Virtex-II Pro and Virtex-II Pro X Platform FPGAs*) |
| `xc2v` | Virtex-II | 11 | DS031 (*Virtex-II Platform FPGAs*) |
| `xcve` | Virtex-E (incl. Virtex-EM), Spartan-IIE | 20 | DS022 (*Virtex-E 1.8V FPGAs*), DS025 (*Virtex-EM Extended Memory*: `XCV405E`, `XCV812E`), DS077 (*Spartan-IIE 1.8V FPGAs*) |
| `xcv` | Virtex, Spartan-II | 15 | DS003 (*Virtex 2.5V FPGAs*), DS001 (*Spartan-II 2.5V FPGAs*) |

## Mapping observations

The [native counter test](mappings.csv) exercised all 15 `synth_xilinx -family` selections. Separate direct probes used Yosys 0.70+post with a 16 × 16 multiply and 32-bit accumulator, a 256 × 16 memory, an eight-bit shift register and a 1024 × 16 synchronous memory. A separate 4096 × 72 UltraRAM probe used `-uram` on `xcup`. Studio leaves that option off.

| `yfam` | Yosys Status | Exit | Multiplier / DSP (`probe`) | Carry (`probe`) | 256x16 RAM (`probe`) | 1024x16 RAM (`bram_probe`) | 8-bit SR (`probe`) |
| :--- | :--- | ---: | :--- | :--- | :--- | :--- | :--- |
| `xcup` | Supported | 0 | `1 DSP48E2` (unpacked MAC) | `8 CARRY4` | `16 RAM256X1S` | `1 RAMB18E2` (`1 URAM288` on 4Kx72 w/ `-uram`) | `1 SRL16E` |
| `xcu` | Supported | 0 | `1 DSP48E2` (unpacked MAC) | `8 CARRY4` | `16 RAM256X1S` | `1 RAMB18E2` | `1 SRL16E` |
| `xc7` | Supported (default) | 0 | `1 DSP48E1` (fused MAC) | *(in DSP)* | `16 RAM256X1S` | `1 RAMB18E1` | `1 SRL16E` |
| `xc6s` | Supported | 0 | `1 DSP48A1` (fused MAC) | *(in DSP)* | `1 RAMB8BWER` | `1 RAMB16BWER` | `1 SRL16E` |
| `xc6v` | Supported | 0 | `1 DSP48E1` (fused MAC) | *(in DSP)* | `16 RAM256X1S` | `1 RAMB18E1` | `1 SRL16E` |
| `xc5v` | EXPERIMENTAL | 0 | `1 DSP48E` (unpacked MAC) | `8 CARRY4` | `16 RAM256X1S` | `1 RAMB18` | `1 SRL16E` |
| `xc4v` | EXPERIMENTAL | 0 | `1 DSP48` (unpacked MAC) | `31 MUXCY` + `32 XORCY` | `1 RAMB16` | `1 RAMB16` | `8 FDRE` |
| `xc3sda` | EXPERIMENTAL | 0 | `1 DSP48A` (fused MAC) | *(in DSP)* | `1 RAMB16BWER` | `1 RAMB16BWER` | `8 FDRE` |
| `xc3sa` | EXPERIMENTAL | 0 | `1 MULT18X18` | `31 MUXCY` + `32 XORCY` | `1 RAMB16_S18` | `1 RAMB16_S18` | `8 FDRE` |
| `xc3se` | EXPERIMENTAL | 0 | `1 MULT18X18` | `31 MUXCY` + `32 XORCY` | `1 RAMB16_S18` | `1 RAMB16_S18` | `8 FDRE` |
| `xc3s` | EXPERIMENTAL | 0 | `1 MULT18X18` | `31 MUXCY` + `32 XORCY` | `1 RAMB16_S18` | `1 RAMB16_S18` | `8 FDRE` |
| `xc2vp` | EXPERIMENTAL | 0 | `1 MULT18X18` | `31 MUXCY` + `32 XORCY` | `1 RAMB16_S18` | `1 RAMB16_S18` | `8 FDRE` |
| `xc2v` | EXPERIMENTAL | 0 | `1 MULT18X18` | `31 MUXCY` + `32 XORCY` | `1 RAMB16_S18` | `1 RAMB16_S18` | `8 FDRE` |
| `xcve` | EXPERIMENTAL | 0 | Soft LUT4 + `MUXF5`/`MUXF6` | `31 MUXCY` + `32 XORCY` | `1 RAMB4_S16_S16` | `4 RAMB4_S4_S4` | `8 FDRE` |
| `xcv` | EXPERIMENTAL | 0 | Soft LUT4 + `MUXF5`/`MUXF6` | `31 MUXCY` + `32 XORCY` | `1 RAMB4_S16_S16` | `4 RAMB4_S4_S4` | `8 FDRE` |

These results describe the test circuits. For example, the UltraScale runs used CARRY4 and mapped the accumulator outside DSP48E2. The primitive counts do not guarantee that a chosen part has the required resources. The older families marked experimental have limited tool support.
