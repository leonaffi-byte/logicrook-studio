# Verification time across three build objectives

[LogicRook's automatic simulation check](../../../docs/guide/analysis.md#check-which-simulator-ran)
can now run the original RTL in Icarus and evaluate the routed gates in
LogicRook on eligible Performance, Minimum area and Fast build runs. The
formal comparison still checks the original synthesis model against the
routed design independently.

## Results

The [summary](summary.csv) compares the median of two wall times per
executable. Each case ran twice per version with order reversed for the
second pair. Times start at CLI launch and end at process exit. They
include synthesis, every placement attempted by the requested objective,
routing, packing, verification and final reporting. All 40 runs used a
fresh directory and one seed, automatic trial pins and a 50 MHz request.
Keep these trial images off hardware.

| Case | Objective | Previous (s) | Updated (s) | Time saved | Estimated MHz |
|---|---|---:|---:|---:|---:|
| Spartan-7 SHA-512 | Fast build | 46.866 | 41.285 | 11.91% | 55.76 |
| Artix-7 FIR | Performance | 3.678 | 3.041 | 17.32% | 143.08 |
| Spartan-7 FIR | Minimum area | 5.230 | 4.101 | 21.59% | 158.6 |
| Kintex-7 accumulators | Performance | 3.170 | 2.462 | 22.34% | 342.94 |
| Zynq-7000 PL accumulators | Minimum area | 5.952 | 5.175 | 13.06% | 324.78 |
| GW1N FIR | Minimum area | 3.238 | 2.774 | 14.32% | 85.41 |
| GW2A accumulators | Performance | 4.467 | 4.065 | 8.99% | 179.89 |
| GW5A FIR | Minimum area | 3.675 | 3.115 | 15.25% | 168.38 |
| GW5A CRC | Performance | 4.689 | 3.949 | 15.77% | 240.56 |
| Artix-7 counter | Performance | 0.958 | 0.934 | 2.58% | 395.1 |

The geometric mean of the updated-to-previous time ratios gives
**14.49% less elapsed time** across all ten cases, including the small
counter. The nine cases using native gate evaluation took **15.72% less time**
by the same measure. The times include machine load and process startup.
With only two samples per executable, small differences can reflect that
variation. This compares two LogicRook releases on the same machine.
The results provide no speed ratio against a stock toolchain.

The [individual trials](trials.csv) record executable hashes, timing
estimates, the number of bits compared and the formal proof result.
Every case had identical input, constraints, synthesis JSON, routed design,
simulation gate model, estimated Fmax and configuration across its four
runs. We check the Gowin constraint file contents before normalizing the
embedded path. The 7-series image comparison omits only build date and time
fields and requires configuration readback. Gowin images match byte for byte.
These are software results on a Windows host. No clock was measured on a board.

## Why build time changes

Every eligible run still drives the RTL in Icarus for 2,000 cycles.
The first ten assert reset and the next sixteen let the design settle.
The output comparison covers every remaining cycle. The checker schedules
combinational logic by dependency, updates registers simultaneously,
then reevaluates the gates feeding outputs before sampling them.
A direct asynchronous reset can participate only if it drives every
register with a common polarity and stays asserted for the expected startup
interval. It is released with the clock low. Incomplete traces and changed
reset samples cannot pass. A mixed asynchronous reset network, unsupported gate, extra clock or
unresolved state keeps the full Icarus comparison. Each flattened model
must fit within 64 MiB and the evaluator allows at most 200,000 bits of
combinational operations and 200,000 register bits. System tasks and
preprocessor directives other than standalone default net type settings
for `none` or `wire` also keep the full Icarus path. The small
counter is a control that uses Icarus for both sides in both releases.

The [transition proof](../../../gui/src/engine/transition.rs) prepares the
reference and implementation separately. When a normalized model crossed
16 MiB, the previous CLI discarded the partial transfer and started another
Yosys process to write it to disk. The [binary transfer](../../../gui/src/engine.rs)
now writes the buffered prefix to a private file and continues copying
the same stream. The consumer accepts it only after successful completion.
It retains the 16 MiB buffer threshold, the combined 192 MiB input limit,
the existing deadline and the full SAT proof.

On SHA-512, the median time reported by the simulation checker fell from
13.70 s to 1.25 s. The checker runs concurrently with the formal proof.
The complete build went from 46.87 s to 41.28 s. All four builds compared
65,142 known output bits, with zero unknowns and zero mismatches. The
proof matched 3,674 registers. This design exercises both the common
active-low startup reset and combinational outputs.

## Reproduce

Use a Windows release build with both [toolchains](../../../docs/guide/setup.md)
installed, the same optimized routers and the native 7-series assembler.
The study used OpenXC7 2026-12-13. Set `$previousCli` and `$updatedCli` to
the two binaries, `$sha512Checkout` to the root of the
[pinned secworks checkout](https://github.com/secworks/sha512/tree/24b048915205a86a1900084c277a87c4eaa7290d),
and `$work` to a fresh directory. The runner checks the five
[RTL hashes](../../series7/large/sources.json) and uses the repository
fixtures for the other cases. No external RTL is included here.

```powershell
$env:FPGAFLOW_TOOLCHAIN = (Resolve-Path gui/target/release/toolchain).Path
$env:FPGAFLOW_OPENXC7 = $kit
$env:FPGAFLOW_GOWIN = $suite
$compare = @("scripts/compare_clocked_objectives.py", "--previous", $previousCli, "--updated", $updatedCli, "--rtl", $sha512Checkout, "--work", $work)
python @compare
python @compare --audit
cargo test --manifest-path gui/Cargo.toml --locked --lib clocked::tests -- --ignored
cargo test --manifest-path gui/Cargo.toml --locked --lib transition::tests -- --ignored
```

The [comparison script](../../../scripts/compare_clocked_objectives.py)
rechecks all evidence on disk during the audit. To compare a design with
the full Icarus path manually, use the [checker override](../../../docs/guide/analysis.md#check-which-simulator-ran).
