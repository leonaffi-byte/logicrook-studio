# MachXO2, MachXO3, MachXO3D: primitives, check, formal, timer (2026-11-02)

**In short:** all 13 MachXO2/3/3D dies now build and have at least one design that passes check and formal. Coverage is still partial: 7 primitives and the EFB are blocked on fuzzing, and no bitstream has been on a part. MachXO (LCMXO256 to 2280) stays out: zero bits in the database.

| Item | Result |
|---|---|
| Hard cells on the 11 larger dies | 38 of 45 probe kinds build on 9 dies, 37 on 2 (`DCMA`). The 7 others fail routing on all 11: no routes in the database |
| LCMXO2-256, LCMXO2-640 | since 2026-11-16: global clocks, pads and banks on every side, IO registers, block RAM (640), oscillator, GSR, configuration cells, from the vendor flow's builds of probe designs (section 1a) |
| Check, 17 suite, 28 cell and 3 `xp_uart` designs | 48 of 48 PASS |
| Formal, 48 designs | 48 PASS, 0 FAIL, at least one PASS on each of the 13 dies. `rv1_xo2`, `rv1_xo3`, `fir_xo2` and `multi_rv2_xo3` passed when run again with a 4-hour cap |
| Regression with patches 0009 and 0010, 2026-11-15/16 | Check 48 of 48, formal 48 of 48 (`results/machxo_p0009.txt`, `results/machxo_p0009_formal.txt`; 0010 against 0009: pad, bank and configuration lines only). Longest proof 2 h 12 min (`multi_rv2_xo3`). 0010 is the installed default since 2026-11-16 |
| Planted errors, formal | 301 caught, 6 proven to have no function, none got through |
| Planted errors, simulation only | cell designs 174 of 186, small dies 26 of 26, suite with reset pulses 103 of 150, `rv32i` 7 of 9, `xp_uart` 3 of 6. Every escape is settled by formal |
| Timer against nextpnr | fmax and every endpoint equal on 17 of 17. Both read the same database, so this shows the timer reads it correctly, not that the numbers are true. `--model db` differs from nextpnr by -5 % to +6 % |
| Silicon behaviour | not verified on a part. 4 of the 6 IO cell choices of section 7 settled by an internal cross-check; the FIFO and the bank 3 choices are still open |

## 1. Dies

| Dies | State |
|---|---|
| LCMXO2-1200, 2000, 4000, 7000; LCMXO3-1300, 2100, 4300, 6900, 9400; LCMXO3D-4300, 9400 | Design suite builds; hard cells as in section 2. LCMXO2-7000, LCMXO3-6900 and LCMXO3-9400 had only designs whose proofs do not finish, so `designs/xp_uart_xo7000`, `xp_uart_xo6900`, `xp_uart_xo9400` were added: the `uart` design on those dies, check and formal PASS |
| LCMXO2-256, LCMXO2-640 | `designs/xp_fab*`, `xp_fabc*`: check PASS, formal PASS, 26 of 26 faults caught by each. Before this work: no clocked design. Fixes without fuzzing: 0007 leaves clocks on fabric routing with a warning, pads are picked only in tiles with routing bits, 0002 writes no bank setting in `PIC_L1_VREF3`, which has none in the database. Pads must be chosen by hand from those tiles: nextpnr gives a routing failure on the others |
| LCMXO256, 640, 1200, 2280 (MachXO) | Blocked: 71 tile types, zero bits, `facade_import.py` stops with a KeyError. Needs fuzzing from nothing |

What the 256 and 640 lack: the routing graph has only IOLOGIC, PIO and SLICE bels. The tile types with bits: `PLC`, the left side's `PIC_L0`, `PIC_L0_VREF3` (256) and `PIC_L1` (640), `CIB_PIC_T0`, `CIB_PIC_T_DUMMY`, `CIB_CFG1-3`, `CFG1-3`. Empty: `PIC_T0_256`, `PIC_B0_256`, `PIC_R0_256`, `PIC_R1_640`, `CENTER*`, `EBR*_640`. So: no pads on the other sides, no global clock, no EBR, no oscillator, no PLL. On the 640 the left bank's VCCIO cannot be set: `PIC_L1_VREF3` has no bank bits, so its pads stay at the bank's default. Whether the parts run such a bitstream is not known: nobody has loaded one.

## 1a. Block RAM and the small dies' configuration cells (2026-11-16/17)

Measured on the vendor flow's builds of probe designs (internal probe sets: every block of 12 dies, per-block contents, every RAM
primitive setting for block RAM; configuration-cell, SED and MCCLK probes for the rest):

- Block ID: `EBR1` bits `F1B32`-`F1B37` hold the block's index on the die (by row, then column, from 0) plus 3, in every RAM mode,
  on every block of 12 dies. The database had one of those bits inside `EBR.MODE`: a vendor bitstream's RAM mode decoded only on
  blocks whose ID has that bit, and every block we wrote carried the same ID. Fixed: trellis-db 0010, nextpnr-machxo2 0029.
- Init data: the vendor flow writes a block's contents to the address `WID << 11`, `WID` being its own label of the instance; we write
  `WID` equal to the ID. The `INITVAL` layout is nextpnr's (16 groups of 20 bits, the two 9-bit words in bits 0-17).
- LCMXO2-640: the CIB tiles of the RAM row hold the 1200's `CIB_EBR` bits in reverse frame order. Our 640 RAM designs were routed
  with wrong bits until this (check and formal compare to the same database, so neither could see it). Fixed in trellis-db 0007:
  every set bit of the vendor flow's 640 RAM builds decodes now (21501 bits in 485 tiles; about a third as the 1200 stores them).
- `CSDECODE` is stored bit-reversed, as nextpnr writes it; the check now passes it to the RAM model (it refused a non-zero one).
- The check simulates `DP8KC`, `SP8KC` and `PDPW8KC` instantiated by the user (the vendor's RAM generator makes these), with chip
  selects and `INITVAL` contents (before: refused).
- `PCNTR`: `STDBYOPT`, `TIMEOUT`, `WAKEUP` written always, unset ones at the vendor flow's `USER_CFG`, `BYPASS`, `USER` (0030).
- `SEDFA`: on the LCMXO2-256 the vendor flow sets one more `CFG2` bit (`F5B34`), on the 640/1200/7000 not (0030).
- `START` on the 256/640: no setting, as the vendor flow (nextpnr aborted: no `CIB_CFG0` tile on these dies) (0030).
- `JTAGF`: its `TCK`/`TMS`/`TDI`/`TDO` are the JTAG pads; an IO on one goes to that pad, nothing routed (before: routing failed) (0030).
- `SYSCONFIG`: the SPI port pads at every bank voltage (0028); `MCCLK_FREQ` 20 of 20 values as the vendor flow (libtrellis 0010).

Not done:

- MachXO2's secondary clock network (`G_VSRX`, `G_HSBX`, `G_VSTX`; the database has its muxes, libtrellis leaves them out of the
  routing graph). Our flow puts every clock on a primary global, which is valid; a design with more clocks than primaries cannot use
  the secondaries, and a vendor bitstream that uses them cannot be decoded for comparison (the vendor flow puts RAM clocks there
  unless told `USE PRIMARY NET`).
- LCMXO2-640 RAM row (the top row): the vendor flow routes over the die edge there (U-turns), which the database does not model.

## 2. Primitives

"Builds" is `results/machxo_hard.txt` (539 runs, all ok on 2026-11-16 with patches 0001-0014; bits exist, says nothing of behaviour) and `results/machxo_build.txt`. "Model" means the check simulates it. "Faults" means planted errors caught: simulation / formal. Details in section 3, 4.

| Primitive | Patch | Builds on | Model | Formal | Faults sim / formal | Unproven |
|---|---|---|---|---|---|---|
| LUT4, flip-flop, carry, wide LUT, LUT RAM, EBR (DP8KC, PDPW8KC) | stock, 0004 | 11 + 2 (no EBR on the 2) | yes | yes | yes / yes | |
| `XO2_LATCH` (`XO_LATCH=1`) | 0006 | 11 | yes | cut-out | yes / yes | polarity from a note in Trellis' fuzzer about the IO cell |
| `OSCH`, `OSCJ` | stock | 11 | clock at a fixed period | cut-out | yes / yes | |
| `EHXPLLJ` | stock | those with a PLL | CLKOP etc. as divided clocks, not real phase or frequency | cut-out | dividers yes / yes; phase and feedback route only formal | |
| `GSR` | stock | 11 | yes | cut-out | yes / yes | |
| `DCCA` | 0001 | 11 | yes | wire | via clkmux | |
| `DCMA` | 0003, 0008 | 9: not LCMXO2-7000, LCMXO3LF-6900 | yes | cut-out | yes / yes | |
| Tristate pad (`$_TBUF_`, `OBZ`, inout) | stock | 11 | yes, z included | data and enable proven | yes / yes | |
| `IFS1P3DX`, `OFS1P3DX` and tristate register, `syn_useioff` | 0005, `--xo2-ioff` | 11, all 4 sides | yes | cut-out | yes / yes | which pin carries Q (section 7) |
| `IDDRXE`, `ODDRXE` | 0005 | 11, all 4 sides | yes | cut-out | yes / yes | Q0, Q1, D0, D1 mapping (section 7) |
| `DELAYE` | 0005 | 11 on some tile types | pass-through | refused | none | delay value unverified |
| `SP8KC` | 0004 | 11 | not tried | refused | none | |
| `FIFO8KB`, with flags | 0004, 0014 | 11 | yes (flag thresholds from the cell's description) | settings, every pin | none | pins and settings as the vendor flow's (10 probes, 2026-11-16); flag thresholds; what an unrouted constant control reads |
| `IDDRX2E`, `ODDRX2E`, `IDDRX4B`, `ODDRX4B`, `IDDRX71A`, `ODDRX71A` with `ECLKSYNCA`, `CLKDIVC` | 0005, 0012 | 11 | yes | cut-out (edge cells: divider setting) | none | settings as the vendor flow's on the same designs (MachXO2-1200, MachXO3-1300); designs `xp_gear[bt]_xo[23]` |
| `START`, `TSALL`, `PCNTR` (clock too), `SEDFA`, `JTAGF`, `DQSDLLC` no clock | 0003, 0013 | 11 | not modelled | refused | none | builds only; `PCNTR BGOFF TRUE` refused on HC parts as by the vendor flow |
| `ECLKBRIDGECS` | 0003, 0013 | 11 | yes | cut-out | none | settings as the vendor flow's on all 11; the check runs on 9 (LCMXO3LF-6900, LCMXO3LF-9400: the database records the bridge's paths to the edge clocks as fixed connections, which merges nets in the decompiled netlist) |
| Bank VCCIO for 3.3, 2.5, 1.8, 1.5, 1.2 V | 0002 | 11 | not functional | not functional | none | a bank with inputs only stays `NONE`; bits of `LLC1`, `LLC2` inferred; LCMXO3-2100 bank 4 and LCMXO2-640 left bank have no bits |

Fixed since (2026-11-16, with the vendor flow's builds of the same probes): the routes of `IDDRX2E`, `ODDRX2E`, `ECLKSYNCA`,
`ECLKBRIDGECS` (libtrellis 0002, 0003), the `FIFO8KB` flags (trellis-db 0005: the connections were recorded backwards), the `PCNTR`
clock (trellis-db 0006: `JCLK1` three tiles east), `DCMA` on LCMXO2-7000 and LCMXO3LF-6900 (libtrellis 0003). `IDDRX4B`, `ODDRX4B`,
`IDDRX71A`, `ODDRX71A` are packed (0012).

Still blocked (no route or setting in the database):

| Primitive | What the database lacks | On |
|---|---|---|
| `DQSDLLC` clock | `JDQSDLLSCLK`: no source. The vendor flow does not place it alone either ("Unable to find group"): it comes with the DQS cells | all 11 |
| EFB (I2C, SPI, timer, flash, Wishbone) | bel exists: `EFB` at (3,1), 109 pins; XO3D also `EFBB`. No `.config` setting at all on any family: fuzzer `109-efb` covers routing only, tile `CIB_CFG0`. Modes and flash contents need fuzzing | all |
| ~~EBR block number~~ | settled 2026-11-16: the block's ID, section 1a | |

Not packed although their bits exist: DQS IO cells, `DLLDELC`, `PLLREFCS`.

## 3. The check (simulation)

`scripts/check_machxo.sh`, hooked into `scripts/check.sh`. New: models of OSC, PLL, DCM, GSR, tristate, IO register, DDR and latch; a second run with reset pulses (every 1000 cycles; 6000 for `rv1_*` and `multi_rv2_xo3`, whose firmware prints only after cycle 2000, set by `CHECK_PULSE_PERIOD`).

| Set | Result | File |
|---|---|---|
| 17 designs, patched nextpnr | 17 CHECK PASS, both runs | `results/machxo_cov_build.txt` |
| 24 cell designs on XO2, XO3, XO3D, 4 on the 256 and 640 | 28 CHECK PASS, both runs | `results/machxo_cells.txt` |
| `uart` on LCMXO2-7000, LCMXO3-6900, LCMXO3-9400 | 3 CHECK PASS, both runs | `results/machxo_big.txt` |
| Against the old build, same seed | only `BANK.*` lines and their tile headers differ, 17 of 17: no routing or logic change for designs without the new cells | `results/machxo_cov_build.txt` |

Planted errors in simulation, 2 or 3 places per kind:

| Set | Caught | Escaped | n/a | File |
|---|---:|---:|---:|---|
| Cell designs, every kind | 174 | 12 | 0 | `results/machxo_cells_mutants.txt` |
| 256 and 640 | 26 | 0 | 0 | `results/machxo_small_mutants.txt` |
| Suite on XO2, XO3, XO3D with reset pulses | 103 | 47 | 12 | `results/machxo_mutants_cov.txt` |
| `rv32i_xo2` | 7 | 2 | 0 | `results/machxo_mutants_cov_cpu.txt` |
| `xp_uart` on the 3 dies, 1 place per kind | 3 | 3 | 3 | `results/machxo_big_mutants.txt` |

The 12 cell escapes are `pll_phase` and `pll_fb_arc`, 6 each: the model does not use the PLL's phase or feedback. All 12 are caught by formal. The 12 n/a: `crc8` has no clock enable and no carry settings to change, `acc8` no clock enable. The 3 n/a on `xp_uart` are `ebr_init`, its EBRs have no contents. Its 3 `arc` faults were refused by ecppack, so they tested nothing.

On each new model, on all 3 families, all places caught in simulation: `osc_freq`, `pll_op_div`, `pll_fb_div`, `gsr_off`, `gsr_pol`, `tri_arc`, `tri_mux`, `iol_clk`, `iol_ce`, `iol_lsr`, `iol_regset`, `iol_oreg`, `iol_mode`, `latch`, `latch_clk`, `dcm_arc` (`results/machxo_cells_mutants.txt`).

The reset pulses do what they were added for. `uart_xo2`, whose outputs are mostly unknown in RTL: `lsr` 0, `sd` 2, `cemux` 2, `clkmux` 2, four proven gaps before, are now caught by the second run.

Bugs these runs showed in my own tools. The formal script counted a refused design as a caught fault: now a separate `REFUSED`. Formal wrongly refused `OFX` pins in LUT RAM slices, which hit the first `rv32i_xo2` run: fixed, rerun PASS. The check's wrapper hid an output that lost its driver: now CHECK FAIL. And `CLK` and `INV` have the same bits in the database's `CLKIMUX` and `CLKOMUX`, so an inverted clock on an IO register would have been silently a plain one. nextpnr now refuses it (0005).

## 4. Formal

`scripts/formal_machxo.sh`, `scripts/equiv_machxo.sh`, `scripts/equiv_machxo.py`: Yosys netlist against the decompiled bitstream, net by net, with Yosys' `equiv` passes. Refused parts are reported as such and counted apart, not as caught.

Covered: slices, carry, EBR and LUT RAM (cut-outs, contents and settings compared), OSC, PLL, DCM, GSR, tristate pads, IO registers, DDR, latches.

Refused: `SP8KC` instantiated by the user, `DELAYE`, `START`, `TSALL`, `PCNTR`, `SEDFA`, `JTAGF`, `DQSDLLC`, a non-zero DP8KC `CSDECODE`, a clock buffer with a routed CE. Modelled since 2026-11-16: `FIFO8KB` (chip selects too), the gearing cells, `ECLKSYNCA`, `CLKDIVC`, `ECLKBRIDGECS`. No design of this report uses them, so no refusal stands in the results below.

The suite, `results/machxo_formal.txt`. The first run stopped 4 big proofs at about 20 minutes; all 4 passed when run again alone with a 4-hour cap on 2026-11-02/03 (`rv1_xo2`, `fir_xo2`, `rv1_xo3`, `multi_rv2_xo3`):

| Design | Result | Proven nets | Flip-flops | LUT RAM bits | EBR | Time, memory |
|---|---|---:|---:|---:|---:|---|
| ebrw_xo2 | PASS | 250 | 82 | 0 | 7 | 8 s, 171 MB |
| ebrw_xo3 | PASS | 250 | 82 | 0 | 7 | 11 s, 174 MB |
| ebrw_xo3d | PASS | 250 | 82 | 0 | 7 | 12 s, 281 MB |
| crc8_xo2 | PASS | 1036 | 400 | 0 | 0 | 128 s, 304 MB |
| acc8_xo2 | PASS | 1304 | 288 | 0 | 0 | 486 s, 452 MB |
| acc8_xo3 | PASS | 1304 | 288 | 0 | 0 | 507 s, 451 MB |
| acc8_xo3d | PASS | 1304 | 288 | 0 | 0 | 508 s, 450 MB |
| uart_xo2 | PASS | 1188 | 500 | 0 | 4 | 156 s, 448 MB |
| uart_xo3 | PASS | 1188 | 500 | 0 | 4 | 149 s, 462 MB |
| uart_xo3d | PASS | 1188 | 500 | 0 | 4 | 158 s, 478 MB |
| rv32i_xo2 | PASS | 2069 | 453 | 128 | 4 | 2666 s, 692 MB |
| rv32i_xo3 | PASS | 2069 | 453 | 128 | 4 | 2737 s, 689 MB |
| rv32i_xo3d | PASS | 2069 | 453 | 128 | 4 | 2631 s, 685 MB |
| rv1_xo2 | PASS (rerun, 4 h cap) | 4304 | 1061 | 128 | 4 | first try stopped at 1311 s, 1213 MB |
| rv1_xo3 | PASS (rerun, 4 h cap) | 4304 | 1061 | 128 | 4 | first try stopped at 1259 s, 1211 MB |
| fir_xo2 | PASS (rerun, 4 h cap) | 7307 | 523 | 0 | 0 | first try stopped at 1294 s, 1968 MB |
| multi_rv2_xo3 | PASS (rerun, 4 h cap) | 8590 | 2122 | 256 | 8 | first try stopped at 1357 s, 2330 MB; rerun 2 h 20 min with build and check |

The cell designs: 28 of 28 PASS, in `results/machxo_cells_formal.txt` and `results/machxo_small_formal.txt`. `xp_uart` on the 3 dies: 3 of 3 PASS, 1188 nets each, in `results/machxo_big_formal.txt`.

Dies with a formal PASS, 13 of 13: LCMXO2-256, 640, 1200, 2000, 4000, 7000; LCMXO3-1300, 2100, 4300, 6900, 9400; LCMXO3D-4300, 9400. The hard cells were proven on one part per family only: LCMXO2-1200, LCMXO3-1300 and 2100, LCMXO3D-4300.

Planted errors, with the unchanged build passing first:

| Set | Caught | Proven the same | Refused | File |
|---|---:|---:|---:|---|
| Cell designs on 3 families | 186 | 0 | 0 | `results/machxo_cells_formal.txt` |
| 256 and 640 | 26 | 0 | 0 | `results/machxo_small_formal.txt` |
| Suite: `ebrw`, `uart_xo2`, `crc8` and `acc8_xo3` at one place per kind | 49 | 1 | 0 | `results/machxo_formal_mutants.txt` |
| `rv32i_xo2` | 4 | 0 | 0 | `results/machxo_formal_mutants_cpu.txt` |
| Escapes on XO3, XO3D | 31 | 4 | 0 | `results/machxo_formal_escapes_xo3.txt` |
| `xp_uart` on the 3 dies | 5 | 1 | 0 | `results/machxo_big_formal.txt` |
| Total | 301 | 6 | 0 | |

"Caught" means the proof could not show a pair equal, or a compared setting differs. That is not a counterexample: a change with no function could in principle fail the induction too. The unchanged builds pass, so the change is the cause of the failure, not proof of a wrong output.

`crc8_xo2` was cut from 3 places per kind to 1, and `acc8_xo3` run at 1, for time.

## 5. Settling the escapes

49 escapes from simulation on the suite: 47 from `results/machxo_mutants_cov.txt`, 2 from `rv32i_xo2`. Formal on each:

| Outcome | Count | Which | Meaning |
|---|---:|---|---|
| Caught by proof | 24 | `uart` `lsr`, `sd`, `cemux`, `clkmux` on all 3 families, `rv32i_xo2` `lsr` 1, 2, `acc8_xo3d` `lsr` 0, 1, 2, `uart_xo3d` `arc_del` 1 | a stimulus gap: no test here makes that difference reach an output |
| A wrong setting without a visible use | 21 | `ebrw` `ebr_width`, `ebr_wm`, `ebr_clk` on all 3 families; `acc8_xo3d` `regset` 0, 1, 2 | the setting is wrong and formal reports it. `regset` hits the `d` registers of `acc8`, which have no reset in the source. `ebr_clk` on `ebrw_xo2` hits the port B clock of the 2 EBRs where no output of port B is used, looked at on that design only. The proof fails there although the function may be unchanged |
| Proven the same | 4 | `uart_xo3` `lut` 0, `uart_xo3d` `lut` 0, `uart_xo3d` `arc_del` 0, `ebrw_xo3d` `arc_del` 0 | no function. Looked at one: the LUT of `uart_xo3` `lut` 0 drives only a fixed wire to an unused flip-flop input |

`xp_uart`: the 3 escapes are `sd` 0 on 2 dies, caught by proof, and `lut` 0 on LCMXO3-9400, proven the same.

The 9 unknowns of `results/machxo-nexus.md`:

| Fault | Then | Now |
|---|---|---|
| `uart` `lsr` 1, 2, `sd` 1, `cemux` 0, 1, `clkmux` 1 | unknown | formal catches all 6: stimulus gaps |
| `rv32i` `lsr` 0 | unknown | caught by simulation with reset pulses and by formal |
| `rv32i` `lsr` 1, 2 | unknown | formal catches both: stimulus gaps |

The 4 proven gaps of that report (`uart` `lsr` 0, `sd` 2, `cemux` 2, `clkmux` 2) are now caught by simulation with reset pulses. So simulation stays weak on X-heavy designs like `uart`, and formal is what closes it. On the 4 designs where formal did not finish, nothing closes it: only simulation stands.

## 6. Timer against nextpnr

`tools/machxo_time.py`, `tests/machxo_time/compare.sh`, `results/machxo_timer.txt`. It reads only the bitstream and its text configuration. Correction to `results/machxo-nexus.md`, which said no independent timer exists for these families: this one now does, built from Trellis' database.

Fmax equal to the hundredth and all endpoints equal within 2 ps on all 17 designs:

| Design | nextpnr MHz | Timer MHz | `db` MHz | Endpoints compared | Differ |
|---|---:|---:|---:|---:|---:|
| ebrw_xo2 | 115.43 | 115.43 | 110.96 | 295 | 0 |
| ebrw_xo3 | 110.16 | 110.16 | 113.32 | 295 | 0 |
| ebrw_xo3d | 102.16 | 102.16 | 102.60 | 295 | 0 |
| crc8_xo2 | 154.27 | 154.27 | 146.39 | 611 | 0 |
| acc8_xo2 | 121.05 | 121.05 | 123.89 | 408 | 0 |
| acc8_xo3 | 120.93 | 120.93 | 127.77 | 408 | 0 |
| acc8_xo3d | 117.84 | 117.84 | 117.72 | 408 | 0 |
| uart_xo2 | 115.34 | 115.34 | 113.22 | 993 | 0 |
| uart_xo3 | 116.88 | 116.88 | 120.35 | 997 | 0 |
| uart_xo3d | 109.08 | 109.08 | 108.25 | 991 | 0 |
| rv32i_xo2 | 80.36 | 80.36 | 78.43 | 1363 | 0 |
| rv32i_xo3 | 80.35 | 80.35 | 78.53 | 1363 | 0 |
| rv32i_xo3d | 80.83 | 80.83 | 80.50 | 1373 | 0 |
| rv1_xo2 | 72.52 | 72.52 | 74.06 | 2497 | 0 |
| rv1_xo3 | 75.21 | 75.21 | 73.25 | 2491 | 0 |
| fir_xo2 | 60.93 | 60.93 | 62.48 | 944 | 0 |
| multi_rv2_xo3 | 70.49 | 70.49 | 73.66 | 4984 | 0 |

`db` is the timer's `--model db`: the database's numbers without nextpnr's conventions. Against nextpnr it reads 5.1 % lower on `crc8_xo2` and 5.7 % higher on `acc8_xo3`, so nextpnr's fmax errs both ways. The compare was not run on the 3 `xp_uart` designs; their dies are covered by `rv1` and `multi_rv2`.

What had to be modelled to agree, each is a fact about nextpnr:

| Difference | Effect | Who is right |
|---|---|---|
| `facade_import.py` numbers pip classes from the family's first speed grade (MachXO2: 1, MachXO3: 5, MachXO3D: 2). Others stay at the 50 ps default in every grade | `jq_to_span2hw_w1` 50 ps instead of 554 ps on speed 6 | database: nextpnr's fmax is optimistic there |
| A pin with several setups: nextpnr takes the first in the file | `LSR` on MachXO2 and XO3: 228 ps, while the file also has 223 and 564 ps. Critical on `rv32i` and `rv1`: 80.36 against 78.25 MHz if 564 counts | unknown. `--model db` takes the largest |
| The clock network counts from the global buffer: launch later, capture later | offsets of 0, 250, 350 ps before the timer modelled it; skew on XO3 | same on both now |
| Fan-out adder on a route through a clock wire: nextpnr counts bound pips, not the wire's fixed links | 40 ps on XO3 speed 6 (`clk_to_span1vs`), the timer follows nextpnr in its default model | unknown: the fixed link is a real wire |
| `min(rising, falling)` for cell arcs; first LUT's delay for both; pip delay x 1.1, truncated | small | a convention |

Planted faults: `results/machxo_timer_faults.txt`. A removed route is caught: 6 of 6 (an endpoint goes missing). An exchange of two LUT inputs: 1 applied, and it escaped, because the worst arrival at each endpoint did not change; the other 8 were refused by ecppack. So the compare sees worst arrivals only, and a fault that changes a delay without changing a worst arrival or an endpoint gets through.

Left over: "only in the timer" lists `R1C3_JTAGF$TDI`, `R1C3_JTAGF$TCK`, `R1C3_START$STARTCLK` on 3 designs: a route passes the pin of an unused hard cell and the timer counts it as an end point. They are in the async domain, and no fmax depends on them.

Not timed, on both sides: pad delays, IOLOGIC, PLL, oscillator, EBR FIFO, and all hard cells without data in the database. A design using these has an fmax that says nothing about those paths. No number was compared with a vendor timer yet.

## 7. Assumptions nobody here can settle

The database has names and bits of the settings. It does not say how the pins behave. These were chosen, in `lib/machxo/prims_sim.v`, `tools/machxo_slice_sim.v` and the patches, the same on both sides of the check. So check and formal catch a wrong setting or connection against these choices, and cannot catch a wrong choice.

| Choice | Source | If wrong |
|---|---|---|
| Input register and DDR Q0 on IOLOGIC pin `IP`, DDR Q1 on `IN` | internal cross-check: DDR Q0 leaves from `IP`, Q1 from `IN`. The input register alone: not yet traced. `--xo2-iol-q IN` is the other way | input registers read the wrong signal |
| `ODDRXE` D0 on `OPOS`, D1 on `ONEG`; tristate register on `TS`; x2 data order | internal cross-check: D0 on `OPOS`, D1 on `ONEG`, the tristate register with `TRIMUX_TSREG IOLTO`, as ours. x2 data order: names only | DDR bits swapped |
| ~~`FIFO8KB` write on port A's pins, read on B's, FULLI and EMPTYI on the third chip selects~~ settled 2026-11-16: measured against the vendor flow (enables on `CEA` / `CEB`), patch 0014 | | |
| Latch open at EN high is `CLKMUX INV` | internal cross-check, in the IO cell and in a slice | latch polarity inverted |
| `LLC1`, `LLC2` in bank 3 | neighbouring tiles | that bank's VCCIO |
| VCCIO from outputs and from inputs with an explicit single-ended `IO_TYPE` (a mismatch is an error; ratioed inputs set the suffix voltage); the input clamp on for single-ended inputs and bidirectional pads (`PCI` on MachXO2's bottom tile, `ON` elsewhere) | internal cross-check 2026-11-15, nextpnr patch 0009 (until then: input-only banks kept `NONE`, no clamp); IO types, MachXO3D slew rate, bank bits and SPI pads: 0010, bit by bit on 18 probe designs | input threshold, clamp |
| `DCCA` enable taken on the clock's falling edge (a glitch-free gate: an enable that changes with the clock high acts from the next cycle) | glitch-free by its purpose; a combinational gate in the model made the check depend on event order when the enable changes on the clock's edge (2026-11-16) | a disabled clock's last or first edge off by one cycle |
| `--xo2-ioff` off by default | caution, from the assumptions above | fabric registers instead of IO registers: slower pad timing, works |

The open rows need a bench test or more cross-checks.

## 7a. Clock-pad decoding (2026-11-04)

- **Centre clock mux.** `G_VPRXCLKI0` is one mux split over CENTER7 and CENTER8; only the bits of both tiles together pick a source. Each pad's combined pattern matches exactly one database entry (`PCLKTb_i` to `G_JPCLKTbi`, a fabric pin to `G_PCLKCIBVIQT0`); the database is right. `tools/machxo_vlog.py` now decodes such a mux over its tiles jointly and maps a dedicated pad entry back to the pad. After this change all 45 kept bitstreams of this report pass the check again and 38 pass formal (the 7 CPU builds not rerun: hours each), 2026-11-04. On the 1200 the bank 4 and 5 sources (`T40`, `T50`) share patterns with `T31` and `T32`.
- **nextpnr never uses the dedicated clock-pad paths:** it always enters a primary clock through the fabric (`G_PCLKCIBVIQT0`). Trellis' routing graph lacks the dedicated paths; they would shorten clock insertion delay. Not changed.
- **Design rule, not yet a check of ours:** an IO DDR cell should be clocked from a clock net, not from a slice (`designs/xp_ddr_xo2` uses a fabric clock).

## 8. Not verified, not finished

- Hardware: none. No bitstream here was loaded on a part.
- Pads, 2026-11-15 (internal cross-check, `patches/nextpnr-machxo2/README.md`, `patches/trellis-db/README.md`):
  - MachXO3's bottom bank lost the input bit of every single-ended input and bidirectional pad: the database's `DIFFRESISTOR OFF` default cleared it after the base type. Fixed in the database (`patches/trellis-db/0001`). Our check did not see it: it does not model pad electrical settings.
  - MachXO3D designs using an I3C-capable pad aborted nextpnr. Fixed (0009).
  - Any LVDS25 output aborted nextpnr (`IO_TYPE=LVDS25` was an unknown type to our bank code), and LVDS25 inputs never set `BANK.DIFF_REF`; `LVTTL33D` and `BLVDS25E` outputs aborted too, `RSDS25E` was missing. Fixed (0010).
  - MachXO3D: outputs without `SLEWRATE` now get `FAST`, as the vendor flow sets it there (both pads of a differential or complementary pair); input-only banks get the voltage bits of their VCCIO alone; `SYSCONFIG SLAVE_SPI_PORT=DISABLE` took no effect on XO3L/XO3D (a fixed bit), and with the port on (MachXO2/3/3D) its free pads are now set up (input with pull-up on `SN`). Fixed (0010, database 0002 and 0003). The two MachXO3D defaults that cleared explicit bits: the LVDS output one is covered by the `FAST` slew; `BANK.INRD` against four routing arcs was a routing bit in the database's option, fixed there (database 0004).
  - Ratioed inputs (`LVCMOSxxRyy`) and MachXO2's SSTL/HSTL inputs: the bank's VREF1 and a VREF1 pad, as the vendor flow writes them (0011, 2026-11-16): 89 probe designs on 11 dies, 87 with no pad or bank bit differing (the 2 others: two bits the database does not name, `patches/nextpnr-machxo2/README.md`). MachXO3/3D refuse SSTL and HSTL, as the vendor flow does. The SPI pads were compared on five dies of the three families; on LCMXO2-256 and 640 they sit in the bottom bank, which has no bits in the open database.
  - LCMXO3-9400 and LCMXO3D-9400: two bonded pins per package had no pad in nextpnr (CABGA256: P2, R1; a design using them failed). Fixed in libtrellis (`patches/libtrellis/0001`); every bonded pin of the 13 dies now has a pad.
- Formal first did not finish on `rv1_xo2`, `rv1_xo3`, `fir_xo2`, `multi_rv2_xo3`: stopped after about 20 minutes each (all four passed on a later run with a 4-hour cap), with `rv32i` at 44 minutes for 2069 nets. A longer attempt on `rv1_xo2` I stopped after 53 minutes without a result, once `xp_uart_xo7000` had given that die a PASS. The regression of 2026-11-15/16 proved all four within their caps (53 min each for `rv1`, 1 h 46 min `fir_xo2`, 2 h 12 min `multi_rv2_xo3`). Before that: a proof of these 4 needs hours or another method; how long is not known.
- Check and formal compare to the same models, so behaviour of silicon stays outside them (section 7). PLL model: clocks divided as set, no real phase or frequency, no lock behaviour.
- `DELAYE`, `SP8KC`, `START`, `TSALL`, `PCNTR`, `SEDFA`, `JTAGF`, `DQSDLLC`: only that the bits go in and routes exist. Bank VCCIO: only that the bits go in, for each voltage.
- `DP8KC` chip selects are compared by proof, but the simulation model ignores them.
- A latch's reset value is not compared. A flip-flop's is, through `REGSET`.
- `tri_arc` and `dcm_arc` cover one path each; `pll_path` was dropped: `FEEDBK_PATH` has no bits in the database, so a wrong external feedback path shows only in the `CLKFB` route.
- The planted errors are small samples, 1 to 3 places per kind per design.

Rerun: at 23:51:10 on 1 Nov another stream's `pkill -f 'vvp -n sim'` killed the simulations running then. By file times, one run of mine was hit: the check of `rv32i_xo2` (gate trace cut at 20345 of 48001 lines). It was rerun: CHECK PASS. The first line stays in `results/machxo_cov_build.txt`, with the rerun line after it. The planted-error runs of this file all started after that time.

## 9. Files

New: `patches/nextpnr-machxo2/` with `README.md`, `lib/machxo/{prims_bb.v,latches_map.v,prims_sim.v,formal_slice.v}`, `scripts/{check,equiv,formal}_machxo.*`, `scripts/{gen_tb,mutate,run_mutants,run_formal_mutants,trace_cmp,probe_machxo_hard,gen_machxo_cells}*`, `scripts/machxo_wrap.py`, `tools/{machxo_vlog.py,machxo_slice_sim.v,machxo_time.py}`, `tests/machxo_time/`, `designs/xp_*`. Changed, additive: `scripts/synth.sh` (machxo2 branch: `prims_bb.v` when a source names a primitive, `XO_LATCH=1`). The binary with the patches: `/opt/par/machxo-nexus/bin/nextpnr-machxo2`.

Needed from the owner: the MachXO board's part number, which decides whether the 256, 640 or MachXO matter; Radiant; permission to read the licence texts; a board for one test of section 7.
