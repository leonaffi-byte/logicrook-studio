# MachXO2, MachXO3, MachXO3D and Nexus: open flow, what is missing, and how far the check can be trusted (2026-11-01)

**In short:** 11 of the 13 MachXO2/3/3D dies build, and all 17 designs built on them pass a functional check of bitstream against RTL. That check is useful but not sound: of 87 planted errors that reached it, 60 were caught and 27 passed. Of the 27, 14 change nothing a design can see, 4 are proven gaps and 9 are unknown. Tristate pads are now refused, because a wrong output enable passed. **The Nexus build has had no functional check.** Nothing here has run on hardware, and no bitstream should be called good on this evidence.

Fmax figures are nextpnr's own, from a busy shared host; no independent timer or vendor reference exists for these families here. Times are invalid and not given.

## 1. What each die can do

Device names: 810 from 13 dies in `/opt/par/machxo-nexus/bin/nextpnr-machxo2` (985 MB). Measured by the small designs of `scripts/probe_machxo.py`; full matrix and errors in `results/machxo_probes.md`. A probe marked working proves that the bits exist in the Trellis database and pack, nothing about silicon.

| Dies | Status |
|---|---|
| LCMXO2-1200, 2000, 4000, 7000; LCMXO3-1300, 2100, 4300, 6900, 9400; LCMXO3D-4300, 9400 | LUT, flip-flop, carry, wide LUT, LUT RAM, EBR x1 to x18, PLL, oscillator, GSR, DCC, tristate pad all build |
| LCMXO2-256 | no clocked design: no DCC bel. A clockless tristate design builds, unchecked |
| LCMXO2-640 | no clocked design: no DCC bel. The clockless design fails routing too |
| MachXO (LCMXO256 to 2280) | not importable, and no bits in the database (`results/feasibility.md`) |

On the 256 and 640, 30 of 41 and 34 of 46 tile types have no bits. More in `results/feasibility.md`.

Missing on all 11 working dies:

| What | Result |
|---|---|
| User flash, hard I2C, SPI, timer (`EFB`) | nextpnr: unsupported cell. The database has only routing for it, and `109-efb` holds routing files only; nothing in libtrellis' bitstream code names user flash |
| `SP8KC`, `FIFO8KB` | unsupported cell; inferred RAM maps to `DP8KC` / `PDPW8KC` and works |
| `START`, `TSALL`, `DCMA`, `PCNTR` | unsupported cell |
| `ECLKSYNCA`, `ECLKBRIDGECS`, `CLKDIVC` | nextpnr assertion, `bad clkdiv port` (arch.cc:791) |
| `SEDFA` | nextpnr assertion, `unsupported cell type` (bitstream.cc:769) |
| `JTAGF` | routing fails (with a stub design) |
| `IDDRXE`, `ODDRXE`, `IDDRX2E`, `DELAYE`, `DQSDLLC` | unsupported cell |
| `IFS1P3DX`, `OFS1P3DX` | build, but the register stays in the fabric: no IO register reaches the configuration |
| Latches | Yosys 0.70 stops: `Latch inferred` |
| DSP | none in these families |
| Bank voltage | never written: `TODO: Bank Voltages` in nextpnr's `bitstream.cc`. Not tested |

IO settings reaching the configuration, in or out, by chip side: LVCMOS and LVTTL everywhere; the `R33`, `R25` input types input only; `LVDS25` output on the top side only; `E` types output only. PCI33 (bottom only), SSTL, HSTL, RSDS, `LVCMOS15D`, `LVCMOS12D` are refused on the XO3 and XO3D dies tried. `DRIVE=24` is XO2 only. `CLAMP=ON` not on the XO2 bottom side. `DIFFRESISTOR` only on the XO3 and XO3D bottom side. nextpnr's README is out of date: it lists EBR, CCU2 and PLL as missing, and they build.

**A clock limit found and patched.** On every working die, two of the eight primary clock networks do not reach the slices of columns 3 and 4 in the routing graph (which two depends on the die, for example 0 and 4 on the 2000 and 2100). I do not know whether that is silicon or a database gap. nextpnr took DCC0 first, so every clocked design that used those columns failed on the 2000 and 2100. `tools/machxo_nextpnr_dcc.patch`, in my copy only, picks a DCC that reaches the most slices. A/B with four clocks: 1 of 2 seeds route unpatched, 2 of 2 patched, on both the 1200 and the 2000. `uart_xo2` fmax over 4 seeds is equal to two decimals before and after. A byte comparison failed to run through a fault in my script, and the unpatched binary has since been removed, as asked, to free disk. Only 6 clocks can reach everything on a die; more than that can still fail.

## 2. Results

MachXO2/3/3D, `results/machxo_build.txt`, 4 seeds:

| Design | Part | LUTs | EBR | Best | Median | Worst | Check |
|---|---|---:|---:|---:|---:|---:|---|
| ebrw_xo2 | 2000HC | 102 | 7 | 115.43 | 105.70 | 102.09 | pass |
| ebrw_xo3 | 3LF-2100E | 102 | 7 | 110.16 | 108.71 | 93.61 | pass |
| ebrw_xo3d | 3D-4300HC | 102 | 7 | 102.16 | 101.17 | 98.42 | pass |
| uart_xo2 | 1200HC | 687 | 4 | 115.34 | 113.03 | 111.05 | pass, 44.4 % of output bits known |
| uart_xo3 | 3LF-1300E | 687 | 4 | 116.88 | 112.48 | 106.11 | pass, 44.4 % |
| uart_xo3d | 3D-4300HC | 687 | 4 | 109.08 | 106.90 | 101.07 | pass, 44.4 % |
| acc8_xo2 | 2000HC | 1032 | 0 | 121.05 | 118.20 | 114.61 | pass |
| acc8_xo3 | 3LF-2100C | 1032 | 0 | 120.93 | 118.37 | 111.51 | pass |
| acc8_xo3d | 3D-4300HC | 1032 | 0 | 117.84 | 114.23 | 110.62 | pass |
| crc8_xo2 | 2000HC | 636 | 0 | 154.27 | 145.94 | 136.67 | pass |
| fir_xo2 | 7000HC | 6673 | 0 | 60.93 | 60.60 | 57.66 | pass |
| rv32i_xo2 | 4000HC | 1579 | 4 | 80.36 | 73.90 | 73.32 | pass |
| rv32i_xo3 | 3LF-4300C | 1579 | 4 | 80.35 | 73.73 | 69.76 | pass |
| rv32i_xo3d | 3D-9400HC | 1579 | 4 | 80.83 | 77.68 | 75.93 | pass |
| rv1_xo2 | 7000HC | 3174 | 4 | 72.52 | 72.19 | 68.62 | pass |
| rv1_xo3 | 3LF-6900C | 3174 | 4 | 75.21 | 72.84 | 71.28 | pass |
| multi_rv2_xo3 | 3LF-9400C | 6331 | 8 | 70.49 | 66.15 | 64.20 | pass |

`ebrw_xo640` and `acc2_xo256` do not build (no DCC). Their design directories are kept as a record of that.

Nexus, `results/nexus_build.txt`, 4 seeds, **builds only, nothing checked**:

| Design | LUTs | EBR | LIFCL-40 best / median / worst | LFD2NX-40 best / median / worst |
|---|---:|---:|---|---|
| uart | 599 | 4 | 272.03 / 268.38 / 252.21 | 272.55 / 269.89 / 261.16 |
| acc8 | 953 | 0 | 296.65 / 289.30 / 271.08 | 297.53 / 292.87 / 279.56 |
| crc8 | 729 | 0 | 423.91 / 395.48 / 383.44 | 422.48 / 414.80 / 407.83 |
| fir (8 multipliers) | 502 | 0 | 186.50 / 178.93 / 164.39 | 204.00 / 189.73 / 175.32 |
| rv32i | 1512 | 4 | 179.05 / 174.60 / 167.03 | 190.69 / 190.22 / 186.36 |
| rv1 | 3045 | 4 | 184.33 / 174.81 / 171.20 | 184.43 / 177.45 / 167.50 |
| multi_rv2 | 6133 | 8 | 182.95 / 163.91 / 161.39 | 173.19 / 167.22 / 160.33 |

`uart_lifcl17` on LIFCL-17 also builds: 272.03 / 254.91 / 238.10, on `LVCMOS18H` in banks 3, 4, 5 (the first try, `LVCMOS18`, failed: those are high-performance banks). The only other test: on `uart_lifcl`, `prjoxide` pack of unpack gives the identical bitstream, which proves self-consistency of the tool and says nothing about function. Oxide has an unpack but this flow has no decompiler to simulate, Radiant is not installed, and there are no references. **No Nexus bitstream here has had any functional check.**

## 3. The check, and how far to trust it

`scripts/check_machxo.sh` decompiles the bitstream (`tools/machxo_vlog.py`), simulates it with `tools/machxo_slice_sim.v` and `machxo_ebr_sim.v` against the RTL under one stimulus, and compares every output bit the RTL knows. It exits 1 on failure. Refused, exit 1, tested on a design for each of OSC, PLL, GSR and tristate pads; the OSC and a configuration that does not pack to its bitstream were retested for the exit status.

### Planted errors

`results/machxo_mutants.txt`, on XO2 dies only (`crc8`, `acc8`, `uart`, `ebrw`, `rv32i`), first 3 places per kind. The unchanged design passed and a bitstream not matching its configuration failed in all 5.

| Kind | Caught | Escaped | | Kind | Caught | Escaped |
|---|---:|---:|---|---|---:|---:|
| lut | 12 | 0 | | clkmux | 7 | 2 |
| ccu2 | 6 | 0 | | cemux | 3 | 3 |
| arc | 6 | 0 | | sd | 7 | 2 |
| dpram | 3 | 0 | | regset | 4 | 5 |
| ebr_init | 6 | 0 | | lsr | 3 | 6 |
| ebr_clk | 1 | 2 | | ebr_wm | 1 | 5 |
| ebr_width | 1 | 2 | | | | |

Total 60 caught, 27 escaped. Not counted: 6 `arc` swaps ecppack refused and 6 with nothing to mutate (`crc8` has no clock enable, `uart`'s EBRs have no initial contents). Places are not independent: `uart` `cemux` 0 and 1 are the same setting, as are `lsr` 1 and 2, so 25 of the 27 are distinct.

### The 27 escapes

Evidence in `results/machxo_escapes.txt` (bitstream, netlist and gate trace against the unchanged build) and `results/machxo_stimulus.txt` (added reset pulses).

| Class | Count | Which | Evidence |
|---|---:|---|---|
| Planter fault | 0 | | every bitstream differs from the unchanged build |
| Equivalent or unobservable | 14 | see the next three rows | |
| - unused EBR port B | 4 | `ebrw` `ebr_width` 0, 1, `ebr_clk` 1, 2 | single-port RAMs: no DOB pin connected, trace identical |
| - unused EBR port A output | 5 | `ebrw` `ebr_wm` 1, 2, `uart` `ebr_wm` 0, 1, 2 | write mode only affects DOA, no DOA pin connected, trace identical |
| - power-up value only | 5 | `uart` `regset` 1, 2, `rv32i` `regset` 0, 1, 2 | those flip-flops have no reset (`LSRONMUX 0`), so `REGSET` sets only the start value; the trace is identical, except `uart` `regset` 1 at cycle 0 in a bit the RTL leaves unknown |
| Real gap, proven | 4 | `uart` `sd` 2, `cemux` 2, `clkmux` 2; `uart` `lsr` 0 | the first three change the output in 16982, 17896, 18617 of 20001 cycles, all in bits the RTL leaves unknown. `lsr` 0 shows up only with periodic reset pulses (5652 cycles), which the check's stimulus does not have |
| Unknown | 9 | `uart` `lsr` 1, 2, `sd` 1, `cemux` 0, 1, `clkmux` 1; `rv32i` `lsr` 0, 1, 2 | netlist differs, no output ever differs. Not proven equivalent; may be equivalent or may need other stimulus |

The reset pulses are shown to work: with every reset in the design turned off, the output differs in 19815 of 20001 cycles (`uart`) and 24116 of 48001 (`rv32i`). The `lsr` unknowns were tried with periodic pulses; `sd` 1, `cemux` 0, 1 and `clkmux` 1 with one extra pulse only. The "power-up" class relies on the RTL leaving those registers unknown, which I inferred from the source and did not prove flip-flop by flip-flop; on `rv32i` the trace also starts only at cycle 2000.

`rv32i`, with every output bit known, catches all of `cemux`, `clkmux` and `sd`, 9 of 9, so those three kinds are detectable when outputs are known.

**Planter faults: 0 of the 27.** The first run had 23 escapes and 5 of them were my tool's fault, with bitstreams byte-identical to the unchanged design: nextpnr writes `CLKn`, `LSRn` and `CEMUX` once per flip-flop, my mutator changed the first copy, and ecppack's last copy won. With that fixed, all 4 in `crc8` are caught; the fifth, `uart` `lsr` 1, is now planted and is counted below. `run_mutants_machxo.sh` now reports such a case as `NOTPLANTED`. None occur now.

### What the check still cannot see

- **Unknown RTL bits.** Bits the RTL leaves X match anything. `uart` knows only 44.4 % of its output bits, and three real errors passed behind that. A pass on any `uart_*` is weak evidence.
- **Reset after power-up.** The stimulus resets only once, at the start, and flip-flops power up at their reset value in simulation, so a lost reset looks the same as a working one.
- **Tristate pads.** See section 4.
- **Inherited assumptions, which the check shares with nextpnr and cannot catch:** the LUT RAM pin and address order (nextpnr-machxo2's own, deliberately unlike ECP5's, commit 55518011); EBR pin mapping as Yosys' `brams_map_8kc.v`; unrouted inputs read 0 and an unrouted CE reads 1. No silicon has confirmed any of these.
- **Everything refused:** OSC, PLL, GSR, EFB, DCM, edge clocks, IO registers, latches, EBR chip-select decode.
- **Coverage is a sample.** The first 3 places of each kind, all near the first tiles, on XO2 only. Errors were not planted on XO3 or XO3D.

The check found real errors in its own model during this work, which were fixed: x2 RAM data pins, LUT RAM order, and a false refusal of an unused EBR. All 17 designs were re-checked after those fixes. The later changes (refusal order, exit status, tristate refusal) were regression-tested on `crc8_xo2` and `ebrw_xo2` only; the other 15 were scanned and have no tristate pads.

## 4. Same blind spot as iCE40 on tristate pads?

**Yes, it had it, by a different route; it is now refused rather than checked.** Tested on a small design with a tristate output on real data, on the 1200: the correct bitstream and one with the enable inverted differ, and both gave `CHECK PASS` (75.0 % of output bits known). Here it is not `proc`: the RTL side is plain iverilog. The cause is that `scripts/ecp5_wrap.py` connects only a pad's data (`pad$I`), never its enable (`pad$T`), and the RTL's z matches anything. An `inout` read back fails even when correct, because the generated testbench leaves it undriven, so it could not pass but gave no evidence either.

`check_machxo.sh` now stops with `CHECK FAIL: tristate pads, their output enable is not modelled`, exit 1, on both the correct and the wrong design. None of the 17 designs has a tristate pad, so no result above is affected. This does mean tristate behaviour is **unchecked**, not checked. `ecp5_wrap.py` is shared and I did not change it, so **the ECP5 branch of `check.sh` probably has the same gap: inferred from the code, not tested there.**

## 5. Not verified

- No hardware, for anything. Vendor-tool references were blocked here (the licence refuses a remote session), and I did not work around it.
- No independent timer: every fmax is nextpnr's own.
- Nexus: no functional check at all.
- The clock holes: silicon or database, unknown.
- The probes prove bits exist, not behaviour. PLL and oscillator build but are refused by the check.
- C: filled during this work, at about 03:20. The MachXO suite finished at 03:00; all 17 configurations pack byte-exact to their bitstreams and all traces ran to full length, so nothing looks truncated. `uart_lifcl17` was built after the restart; the other Nexus builds finished at 01:34.

## 6. Files and merging

New: `scripts/{check,run,probe,mutate,run_mutants,escapes}_machxo*`, `scripts/machxo_pins.py`, `scripts/lifcl_pins.py`, `tools/machxo_vlog.py`, `tools/machxo_slice_sim.v`, `tools/machxo_ebr_sim.v`, `tools/machxo_nextpnr_dcc.patch`, `designs/*_xo*`, `designs/*_lifcl*`, `designs/*_lfd2nx*`, `results/machxo_*`, `results/nexus_build.txt`, `results/feasibility.md`, this file.

Changed, additive `case` branches only: `scripts/{env,build,synth,pnr}.sh`. With them taken out, `uart_lp1k` and `uart_ecp5` give byte-identical netlists, configurations and bitstreams.

To hook in, near the top of `check.sh`, after sourcing the design's cfg: `[ "${FAMILY:-}" = machxo2 ] && exec bash "$ROOT/scripts/check_machxo.sh" "$@"`. `scripts/suite.sh` picks only designs with `ice/bitmap.bin`, so these run through `scripts/run_machxo.sh <tag> <designs>`.

For the plan: MachXO's "database exists" and "all of MachXO2" are both wrong, see `results/feasibility.md`.

Needed from the owner: the MachXO board's part number (it decides whether the 256, the 640 or MachXO matter), a console session for the vendor tools, and permission to read the licence texts. The licence question stays open.
