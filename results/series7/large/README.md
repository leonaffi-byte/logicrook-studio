# Fast placement on larger 7-series designs

The [replay samples](samples.csv) compare the placement and routing stages with identical mapped input, pins, device database, cached delay matrix, 50 MHz target and seed. Both routers include the same DSP timing corrections. Every run uses a separate process. Each design ran in baseline-first order for seed 1 and candidate-first order for seed 2. Elapsed time includes loading and writing results, including the detailed timing report. It excludes synthesis, bitstream conversion and verification.

| Design | Packed cells | Seed 1 seconds, before → after | Seed 2 seconds, before → after | Seed 1 estimated MHz, before → after | Seed 2 estimated MHz, before → after |
|---|---:|---:|---:|---:|---:|
| PicoRV32 | 2,212 | 3.818 → 3.465 | 3.473 → 3.370 | 169.434 → 169.434 | 162.893 → 162.893 |
| AES | 7,062 | 16.161 → 14.401 | 18.864 → 11.956 | 72.501 → 83.773 | 78.046 → 73.926 |
| JPEG inverse DCT | 8,112 | 11.925 → 8.921 | 11.815 → 7.839 | 125.691 → 125.691 | 116.904 → 115.714 |
| VexRiscv Full | 5,612 | 13.403 → 9.971 | 13.205 → 10.243 | 127.698 → 123.977 | 121.462 → 116.360 |
| SHA-512 | 9,899 | timeout → 31.545 | timeout → 39.548 | unavailable → 58.761 | unavailable → 58.048 |

Across the eight completed pairs, place-and-route was **1.276× faster**. Estimated frequency rose **0.10%** and physical LUT sites rose **0.18%**. These are geometric means of paired ratios. Logical LUT, register, carry, DSP and block RAM counts were unchanged. The two SHA-512 timeouts at 75 seconds are excluded from every mean. No speedup or frequency change is assigned to a timeout. PicoRV32 produced identical FASM on each corresponding seed. VexRiscv lost frequency on both seeds. Wall times come from one Windows machine, with one run per input, seed and mode. Machine load can affect these times.

The [older 16-case comparison](../profiles/README.md) uses different designs, code revisions and a stock open-source baseline. Its speedups cannot be multiplied by the numbers here. Likewise, the previous estimated frequency for JPEG omitted all 33 DSPs. For these runs the router recognized all 33 JPEG DSPs and all four VexRiscv DSPs. The replay checks for synchronous operand endpoints and for paths launched by DSP outputs. A launch count measures visible direct paths in the detailed report. It need not equal the number of DSPs. These are partial data-path timing models derived from [Yosys](../../../THIRD_PARTY_LICENSES.md). They do not validate control, hold, speed grade or hardware timing.

## What changed

[Patch 0016](../../../patches/nextpnr-artix7/0016-time-input-registered-products.patch) models direct products with registered operands and products with an extra output register. A transparent operand can still propagate through the multiply while the other operand launches from its register. Dynamic arithmetic controls are excluded.

[Patch 0017](../../../patches/nextpnr-artix7/0017-scale-fast-placement.patch) reuses cluster-move storage and checks placement legality before computing cost. With the new Fast build option, designs of 4,096 cells or more try seven moves per cell for at most 18 refinement rounds. At 8,192 cells or more HeAP also uses alpha 0.1 and criticality exponent 2. Smaller designs keep the original search. The unmodified CLI flags remain available on older routers.

## Further refinement trial

A [second trial](refinement.csv) reduced the Fast build budget from seven moves and 18 rounds to five moves and 14 rounds. The experiment changed only those two constants in `common/place/placer1.cc` after applying patch 0017. It reused the same input hashes, constraints and both seeds for each of the four designs above the 4,096-cell threshold. The shipped profile is the comparator for this trial. PicoRV32 is below the threshold.

The trial improved geometric-mean route speed by 0.30% and estimated clock frequency by 1.76%. Physical LUT sites increased by 0.16%. SHA-512 lost frequency on both seeds. The single wall-time observation per case cannot establish a reliable sub-percent improvement. None of the three aggregate changes cleared 5%, so the installed build retains seven moves and 18 rounds. This measures one additional tuning step. It places no theoretical upper bound on other algorithms.

## Timing analysis during routing

[Patch 0018](../../../patches/nextpnr-artix7/0018-reuse-routing-timing.patch)
resolves the connections in the timing graph once per Router2 invocation.
Each routing round reads the latest net delays, propagates arrival and
required times, and recomputes setup slack and criticality. The final
report still uses the full analyzer, including hold checks. Designs with
multicycle setup attributes use the original calculation throughout.

The [matched routing trials](routing.csv) use the same 0017 Fast placement
settings on both executables. We alternated execution order between seeds
1 and 2. Each number below is the geometric mean of the ratios of previous
to current elapsed time. A ratio above one means faster execution.

| Design | Place and route | Router2 alone | Routing rounds across both seeds |
|---|---:|---:|---:|
| PicoRV32 | 1.009× | 1.122× | 131 |
| AES | 1.145× | 1.175× | 194 |
| JPEG inverse DCT | 1.017× | 1.031× | 27 |
| VexRiscv Full | 1.102× | 1.125× | 63 |
| SHA-512 | 1.029× | 1.072× | 155 |
| **All ten pairs** | **1.059×** | **1.104×** | **570** |

Total place-and-route time fell from 143.066 to 135.137 seconds.
Nine pairs ran faster. PicoRV32 seed 1 took 3.517 seconds versus 3.511.
One run per executable per seed limits the precision of small differences.
The routed JSON, detailed timing and utilization report, and FASM were
byte-identical in each pair. The measurements exclude synthesis, image
assembly and verification. They compare successive LogicRook routers.

A separate diagnostic build recomputed each port's setup slack and
criticality with the original analyzer on every round. All five designs
passed on seed 1, covering 345 rounds. Set the C++ compiler flag
`-DFPGAFLOW_VERIFY_ROUTING_PLAN` when building to repeat this check.
Use an ordinary release build for speed measurements.

We also compared the counter, CRC, accumulator and FIR on one device
from each of the four supported families. All 16 diagnostic builds passed
the per-port checks across 573 rounds and produced the same three files
as the previous router. Separate tests covered opposite clock edges and
the multicycle fallback.

The installed Windows router was built again from a clean checkout. It
reproduced the three output files in every large-design pair. All 441
[delay tables](../delays/README.md) were regenerated for its binary hash.
The measured offsets were unchanged. All 16 fresh CLI builds loaded the
tables and passed timing, simulation, formal equivalence and configuration
readback. Their [configuration image hashes](../delays/summary.csv)
matched after excluding the generator date and time. These are software
checks. The five larger designs retain the verification limits below.

## Reusing routing costs

[Patch 0019](../../../patches/nextpnr-artix7/0019-reuse-search-costs.patch)
reuses the destination wire already found by Router2 when computing
the default zero-load delay. It skips lookups in empty maps and computes
queue priority once per insertion. Other cost callbacks use the existing
path. Placement, delay tables and timing constraints stay the same.

The [paired timings](wire_costs.csv) compare the 0018 and 0019 release
routers. Times in seconds sum the two seeds for each design. Speedups
use the geometric mean of the individual before/after ratios.

| Design | Place and route before | After | Speedup | Router2 before | After | Speedup |
|---|---:|---:|---:|---:|---:|---:|
| PicoRV32 | 6.585 | 6.360 | 1.034× | 2.21 | 1.95 | 1.135× |
| AES | 23.635 | 22.519 | 1.050× | 15.59 | 14.50 | 1.075× |
| JPEG IDCT | 17.854 | 16.341 | 1.093× | 8.69 | 8.14 | 1.068× |
| VexRiscv | 21.652 | 20.861 | 1.038× | 14.39 | 13.59 | 1.059× |
| SHA-512 | 76.652 | 72.865 | 1.048× | 42.23 | 38.52 | 1.092× |
| All ten pairs | 146.378 | 138.946 | 1.052× | 83.11 | 76.70 | 1.086× |

Place and route sped up in nine pairs. PicoRV32 seed 2 went from 3.104
to 3.140 seconds. Router2 sped up in all ten pairs. Each executable ran
once per design and seed, with run order reversed on the second seed.
Host load can affect short runs. The comparison excludes synthesis,
bitstream generation and verification. Routed JSON, detailed timing and
utilization reports, and FASM matched byte for byte in all ten pairs.
The [VexRiscv startup issue](#vexriscv-startup) still applies.

A separate build with `-DFPGAFLOW_VERIFY_WIRE_COST` checked each optimized
delay against the original callback and checked the skipped wire lookups.
It exercised all five designs on seed 1 across 345 routing rounds.
Regenerating the [441 part tables](../delays/README.md) for the new
executable preserved every measured offset. Sixteen fresh builds across
the four families loaded the new tables, passed timing, simulation, formal
equivalence and configuration readback, and reproduced the previous
image hashes after excluding timestamps. These checks ran without boards.

## Checking fewer placement candidates

[Patch 0020](../../../patches/nextpnr-artix7/0020-reduce-placement-probes.patch)
checks whether a standalone LUT could share its inputs with the existing
LUT before attempting a move into an empty slot. The placer reuses the
search bounds while the radius is unchanged. If every slot has already
failed for this cell, it preserves the random draws used to break ties.

The rules for memory sites, five-input LUTs and shared output pins apply
at each of the eight positions in a logic tile. During placement, the
router remembers which positions passed those checks. A LUT or register
change requires rechecking its position. A carry change requires checking
all four positions in its slice. Failed checks remain pending, and the
router checks all positions again after placement.

The [paired results](placement_probes.csv) compare routers through 0019
and 0020. Each time in seconds sums two seeds. Speedups are geometric
means of the paired ratios. Placement adds HeAP time and simulated
annealing refinement time. Strict legalisation is already part of HeAP.

| Design | Placement before | After | Speedup | Place and route before | After | Speedup |
|---|---:|---:|---:|---:|---:|---:|
| PicoRV32 | 3.41 | 2.82 | 1.213× | 6.313 | 5.857 | 1.078× |
| AES | 5.26 | 4.86 | 1.082× | 32.078 | 30.921 | 1.038× |
| JPEG inverse DCT | 5.38 | 4.61 | 1.157× | 22.264 | 21.001 | 1.062× |
| VexRiscv Full | 5.45 | 4.35 | 1.251× | 26.931 | 25.649 | 1.050× |
| SHA-512 | 43.21 | 30.17 | 1.432× | 101.388 | 88.393 | 1.150× |
| All ten pairs | 62.71 | 46.81 | 1.222× | 188.974 | 171.821 | 1.075× |

Total placement time fell by **25.4%**.
Strict legalisation took 16.09 seconds, down from 29.76.
Total place-and-route time fell by **9.1%**.
The updated router finished sooner in 10 of 10 pairs. Each seed ran
once per executable, with order reversed for seed 2. Host load can affect
the results. The replay excludes synthesis, image assembly and verification.
All ten pairs reproduced the previous routed design, detailed timing and
resource report, and FASM byte for byte. Estimated clock frequencies and
resource counts stayed the same. The [VexRiscv startup issue](#vexriscv-startup)
still applies.

A separate diagnostic build with `-DFPGAFLOW_VERIFY_PLACEMENT` tried
each rejected LUT placement against the full validator, compared the
five-input test with an ordered set, and reran tile validation with all
position checks enabled. It passed seed 1 on all five designs. The
diagnostic checks were disabled for the measurements.

### Fresh builds with both routers

We rebuilt the [441 part tables](../delays/README.md) for the new
binary and compared each table with the installed data. Every measured
offset and routing graph hash matched. The [16 paired builds](placement_checks.csv)
used one CLI and the same synthesis tools with both routers. Each build
used its own prepared table, passed simulation and formal equivalence,
met the test clock and matched the configuration readback. The paired
images matched after excluding generator timestamps. The comparison
normalizes the two installation paths in Yosys source references.

For the accumulator and FIR, the latest CLI maps logic differently from
the older delay-table experiment. The fresh baseline isolates the router
change. Comparing against the older archive alone would have attributed
eight image changes to the router.

The installed router also reproduced the six 7-series cases in the
[clocked build comparison](../../clocked/objectives/README.md) across
three build objectives. These are software tests without hardware.

### Separate candidate ranking trial

The pinned HeAP control-set comparator uses `b.y` for both terms of
the second Manhattan distance in `find_control_set_candidates`. As a
result, comparing a location to itself can return true. This violates
the ordering required by `std::stable_sort`. Changing the first term
to `std::abs(b.x - cx)` changed the placement for SHA-512 seed 1.
A single placement-only run with verbose logging took 23.89 seconds
versus 22.90 seconds. The trial was excluded from 0020 because it changes
the search order. It needs its own routing and clock comparison. The
results above establish reproducibility for the tested binaries and
inputs only.

## Reusing connections in the equation solver

[Patch 0022](../../../patches/nextpnr-artix7/0022-reuse-placement-equations.patch)
prepares the pin locations, row numbers, cluster offsets and timing
weights once per group of cells. Both placement axes use that list.
Each of the five iterations on each axis reads the current coordinates
and recomputes net bounds, distances and matrix coefficients. The
placer also reuses storage and writes the sorted columns directly
into the sparse matrix. The solver, tolerance and iteration counts
stay the same. The measured equation time includes preparing the list.

The [paired measurements](equations.csv) compare routers through 0021
and 0022. These are the same five frozen placement inputs used for
[the earlier comparison](placement_probes.csv). In particular, this
SHA-512 input predates [shared enables](../enables/fast/README.md).
Each cell below sums seconds for seeds 1 and 2. Placement includes
solving and refinement. Place and route includes placement and file
I/O. The three timings overlap.

| Design | Solve before | After | Placement before | After | Place and route before | After |
|---|---:|---:|---:|---:|---:|---:|
| PicoRV32 | 0.63 | 0.24 | 4.53 | 2.94 | 8.98 | 6.13 |
| AES | 1.45 | 0.94 | 5.91 | 5.08 | 37.36 | 36.46 |
| JPEG inverse DCT | 1.60 | 0.69 | 9.88 | 8.65 | 32.99 | 36.74 |
| VexRiscv Full | 1.50 | 1.01 | 7.24 | 8.68 | 44.74 | 45.37 |
| SHA-512 | 7.98 | 5.18 | 41.10 | 44.54 | 122.91 | 134.19 |

Equation time fell in all ten pairs. Using geometric means of the
paired ratios, equation time fell **45.13%**, placement time fell
**6.11%** and elapsed place-and-route time fell **2.27%**.
Seven routes finished sooner. Across the whole batch the elapsed
times instead totaled 246.97 seconds before and 258.89 seconds after,
since the longer SHA-512 and JPEG trials outweighed the smaller wins.

System load varied during the sweep, including a concurrent compilation.
The first PicoRV32 pair had an unusually slow baseline. Excluding that
one pair gives **41.09% less** equation time, **0.17% more** placement
time and **4.22% more** place-and-route time. The solver improvement
was consistent. The single runs do not establish an overall speedup.

Both routers produced identical routed netlists, timing reports and
FASM for all ten pairs. The [VexRiscv startup failure](#vexriscv-startup)
remains. Matching that route does not establish simulation equivalence.

The [16 additional pairs](equation_checks.csv) used fresh LogicRook
builds of a counter, CRC, accumulator and filter on one device in
each of the four families. Each build met timing, passed simulation
and formal verification and matched bitstream readback. Paired
designs, reports and images matched exactly.

The [newer SHA-512 mapping](../enables/spread/README.md) also ran
through the installed CLI on XC7A35T CPG236-1 with eight seeds. All
eight routed netlists, FASM files and timing reports matched the
previous router byte for byte. The CLI again selected seed 2 at
63.88 MHz with 3,954 occupied LUT sites. It passed simulation, formal
equivalence and readback. That full run took 79.67 seconds under a
different machine load, so it is a functional check only.

## Wire location experiment

The [experimental patch](wire_locations.patch) keeps separate source
and destination coordinates for 4,096 wires per direction in each
Router2 worker. Each entry checks the full wire ID on lookup. A diagnostic
build also called the original estimator on every lookup. Its results
agreed on seed 1 of all five designs, across 345 routing rounds.

The [ten paired results](wire_locations.csv) used the installed 0018
router as the baseline. They alternated run order by seed, used the
same inputs and excluded compilation, synthesis and bitstream assembly.
All ten pairs reproduced the previous routed JSON, detailed report and
FASM byte for byte. The design files, clocks and device utilization
therefore stayed the same.

**We rejected the change.** Total place-and-route time increased from
140.708 to 147.016 seconds. Four pairs ran faster. Both JPEG runs
slowed down and accounted for 6.263 seconds of the 6.308 second
increase. The geometric mean of the baseline-to-candidate time ratios
was 0.941. Each executable ran once per design and seed, so small
differences remain sensitive to host load.

To reproduce this experiment, apply the patch after 0018 in a private
router build and replay the same inputs with `--compare-routing` and
`--timeout 160`. The production builder excludes this patch.


## Verification

[End-to-end results](verification.csv) come from one fresh seed-1 Fast build per design. The final FASM must match the measured route byte for byte. All five passed native versus reference configuration-frame comparison, image comparison outside timestamps, part and IDCODE checks and readback. The automatic trial pins are for software checks only. Do not program these images.

PicoRV32, JPEG, AES and SHA-512 passed 2,000 simulation cycles and the transition proof. The JPEG proof compares 41 matching hard blocks. The proof checks every exposed hard-block input and assumes equal blocks have the same behavior. It cannot prove a physical block's internal implementation. The original VexRiscv case failed simulation and is excluded from verified builds.

### Large transition proofs

In the [previous run](verification_before_sweep.csv), AES and SHA-512 exhausted the formal budget. The updated [proof engine](../../../gui/src/engine/transition.rs) uses the bundled Berkeley ABC to merge functionally equivalent logic in comparisons with at least 1,024 matched registers. The Yosys miter retains the same inputs, clock and reset functions, next-state bits and outputs. ABC runs `strash` and `ifraig` on the combinational comparison. The final SAT query still has to prove that no input can raise the mismatch signal. A tool error can retry the original comparison within the remaining time.

| Design | Matched registers | Final SAT variables before | Final SAT variables after | Result |
|---|---:|---:|---:|---|
| AES | 2,994 | 1,076,888 | 3,042 | Proven |
| SHA-512 | 3,674 | 1,172,012 | 3,722 | Proven |

These counts describe the final solver query. They exclude ABC's internal work. The transition check still has 30 seconds and the fallback proof has 60 seconds in this experiment. No proof budget was extended. All five original cases retained their earlier FASM hashes, Fmax estimates and resource counts. The new verifier changes neither placement nor routing.

### VexRiscv startup

The original test first diverged on `iBusWishbone_ADR[4]` at cycle 169. Replaying the same stimulus against the pre-placement synthesized model gave the same 29,368 mismatching bits. At cycle 165 the RTL took a trap with `CsrPlugin_mtvec_base` still unknown. The implemented register had powered up at zero in the model. The fetch PC and cache fill decisions then diverged. The test drives random inputs, without a firmware sequence that initializes the trap address.

The [diagnostic runs](vex_startup.csv) use copies of the pinned source and the same trial pins. They stay separate from the original benchmark.

| Source | Simulation | Formal |
|---|---|---|
| Original source | 29,368 mismatching bits | Skipped after simulation failed |
| Initialize the trap base to zero | 0 mismatches | Inconclusive |
| Also drive the unused instruction write data to zero | 0 mismatches | Proven under the reported hard-block assumptions |

The first edit alone left the programmed FASM features identical after removing comments and blank lines. In a separate simulation-only negative control, setting the RTL trap base to one while keeping the synthesized model unchanged produced 22,884 mismatching bits. For the second edit, the original HDL already tied the instruction bus write enable low and drove its 32 write-data bits with explicit unknowns. Providing defined data also changed the implementation. Both diagnostic runs still had unknown RTL samples. Their counts appear in the CSV and those samples were excluded from simulation comparison. Neither run clears the original failure.

The VexRiscv test uses 284 of 285 available pads. An earlier trial used a single-site HP input that produced an invalid frame-word warning. The revised trial assignment prefers ordinary HP inputs. The samples above use this revised pin file on both sides. The assembler now rejects the reference converter's invalid-word diagnostic even if that process exits successfully.

## Reproduce

1. Build the current release CLI and the [optimized router](../../../scripts/build_artix7_router.py) with the pinned OpenXC7 kit. For the placement experiment, build with the patch list ending at 0016 and 0017. For the timing experiment, use 0017 and 0018. For wire costs, use 0018 and 0019. For the placement checks, use 0019 and 0020. The recorded baseline and candidate executable hashes are in the samples.
2. Use [the source manifest](sources.json) to check out the four external repositories under `sources/<owner>/<repo>` at the listed revisions, preserving original line endings. Keep their licenses with each checkout. The test copies only the listed HDL into private work directories and checks every SHA-256 digest. The PicoRV32 wrapper and firmware are already in this repository.
3. For the fresh builds, prepare the [optional delay tables](../delays/README.md) separately for each toolchain. Use the same CLI, synthesis executable and libraries. The `check_series7_placement.py` arguments point to toolchain directories. The replay script takes router executables.
4. Run the checks from the project root with new output directories. Set `FPGAFLOW_FORMAL_TIMEOUT` to 60 seconds to match the checked run. The first command returns a nonzero status if verification is incomplete. Inspect each log. The replay can still measure completed routes independently.

```text
python tests/nextpnr/check_series7_large.py --cli <release-cli> --toolchain <toolchain> --openxc7 <kit> --sources <sources> --work <checked> --vex-diagnostics
python scripts/compare_series7_placement.py --inputs <checked>/inputs --baseline <router-through-0016> --candidate <router-through-0017> --openxc7 <kit> --work <replay> --timeout 75
python scripts/compare_series7_placement.py --compare-routing --inputs <checked>/inputs --baseline <router-through-0017> --candidate <router-through-0018> --openxc7 <kit> --work <routing> --timeout 110
python scripts/compare_series7_placement.py --compare-routing --inputs <checked>/inputs --baseline <router-through-0018> --candidate <router-through-0019> --openxc7 <kit> --work <costs> --timeout 160
python scripts/compare_series7_placement.py --audit-routing results/series7/large/wire_costs.csv
python scripts/compare_series7_placement.py --compare-routing --inputs <checked>/inputs --baseline <router-through-0019> --candidate <router-through-0020> --openxc7 <kit> --work <placement-checks> --timeout 160
python scripts/compare_series7_placement.py --audit-routing results/series7/large/placement_probes.csv
python tests/nextpnr/check_series7_placement.py --cli <release-cli> --openxc7 <kit> --baseline <toolchain-through-0019> --candidate <toolchain-through-0020> --work <fresh-checks> --jobs 3
python scripts/compare_series7_placement.py --compare-routing --inputs <checked>/inputs --baseline <router-through-0021> --candidate <router-through-0022> --openxc7 <kit> --work <equation-tests> --timeout 180
python scripts/compare_series7_placement.py --audit-routing results/series7/large/equations.csv
python tests/nextpnr/check_series7_placement.py --cli <release-cli> --openxc7 <kit> --baseline <toolchain-through-0021> --candidate <toolchain-through-0022> --work <equation-checks> --jobs 2
python -m unittest discover -s tests/nextpnr -p test_series7_placement.py
iverilog -g2012 -s ram_dual_tb -o ram_dual.vvp gui/src/engine/artix7/ram18.v tests/nextpnr/ram_dual_tb.v
vvp ram_dual.vvp
```

To run the bundled proof tests, point `FPGAFLOW_TOOLCHAIN` at the native installation and use `cargo test --manifest-path gui/Cargo.toml --lib engine::transition::tests:: -- --include-ignored`. The large comparison checks 2,048 registers, first with equivalent logic and then with a data, clock, reset or output error on the last register. All four changes must fail proof.

The software tests include asynchronous reset polarity, reset value and reset-signal mutations. For supported RAM shapes and restrictions, see [the setup guide](../../../docs/guide/setup.md).
