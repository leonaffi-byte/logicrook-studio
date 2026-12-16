# Parallel placement of 7-series LUT pairs

[Minimum area](../../../docs/guide/build.md#choose-an-artix-7-objective) first measures
the regular synthesis mappings. It can then try packing two logical LUTs into
one physical site, with optional [shared clock enables](../enables/README.md)
or shared XOR logic. The previous release ran these extra placements in
sequence. The updated CLI and Studio share available workers across them.

Across 30 verified builds, the two releases tested the same alternatives and selected the same
implementation in each comparison. Each new placement used its own
directory and mapping input. The synthesis netlist stayed available for
simulation and the formal proof. Each candidate kept all its requested
seeds. The winner was chosen in the same order, independent of when
individual workers finished.

## Measured build times

The [summary](summary.csv) uses median wall time in seconds, from CLI
launch to exit. Each run includes synthesis, placement, routing, bitstream
generation, readback, simulation and formal verification. The
[individual runs](trials.csv) include the executable hashes.

| Design | Device family | Seeds | Runs per version | Previous (s) | Updated (s) | Time saved |
|---|---|---:|---:|---:|---:|---:|
| SHA-512 | Spartan-7 | 1 | 2 | 140.958 | 116.211 | 17.56% |
| CRC-8 | Artix-7 | 2 | 4 | 7.123 | 6.110 | 14.22% |
| CRC-8 | Kintex-7 | 2 | 1 | 7.184 | 6.107 | 14.99% |
| CRC-8 | Zynq-7000 PL | 2 | 1 | 7.059 | 5.976 | 15.35% |
| Counter | Artix-7 | 1 | 4 | 1.215 | 1.207 | 0.68% |
| Accumulator | Artix-7 | 1 | 2 | 5.937 | 5.866 | 1.20% |
| CRC-8 | Artix-7 | 8 | 1 | 13.802 | 13.330 | 3.42% |

The two-seed Artix-7 CRC search took **14.22% less time** and
the one-seed Spartan-7 SHA-512 search took **17.56% less time**.
The two additional CRC cases on Kintex-7 and Zynq-7000 PL each have
one run per release. They check coverage, and provide limited evidence
about elapsed time.

The counter has no extra placements. The accumulator has only one.
At eight seeds the CRC already uses the full worker budget for one
placement. These control builds use the original schedule. Small
timing differences in these rows can arise from normal variation.

All runs targeted 50 MHz on trial pins. The clock figures are estimates.
These tests measure the cost of the search on one Windows PC with a
Core i7-14700. Systems with less memory or fewer cores may have fewer
workers available. When one mapping can use all of them, the alternatives
still run sequentially. Running more placements together can raise peak
memory usage. The [worker limit](../../../gui/src/engine/routing.rs)
applies across the entire group.

## Verification

The [comparison script](../../../scripts/compare_series7_batch.py) checks
each build for a fresh result, successful timing, 2,000 simulation cycles
with no unknowns or mismatches, a SAT equivalence proof and image
readback. It compares the following across repetitions and releases.

- The XDC constraints, synthesis result and mapped placement input.
- The ordered optimization table, including area, estimated frequency
  and status for each trial, the selected mapping and the winning seed.
- For every retained seed of the winning mapping, the routed JSON,
  timing report and FASM. The `routes` column hashes the SHA-256 digests
  in ascending seed order, with FASM, report and routed JSON per seed.
- The selected bitstream, excluding the embedded generation timestamp.

The previous and updated executables ran separately. The order reversed
between consecutive repetitions of each case. LogicRook discards
the unselected mappings after the search, so their recorded trial
metrics are compared. Only the winning mapping has saved route files.

## Reproduce

Use the [OpenXC7 setup](../../../docs/guide/setup.md#artix-7-with-openxc7)
with both executables configured for the same toolchain and optimized
router. The measurements used OpenXC7 2026-12-13. Set `$sha512Checkout`
to the root of a [secworks SHA-512 checkout](https://github.com/secworks/sha512/tree/24b048915205a86a1900084c277a87c4eaa7290d)
matching the [source hashes](../large/sources.json). The other inputs
are repository examples. Use an empty work directory on a host with
at least four available workers so the two-seed cases can run together.

```powershell
python scripts/compare_series7_batch.py --previous $previousCli --updated $updatedCli `
  --openxc7 $kit --rtl $sha512Checkout --work $work --results $results

python scripts/compare_series7_batch.py --audit --work $work --results $results
```

The audit reads the saved builds without launching synthesis or routing.
It rejects missing repetitions, changed outputs, an unexpected schedule
or a comparison of the same executable with itself.
