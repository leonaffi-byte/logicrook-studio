# Checked builds on 7-series and Gowin

See [all three build objectives](objectives/README.md) for the newer
checker, output settling, startup resets and single-pass handling of
large proof inputs. The original Fast build study below describes the
previous scope.

## Synchronous gate simulation

We measured **14.41% less elapsed time** across 21 fresh Fast build cases
using native gate evaluation on Windows. All builds ran simulation and
formal verification. Twenty cases finished sooner. The GW1N CRC took
1.58% longer. The result covers three designs on seven devices and two
runs per mode. These tests measure build time. They do not measure a
faster clock, a smaller circuit or performance on a board.

| Workload | Devices | Icarus on both sides | Icarus RTL with native gates | Elapsed time reduction |
| --- | ---: | ---: | ---: | ---: |
| [Parallel CRC](../../designs/crc8_hx1k/crc8.v) | 7 | 3.233 s | 3.186 s | 1.45% |
| [Accumulators](../../designs/acc8_ecp5/acc8.v) | 7 | 3.386 s | 2.972 s | 12.22% |
| [FIR filters](../../designs/fir_ecp5/fir.v) | 7 | 3.773 s | 2.735 s | 27.51% |
| All three on 7-series | 4 | 3.709 s | 3.024 s | 18.46% |
| All three on Gowin | 3 | 3.147 s | 2.873 s | 8.69% |

Each device and design ran twice in each mode, with order reversed for
the second pair. The [summary](summary.csv) uses medians per case.
The table uses geometric means across cases. The [112 trials](trials.csv)
include 28 small counter builds that used the ordinary Icarus path
in both modes. They are controls and are excluded from the gains above.
The first device access sometimes took several seconds extra. For example,
the first Kintex-7 counter took 3.80 s, and the next three took between
1.18 and 1.25 s. Small differences are within the observed variation.
Formal verification runs concurrently and can limit the elapsed savings.

Each pair used the same CLI, one seed, automatic trial pins, a fresh
directory and `--rebuild`. The counter target was 100 MHz and the other
targets were 50 MHz. Times run from process launch through export.
The script checked every matching input, synthesized netlist, routed
design, estimated frequency and output image. It removes the date and
time fields from 7-series image comparisons. Gowin route JSON embeds the
run directory, so the script checks the referenced CST contents and
normalizes just that filename. Both modes compared 31,584 known output
bits per CRC, filter and accumulator and 15,792 per counter, with zero
unknowns or mismatches.

## How the comparison works

In the original Fast build trial, the [native evaluator](../../gui/src/engine/clocked.rs) took a JSON copy of
the same flattened Yosys model used to write `gate_check.v`. It checks
drivers, sorts combinational gates by dependency, computes next state and
updates all registers together. In this earlier release, only a single direct rising-edge clock,
known register initialization, supported binary logic and registered outputs
were eligible. A parallel mux may contain unknown data in unreachable arms
only when the selector is a fixed one-hot constant. Unsupported circuits,
small or oversized models, source files with system tasks or preprocessing
directives, and configuration replays keep the event-driven comparison.

The [shared testbench generator](../../gui/src/engine.rs) still uses Icarus
to run the original RTL with the same reset, pseudo-random inputs, clock and
sample point. The evaluator consumes every cycle, including the reset and
warmup window. It compares known RTL output bits, counts X and Z separately
from known samples, and reports the first five differences. An incomplete
trace cannot pass. The interactive simulation model and the independent
SAT proof remain available. The [guide](../../docs/guide/analysis.md#check-which-simulator-ran)
explains how to force the full Icarus comparison.

The [tests](../../gui/src/engine/clocked/tests.rs) check invalid models,
signed math, simultaneous state changes, malformed traces and cancellation.
A separate test runs Yosys and Icarus with a signed multiplier and an
accumulator. It compares the two checkers' output for a matching design,
changed data, enable and reset behavior, and X and Z output bits.

## Repeat the measurements

Use a Windows release CLI with the [OpenXC7 and Gowin kits](../../docs/guide/setup.md)
installed. Set `FPGAFLOW_TOOLCHAIN` to the same native tool directory for
both executables. Run from the project root with a new work directory.
Use the CLI hash in the [raw trials](trials.csv) to identify this revision.
The simulation comparison predates the 7-series proof change below.

```powershell
python scripts/compare_clocked_checks.py --cli $cli --work simulation-checks
cargo test --manifest-path gui/Cargo.toml --lib clocked_matches_icarus -- --ignored
```

## SAT proof after remapping

The [32 checked builds](sweep.csv) compare the same native simulator in
two Windows releases on four 7-series devices. We used the same seeds,
inputs, routes and images as the CRC and accumulator measurements above.
Each release ran twice per case in alternating order. All checks passed.
Here the only intended change was the formal proof strategy.

| Design | Before | After | Elapsed time reduction | Cases finishing sooner |
| --- | ---: | ---: | ---: | ---: |
| Parallel CRC | 3.316 s | 2.802 s | 15.50% | 4 of 4 |
| Accumulators | 2.828 s | 2.649 s | 6.32% | 4 of 4 |
| Both workloads | 3.063 s | 2.725 s | 11.03% | 8 of 8 |

The figures use geometric means of per-case medians. The speedups from
these separate experiments cannot be multiplied to estimate a combined
gain. Both include synthesis, routing, packing, simulation, formal checks
and export. No checks were skipped.

For remapped 7-series circuits with 256 through 1,023 matched registers
and no matched memory or hard blocks, the [transition
checker](../../gui/src/engine/transition.rs) now runs ABC's `ifraig`
before the final SAT query. This proves equivalent logic nodes and merges
them. The solver still checks outputs, clocks, reset behavior and next
states against the original synthesis result. The `sat_cells` column
counts the cells imported into the final proof, after simplification.
These are internal proof objects and do not affect FPGA utilization.

On the 32-bit counter a separate direct replay took 0.057 s for the
original proof and 0.178 s with the sweep. Small 7-series designs retain
the direct proof. The existing large-design strategy and fallback remain
in place. Tests that change data, clock, reset and output logic still
have to detect the difference.

To repeat this experiment, use the preceding CLI as `$beforeSweep` and
the new CLI as `$cli` with identical toolchains.

```powershell
python scripts/compare_clocked_checks.py --cli $cli --before-sweep $beforeSweep --work proof-checks
cargo test --manifest-path gui/Cargo.toml --lib proof_checks_data_clock_reset_and_output -- --ignored --test-threads=1
```
