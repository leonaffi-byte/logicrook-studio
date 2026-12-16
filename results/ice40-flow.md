# iCE40: the default flow on 19 benchmarks (2026-11-01)

Flow (`scripts/build.sh` default): Yosys 0.33 `synth_ice40 -abc9` with the `addsub1` and `shiftneg` passes and the
comparator tree (`CMP_TREE=4`), then 16 nextpnr seeds in parallel with `--lut-cascade --lut-cascade-crit 0.6
--router1-visit-factor 1.2 --router1-ripup-penalty 4 --carry-absorb-multi --lut-ff-copy` (nextpnr = upstream + the UL1K
series + `patches/nextpnr`). The bitstream with the highest fmax by `icetime -m` is kept. 19 designs on 14 parts, two
independent seed sets (1-16 and 17-32). Nothing ran on hardware.

| design | device, logic used | fmax MHz, best of 16: seeds 1-16 / 17-32 | median of 16 | check | formal |
|---|---|---|---|---|---|
| acc12_hx1k | HX1K 88 % | 162.72 / 160.52 | 150.52 / 149.81 | pass / pass | pass / pass |
| acc2_lp384 | LP384 53 % | 113.72 / 113.32 | 112.79 / 112.79 | pass / pass | pass / pass |
| acc2s_ul640 | UL640 (UL1K die) 17 % | 66.20 / 66.20 | 65.91 / 65.91 | pass / pass | pass / pass |
| acc8_hx1k | HX1K 62 % | 155.95 / 157.33 | 147.19 / 149.11 | pass / pass | pass / pass |
| acc8_lp4k | LP4K 10 % | 106.93 / 109.48 | 100.55 / 99.92 | pass / pass | pass / pass |
| acc8s_u4k | iCE5LP4K 23 % | 59.43 / 58.82 | 56.22 / 56.92 | pass / pass | pass / pass |
| crc8_hx1k | HX1K 55 % | 190.30 / 191.32 | 184.39 / 178.51 | pass / pass | pass / pass |
| crc8_u2k | iCE5LP2K 19 % | 81.05 / 81.40 | 77.39 / 77.55 | pass / pass | pass / pass |
| fir_up5k | UP5K 17 % + 8 DSP | 39.11 / 38.97 | 37.30 / 37.97 | pass / pass | pass / pass |
| multi_rv2 | HX8K 84 % | 80.77 / 81.51 | 75.41 / 76.65 | pass / pass | pass / pass |
| rv1_hx8k | HX8K 42 % | 82.45 / 80.77 | 79.25 / 77.23 | pass / pass | pass / pass |
| rv1_up5k | UP5K 61 % | 35.19 / 33.71 | 32.52 / 32.55 | pass / pass | pass / pass |
| rv32i_hx4k | HX4K 21 % | 84.21 / 86.77 | 82.53 / 80.98 | pass / pass | pass / pass |
| rv32i_lp8k | LP8K 21 % | 61.71 / 59.95 | 57.23 / 56.77 | pass / pass | pass / pass |
| uart_lp1k | LP1K 56 % | 122.04 / 116.60 | 112.53 / 113.06 | pass / pass | pass / pass |
| uart_u1k | iCE5LP1K 21 % | 69.81 / 68.05 | 66.58 / 65.07 | pass / pass | pass / pass |
| uart_ul1k | UL1K 59 % | 67.26 / 68.29 | 64.84 / 65.40 | pass / pass | pass / pass |
| uart_up3k | UP3K 14 % | 69.81 / 68.36 | 65.43 / 66.15 | pass / pass | pass / pass |
| vox_ul1k | UL1K 90 % | 59.19 / 57.83 | 56.28 / 55.66 | pass / pass | pass / pass |

- **Checks:** all 38 kept bitstreams pass the functional check (simulation against the RTL) and the formal check
  (proven equivalent to the Yosys netlist; hard IP is a black box compared by parameters). The comparator tree is
  proven equal to Yosys' cells for every operator, signed and unsigned, widths from 1 bit (180 cases,
  `tests/yosys/cmptree_equiv.sh`).
- **Build time** (wall, idle host, synthesis not cached, 28 hardware threads): about 4 s (acc8_lp4k, uart_up3k), 10 s
  (vox_ul1k), 32 s (rv1_up5k), 66 s (multi_rv2). Times taken during suite runs are not comparable: other jobs shared the host.
- **Seeds:** 16 seeds cost 1.5-2x the build time of 4 and give about +2 % fmax. The small designs spread about +-5 % between seeds.

## What moved fmax (each against the flow before it, same designs and seeds)

| Change | Effect |
|---|---|
| Carry output onto LUT input I3 (`patches/nextpnr` 0001, 0006) | +2 % |
| Timing-driven LUT cascade (`--lut-cascade-crit 0.6`) | +3 %, the processors most |
| Critical LUT copied into flip-flop-only cells (0007, `--lut-ff-copy`) | +1 %, small designs |
| Synthesis: `abc9` and the `addsub1` pass (P + x - y as one carry chain) | the UART on UL1K most |
| Comparisons as a LUT tree (`lib/yosys/cmptree.v`, from 4 bits) | +4 %; processors +3 to +17 % |
| 16 seeds instead of 4 | +2 % |
| `shiftneg` (Yosys pass) | vox_ul1k only (+2.5 to +5 %); the other 18 unchanged |
| Router1 flat tables (0003) and effort options | same bitstreams; routing about 2x faster |

Tried and dropped: option tuning, timing-driven LUT input permutation, weighted A* in router1, router2, a fitted delay
model, `ALU_LUT`, more chain moves in the simulated-annealing refinement, the timing optimiser, `cmp2logic`, flip-flop
duplication, packing flip-flop-only cells, Yosys 0.70 for the processors (2-2.5x faster synthesis, 5-10 % lower fmax with
the comparator tree; opt-in `LARGE_SRC`).

Known limits: `fir_up5k`'s critical path is a 29-cell adder chain behind the DSP path; `vox_ul1k` is 90 % full and
moves a few percent between seed sets.

## How strong the checks are on iCE40

Planted errors (`scripts/mutate.py`: one decompiled LUT inverted, 12 per design):

| Design | Functional check | Formal check |
|---|---|---|
| uart_ul1k | 6 of 12 | 12 of 12 |
| vox_ul1k | 0 of 12 (random stimulus does not get the VoxLink protocol going) | 5 of 12; the other 7 lie only in the cone of `vox_out_rxd_p`, an output the source leaves undriven (`CHECK_IGNORE`) |

Hard IP and pads: `results/ice40-hardip.md`. Every part and package: `results/ice40-parts.md`.
