# nextpnr patches

ice40opt's changes to nextpnr, one patch per topic. They apply in order on top of upstream nextpnr plus the
iCE40 UltraLite series (`nextpnr-ul1k.patch` of the UL1K support, which also carries the tile-packing fallback and
the legaliser budget):

```sh
git apply nextpnr-ul1k.patch
for p in /path/to/ice40opt/patches/nextpnr/00*.patch; do git apply "$p"; done
```

| patch | what | default | option |
|---|---|---|---|
| 0001-ice40-carry-absorb | A carry output that feeds one LUT input other than I3 is moved onto I3 (LUT_INIT permuted): the LUT becomes the top of the chain instead of a pass-out cell plus a second LUT level. | on | `--no-carry-absorb` |
| 0002-ice40-lut-cascade | Timing-critical LUT-to-LUT connections go through the dedicated `lout -> in_2` cascade wire of the logic tile: timing estimated before placement, arcs taken most critical first, chains of up to 8 cells with one control set; fanout split when the driver has other users. If placement fails, the cascades are dissolved and the design placed again before the tile-packing fallback. | off | `--lut-cascade`, `--lut-cascade-crit <0-1>` (default 0.6) |
| 0003-router1-flat-tables | router1's per-arc A* state in flat tables indexed by wire (generation stamps) instead of hash maps, on iCE40. Same results, faster. | on | - |
| 0004-router1-stall-limit | router1 gives up when the number of arcs left has not reached a new low for max(10000, arcs/2) iterations (arcs ripping each other up forever) instead of running for hours. | on | setting `router1/stallLimit` |
| 0005-router1-effort-options | The search effort after a sink is reached and the scale of the rip-up penalties become settings. | 2, 1 (unchanged) | `--router1-visit-factor`, `--router1-ripup-penalty` |
| 0006-ice40-carry-absorb-multi | A carry output with several LUT users is moved onto I3 of its most critical user (timing estimated before placement, criticality >= 0.5); the other users keep the pass-out. | off | `--carry-absorb-multi` |
| 0007-ice40-lut-ff-copy | A flip-flop whose logic cell holds only a pass-through LUT (its D comes from a LUT with other users) gets a copy of that driving LUT when the connection is critical (estimate before placement, criticality >= the limit). The LUT and the FF then share a cell, which removes one LUT and one route from the path. Drivers that are carry sums, or that take inputs from a carry or cascade wire, are not copied. | off | `--lut-ff-copy`, `--lut-ff-copy-crit <0-1>` (default 0.6) |
| 0008-ice40-i2c-site-rows | The I2C core of an `SB_I2C` is found by its row on the iCE5LP too (21; 31 on the UP5K). | on | - |
| 0009-ice40-sb-io-od-ultra | `SB_IO_OD` on iCE40 Ultra and UltraPlus: an SB_IO marked open-drain, on the pad the constraint gives. | on | - |
| 0010-ice40-i2c-sda-output-default | `SB_I2C` without the attribute: `SDA_OUTPUT_DELAYED` off, as iCEcube2 sets it. | on | - |
| 0011-ice40-u4k-table-fixes | iCE5LP: `CLKHF_FABRIC` of `SB_HFOSC`, and the pad-to-global bits as iCEcube2 sets them (`tests/hardip/README.md`). Needs the chip database built again. | on | - |
| 0012-ice40-sb-io-i3c | `SB_IO_I3C` on the UltraPlus, with its pull-up enables from the fabric. | on | - |
| 0013-ice40-smcclk | `SB_SMCCLK`: the iCE5LP's SMCCLK cell of IceStorm's chip database. The primitive's name is this project's; no open source gives one. Frequency not known. | on | - |
| 0014-ice40-pll-pad-bits | Bits of a PLL's pads as iCEcube2 sets them. LP1K/HX1K with two outputs: `ENABLE_ICEGATE_*` in the `Icegate` bit of the output's IO tile, port B's input off. UP3K/UP5K: `cf_bit_39` off on the PLL's own pad. | on | - |
| 0020-ice40-lm4k-device | iCE40LM4K: `--lm4k`, chip database from IceStorm, LM1K and LM2K on the same die. Timing was LP8K's, an unverified estimate (0026 replaces it), and every run warned that fmax is not valid for the part. | new device | `--lm4k` |
| 0021-ice40-extra-packages | Package pin tables IceStorm does not have, from `ice40/extra_packages.txt` (Project Combine, 0BSD), through `chipdb.py --extra-pins`. Needs the chip databases built again. | on | - |
| 0022-ice40-lm4k-pll-sdo | LM4K: the PLL's SDO on the wire iCEcube2's builds use. | on | - |
| 0023-ice40-extra-ieren | IE/REN entries for the pads of those packages that IceStorm's `.ieren` lacks. Without them nextpnr stops on `iez != -1`. | on | - |
| 0024-ice40-lm4k-warmboot-gbuf | LM4K: `SB_WARMBOOT` inputs in the right order; two pads taken off the global buffer table. | on | - |
| 0025-ice40-ultra-gbuf-pads | iCE5LP, UP5K: the same two pads taken off the global buffer table. A `SB_GB_IO` there is now an error, as in iCEcube2; the pads stay usable as plain IO. | on | - |
| 0026-ice40-lm4k-timing | iCE40LM4K: timing tables `timings_lm4k.txt` (patches/icestorm/0001) instead of LP8K's; the warning becomes a note on where the data comes from. Placement estimate stays LP8K's. | new device | `--lm4k` |
| 0027-ice40-u4k-ir-drv | iCE5LP `SB_IR_DRV`: bel from IceStorm's u4k table (patches/icestorm/0002), current reference from `SB_LED_DRV_CUR` as `SB_RGB_DRV`, pad (21, 21, 0) fixed (CM36 ball A6; packages without it are refused), `IR_CURRENT` as a 10-bit thermometer code (iCEcube2 refuses others), no half-current mode. Bits as iCEcube2 for 6 current values on CM36 (all 10 current bits). | new cell | none |

Patch 0031 accelerates the optional iCE40 timing optimizer used by Studio and
the native CLI with `--opt-timing`. It keeps the same number of refinement
rounds, reuses timing data until a cell moves and avoids duplicate visits
in the placement search. The [Windows comparison](../../results/build-performance/log.md#ice40-placement-and-routing-trials-on-windows)
covers exact configuration replays and the separate changes to routing options.
Common patch 0018 adjusts selected HeAP refinement trials on fixed-pin
Ultra designs without DSP cells. Common patch 0019 uses the iCE40 switch
binding to check for routing conflicts. See the [paired builds](../../results/build-performance/log.md#fixed-pin-ultra-placement-and-ice40-routing-on-windows)
for the clock estimates and remaining timing misses.
Common patch 0020 reuses Nexus routing endpoints and allocates wire tables
in pages. See the [Nexus measurements](../../results/build-performance/log.md#nexus-routing-and-multiplier-verification-on-windows)
for per-worker memory and timing results.
Common patch 0021 reuses HeAP equation buffers and indexes each net’s pins
once. The [four-family comparison](../../results/build-performance/log.md#analytical-placement-on-windows)
checks every routed seed and measures the solver separately from the full build.

Common patch 0022 calculates wire length directly for nets with up to eight
sinks. It reads each pin after all cells in the proposed move are placed.
See the [placement measurements](../../results/build-performance/log.md#scoring-small-nets-on-windows)
for the timing comparison and checks against full wire lengths.

Common patch 0023 changes the timing weights and number of placement
sweeps on selected intermediate-temperature Nexus trials. The
[Nexus comparison](../../results/build-performance/log.md#nexus-placement-refinement-on-windows)
covers the clocks, trial budgets and full verification results.

Patches 0008-0014 are hard IP support, tested by `tests/hardip/` (`results/ice40-hardip.md`). Patches 0020-0026 add the LM parts and package tables and correct their tables, tested by `tests/parts/` (`results/ice40-parts.md`). 0027 is hard IP again (`tests/hardip/`).

The default binary has all of them (built by `scripts/install_deps.sh`, installed 2026-11-02). Before the swap it gave the same bitstream as the 0001-0007 binary, with check and formal passing, on all 19 benchmarks and 115 pin designs; afterwards `tests/run_all.sh quick` and two LM4K designs with planted faults gave the expected results (`results/ice40-parts.md`).

ice40opt's flow (`scripts/build.sh`) runs `--lut-cascade --lut-cascade-crit 0.6 --router1-visit-factor 1.2
--router1-ripup-penalty 4 --carry-absorb-multi --lut-ff-copy`. Effect on the benchmark suite: `results/ice40-flow.md`.

Tests: `tests/nextpnr/run.sh` (WSL) builds five benchmarks with the patched nextpnr and checks that with the
options of patches 0001-0005 the bitstreams are identical to those of the experiment build the first results were
measured with, that carry absorb and the LUT cascade take effect, that `--no-carry-absorb` works, and that every
bitstream, including the full flow with 0006-0007, is formally equivalent to the Yosys netlist (`scripts/equiv.sh`).

Not included (tried and dropped, `results/ice40-flow.md`): timing-driven LUT input permutation, weighted A* in router1,
fitted delay model, simulated-annealing and timing-optimiser parameter sweeps, more chain moves in the
simulated-annealing refinement, the timing optimiser on the current flow.
