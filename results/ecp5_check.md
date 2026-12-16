# ECP5: open flow and functional check (2026-10-31)

LFE5U-25F CABGA256, speed 6. Flow: Yosys 0.33 `synth_ecp5 -abc9` + `addsub1` + `CMP_TREE=32`, upstream nextpnr-ecp5
(9691ce8c), 4 seeds, ecppack (Project Trellis). fmax: nextpnr's own estimate (no independent ECP5 timer yet). No
vendor-tool reference. Check: `scripts/check.sh` - the bitstream decompiled by
Trellis' ecp_vlog (`tools/ecp_vlog_run.py`) and simulated with `lib/ecp5/` models against the RTL, same testbench.

| design | content | fmax (nextpnr) | build | check | check time, memory |
|---|---|---|---|---|---|
| acc8_ecp5 | carry chains | 167.8 MHz | 3.6 s | PASS (100 % of output bits known) | 29 s, 1.2 GB |
| crc8_ecp5 | XOR logic | 204.6 MHz | 3.0 s | PASS (100 %) | 30 s, 1.2 GB |
| uart_ecp5 | 4 UARTs, 2 EBR FIFOs | 101.4 MHz | 3.2 s | PASS (44 %: FIFO RAM uninitialised in the RTL) | 22 s, 1.2 GB |
| fir_ecp5 | 8 MULT18X18D | 129.9 MHz | 4.7 s | PASS (100 %) | 35 s, 1.2 GB |
| rv32i_ecp5 | RV32I CPU, firmware in EBR, LUT-RAM registers | 86.2 MHz | 10.1 s | PASS (100 %) | 43 s, 1.2 GB |
| rv1_ecp5 | PicoRV32 | 83.4 MHz | 19.4 s | PASS (100 %) | 79 s, 1.3 GB |
| multi_rv2_ecp5 | two CPUs | 82.9 MHz | 43.2 s | PASS (100 %) | 200 s, 1.5 GB |

## Synthesis options on ECP5 (A/B, best of 4 seeds, nextpnr-ecp5 default options, nextpnr's fmax in MHz)

| design | stock 1 seed | stock | abc9 | CMP_TREE=32 | ADDSUB1 | abc9 + CMP_TREE + ADDSUB1 | 2 stock + 2 abc9 |
|---|---|---|---|---|---|---|---|
| acc8_ecp5 | 172.7 | 177.5 | 169.1 | 183.7 | 176.5 | 167.8 | 172.7 |
| crc8_ecp5 | 220.3 | 220.3 | 207.7 | 209.6 | 213.6 | 204.6 | 220.3 |
| uart_ecp5 | 95.8 | 101.9 | 99.8 | 101.1 | 102.6 | 101.4 | 100.8 |
| fir_ecp5 | 126.4 | 126.4 | 131.4 | 126.4 | 126.4 | 129.9 | 130.3 |
| rv32i_ecp5 | 83.5 | 85.6 | 88.1 | 83.7 | 84.6 | 86.2 | 83.5 |
| rv1_ecp5 | 88.0 | 88.4 | 92.5 | 86.8 | 87.2 | 83.4 | 88.0 |
| multi_rv2_ecp5 | 86.4 | 89.6 | 90.8 | 90.8 | 88.2 | 82.9 | 90.8 |
| geomean vs stock | 0.979 | 1 | 1.000 | 0.993 | 0.990 | 0.967 | 0.997 |

The iCE40 synthesis choices do not carry over: on ECP5 every option is within seed noise (+-5 %), and the iCE40
combination (abc9 + comparator tree + addsub1) is 3 % worse. ECP5 default in `build.sh`: upstream `synth_ecp5`, 4
seeds (+2 % over one seed). The table at the top was built with the earlier default (abc9 + CMP_TREE + ADDSUB1); the
checks hold for those bitstreams. Speeding ECP5 up needs ECP5-specific work (and a reference timer to aim at).

## How the check reads the bitstream

- Logic, carry, flip-flops, routing: ecp_vlog's decompilation of the `.bit`; slices simulated with
  `lib/ecp5/trellis_slice_sim.v` (LUT4 / CCU2C / PFUMX / L6MUX21 / TRELLIS_FF from Yosys, plus distributed RAM: DPRAM
  and RAMW slices).
- Block RAM (`lib/ecp5/ebr_sim.v`) and multipliers (`lib/ecp5/dsp_sim.v`): Trellis cannot decode their settings from a
  bitstream (an EBR's or DSP's bits span several tiles that are decoded one by one, with conflicting results), so the
  settings, the EBR contents and the constants the CIB ties to unrouted inputs come from the text configuration -
  which the check first proves packs to exactly the bitstream (ecppack, byte compare).
- ecp_vlog fixes in the wrapper: EBR and MULT18 as instances with defparams; the outputs of unused ALU54s and the
  multipliers' cascade outputs are dropped as drivers (the routing graph joins them to the real drivers).

## Planted errors (the check must fail)

| error | caught |
|---|---|
| a LUT inverted (crc8, 6 different LUTs) | 6 / 6 |
| EBR contents: every non-zero word of an EBR changed (rv32i, 2 EBRs) | 2 / 2 |
| EBR: CIB tie constants cleared | yes |
| distributed RAM: read address order changed | yes |
| RAMW: write data bits swapped | yes |
| MULT18: one operand bit tied low / operand always unsigned / product + 1 (fir) | 3 / 3 |

Not caught, and not observable in these designs: one single EBR word that the firmware never reads, and EBR write
modes (the CPUs write through one port and read through the other). Not modelled yet (the check fails, never passes
silently): ALU54, multiplier registers and cascades, EBR x1/x2/x4 widths are modelled but untested.
