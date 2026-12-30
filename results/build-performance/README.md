# Fresh native builds on Windows

The same Rust engine serves Studio and `fpgaflow build`. These measurements cover eight installed targets. OpenXC7 was absent, so the Artix-7 case is recorded as skipped. All images are **unverified on hardware**. The Gowin counter uses trial pins and must not be loaded on a board.

For the user-facing overview of optimization objectives, multi-seed effort and build caching, see [docs/performance.md](../../docs/performance.md). For the full chronological patch-by-patch engineering benchmark log, see [log.md](log.md).

## Results

Each entry shows **before / after**. Times are medians of five forced builds per version, in seconds. Wins count paired rounds with a shorter wall time. Peak is the largest sampled number of simultaneous processes across five runs. The frequency estimates, utilization and bitstream SHA-256 matched across all ten builds for each target. All 80 builds met their timing targets and passed both checks, with identical comparison counts and no mismatches. The [raw trials](trials.csv) include per-resource usage, seed duration, CPU time, image digests and verification counts.

| Target | Wall s | CPU s | Wins | Peak | MHz |
|---|---:|---:|---:|---:|---:|
| iCE40 HX1K | 4.847 / 4.489 | 6.672 / 5.797 | 3/5 | 7 / 6 | 176.85 |
| ECP5 25F | 6.899 / 6.330 | 9.594 / 8.531 | 3/5 | 7 / 7 | 217.34 |
| MachXO2 2000 | 4.858 / 4.916 | 6.531 / 6.484 | 1/5 | 7 / 7 | 163.69 |
| MachXO3 | 6.228 / 6.792 | 9.719 / 9.781 | 1/5 | 7 / 7 | 123.67 |
| Nexus LIFCL-40 | 8.495 / 7.530 | 11.172 / 10.000 | 3/5 | 8 / 8 | 458.51 |
| Gowin GW1NZ-1 | 2.167 / 1.399 | 2.172 / 2.219 | 5/5 | 9 / 7 | 192.23 |
| GateMate A1 | 4.550 / 3.689 | 4.609 / 3.719 | 5/5 | 8 / 6 | 175.59 |
| Cyclone V | 16.729 / 7.687 | 16.703 / 7.750 | 5/5 | 8 / 7 | 249.25 |

The sum of per-target medians fell from 54.773 to 42.831 seconds of wall time (21.8%) and from 67.172 to 54.281 seconds of CPU time (19.2%). Each complete round was faster, with 7.87 to 19.56 seconds saved. Cyclone V, GateMate and Gowin were faster in every pair. Gowin traded slightly more CPU time for lower latency. MachXO2 simulation finished sooner, but its overall median rose by 58 ms. MachXO3 rose by 564 ms. ECP5 and MachXO3 kept the previous simulation and proof paths. Shared host load and route-time variation limit conclusions for the smaller differences.

## Release executables

The table above uses development builds. This one repeats the comparison with the release CLIs of 2026-12-24 (before) and 2026-12-25 (after) on the same host with no other builds running. Each entry shows **before / after** medians in seconds. Images, frequency estimates and check results were identical. The [raw rows](release.csv) hold every run.

| Target | Rounds | Wall s | CPU s |
|---|---:|---:|---:|
| iCE40 HX1K | 5 | 3.22 / 2.94 | 4.31 / 3.80 |
| ECP5 25F | 5 | 4.40 / 4.44 | 6.14 / 6.02 |
| MachXO2 2000 | 3 | 3.77 / 3.56 | 5.03 / 4.81 |
| MachXO3 | 5 | 4.57 / 4.37 | 6.81 / 6.36 |
| Nexus LIFCL-40 | 3 | 6.23 / 5.99 | 7.98 / 7.83 |
| Gowin GW1NZ-1 | 3 | 1.61 / 0.93 | 1.78 / 1.56 |
| GateMate A1 | 3 | 3.43 / 2.82 | 3.61 / 2.98 |
| Cyclone V | 3 | 11.59 / 5.31 | 11.70 / 5.38 |

The sum of the wall medians fell from 38.8 to 30.4 seconds (22%), the CPU sum from 47.4 to 38.7 seconds (18%). Most of the gain comes from Cyclone V, Gowin and GateMate. ECP5 did not change measurably.

## Where the time went

| Target | Synthesis s | Route s | Pack s | Simulation s | Formal s |
|---|---:|---:|---:|---:|---:|
| iCE40 HX1K | 1.563 / 1.542 | 0.858 / 0.866 | 0.501 / 0.469 | 2.196 / 1.562 | 1.737 / 1.632 |
| ECP5 25F | 1.371 / 1.277 | 3.099 / 2.831 | 0.529 / 0.486 | 2.053 / 1.930 | 1.682 / 1.618 |
| MachXO2 2000 | 1.093 / 1.108 | 2.090 / 2.313 | 0.182 / 0.193 | 1.528 / 1.108 | 1.242 / 1.203 |
| MachXO3 | 0.877 / 0.853 | 3.077 / 3.306 | 0.213 / 0.213 | 2.285 / 2.313 | 2.025 / 2.074 |
| Nexus LIFCL-40 | 2.996 / 2.823 | 3.689 / 2.979 | 1.029 / 1.096 | 1.697 / 1.323 | 1.463 / 1.541 |
| Gowin GW1NZ-1 | 0.433 / 0.459 | 0.128 / 0.138 | 1.408 / 0.545 | 1.449 / 0.591 | 0.178 / 0.189 |
| GateMate A1 | 0.415 / 0.368 | 2.686 / 2.727 | 0.068 / 0.071 | 0.370 / 0.366 | 1.179 / 0.244 |
| Cyclone V | 0.419 / 0.440 | 7.072 / 6.719 | 0.061 / 0.050 | 0.352 / 0.331 | 9.246 / 0.305 |

Synthesis runs from the last source-directory update through `synth.log`. Route runs from there to `s1.log`. The remaining columns are **completion times relative to the route log**. They overlap and include waits. The raw CSV also gives the model and comparator compilation milestones, and the engine's seed time including icetime on iCE40. Gowin can load the database before routing finishes, so its pack column measures only the remaining wait. Each CLI invocation has its own temporary directory. The wall timer covers process creation through exit with no export. A Windows Job Object accounts for user and kernel CPU time of the CLI and descendants, including short-lived workers. Active process counts sampled at 5 ms intervals can miss brief peaks.

* Cyclone V's ALM model uses logical right shifts for table lookup. It and the GateMate counter use adders. The transition checker now passes both combinational operators, including their full parameters and connections, into Yosys SAT. The proof still requires bijective register matching, matching initialization and polarities, and equivalent clocks, resets, outputs and next states for all binary inputs and states. Unsupported or inconclusive cases retain the induction path.
* The iCE40, MachXO and Nexus CRC models use literal LUT4 tables and single-bit case equality. The existing synchronous checker accepts only complete binary tables with four unsigned address bits and binary operands. It still uses Icarus for RTL, observes all 2,000 cycles, and falls back to event simulation on unsupported models. The full replay bench remains in `check_tb.v`. The separately compiled trace driver is `check_trace.v`. ECP5 floating input tests and the MachXO3 carry example keep event simulation.
* For five small GW1N dies on Windows, a compatible OSS CAD Suite 2026-12-13 can decode its database while synthesis and routing run. This requires at least four logical CPUs and 2 GiB available memory. The launcher, entry script and Apicula module must match the recorded hashes. One isolated interpreter, one build, one database. The worker waits for the winning route before reading it or creating a file. Cancellation during preload kills and reaps the child. The suite's decoder and writer are unchanged. Explicit reference mode keeps the original launch path.

## ECP5 objective check

Each row compares one forced one-seed build with the default Performance objective to one with `--objective minimum-area`. All six builds passed timing, simulation and formal verification. Register counts were unchanged. The [objective trials](objectives.csv) include elapsed times and image hashes.

| Design | TRELLIS_COMB before / minimum area | MHz before / minimum area |
|---|---:|---:|
| crc8_ecp5 | 688 / 665 | 217.34 / 220.26 |
| acc8_ecp5 | 1,069 / 959 | 163.29 / 177.27 |
| uart_ecp5 | 698 / 690 | 112.76 / 105.79 |

Minimum area reduced the combinational count in all three cases. UART lost 6.97 MHz, so the default remains Performance. Use `fpgaflow build designs/acc8_ecp5 --rebuild --seeds 1 --objective minimum-area` to reproduce the accumulator comparison. These alternatives are separate trials and do not replace any published reference image.

## Verification beyond the timing runs

* The 14 tool-dependent clocked simulation and transition proof tests passed, including injected errors in LUT contents, adder inputs, clock, reset, state, data, memories and outputs. The synchronous simulator was also compared with Icarus on unknown RTL bits. Run them with `cargo test --locked -j4 --manifest-path gui/Cargo.toml --lib -- --ignored --test-threads=1 engine::transition::tests:: engine::clocked::tests::`.
* On each of the three accelerated CRC designs, a one-seed fresh build, comment edit, verified repeat, forced build and explicit Icarus control agreed on the route, image, replay bench and sample counts. The edit reran Icarus. The engine-selection setting is now part of the verified receipt identity on the Lattice targets too.
* The one-seed guards in `tests/fpgaflow/compare_incremental.py` rejected a simulation-only fault twice without issuing a receipt, rerouted a logic change, repaired a damaged comparator, and matched forced runs after frequency and pin changes. The possible-include and disabled-cache cases also passed.
* Closing the stock Gowin loader's input before sending the start byte returned failure without consuming a route or creating an image.

## Reproduction

Use native Windows CPython and run from the repository root. The two executables must be built from the corresponding engine sources with the same toolchain. Set `FPGAFLOW_TOOLCHAIN` to the directory containing `bin` and `share` if it is outside the repository. The script gives every build its own settings and temporary folders. A single round is the default. The longer comparison used

```powershell
py -3 scripts/benchmark_build.py before.exe --compare after.exe --rounds 5 --out trials.csv
```

The benchmark uses `--rebuild --seeds 1` to limit heavy workers on the shared Windows 11 i7-14700 host. It alternates which executable runs first for each target and round. Single-seed timings do not predict multi-seed speedups. The engine already shares synthesis between seeds, bounds routing parallelism and overlaps packing, formal work and simulation preparation. No seed was pruned and no build result was cached across trials. The existing verified-build cache tracks staged source hashes and installation metadata. Replacing binaries or databases while preserving size and modification time still requires an explicit rebuild.

Inputs are `designs/crc8_hx1k`, `crc8_ecp5`, `crc8_xo2`, `crc8_lifcl`, `acc8_xo3` and the Verilog from `counter_artix7` targeting GW1NZ-LV1QN48C6/I5. The two preview targets require explicit pins, so the script creates the existing `gatemate-evb` and `de10nano` counter templates. The Cyclone V estimate does not model speed grades.

The paired CLIs used Cargo's dev profile with debug information and incremental compilation disabled. The application crate, serde_json, serde_core, sha2 and memchr had optimization level 3. Other dependencies used their normal dev settings. SHA-256 values follow.

| File | SHA-256 |
|---|---|
| Before CLI | `10fb242d3731cf70938fc93439a090cef06ede510f08b16febb8461f5367394d` |
| After CLI | `d33ae154a3acfcc62408158c760aa6d039df7a66ec68e5e316a14666fdecbff2` |
| fpgaflow-synth.exe | `d6e4f037fe9566d8f61461bfcb3cff062742d3a2934851a57c077f934969b5e0` |
