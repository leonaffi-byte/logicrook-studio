# Performance, Objectives & Build Caching

LogicRook Studio and the native `fpgaflow` CLI share the same Rust build engine. A **fresh build** runs synthesis, multi-seed place-and-route, bitstream packing, timing analysis, post-route simulation and formal equivalence checks — sharing synthesis across seeds and overlapping packing, simulation and formal verification where safe. An **unchanged repeat** restores the verified result from cache without rerunning the toolchain.

For the full chronological patch-by-patch engineering benchmark history (Studio UI, Yosys, nextpnr, ABC9, verification and caching experiments), see [`results/build-performance/log.md`](../results/build-performance/log.md). For the eight-family Windows release dataset and raw CSVs, see [`results/build-performance/README.md`](../results/build-performance/README.md).

## Key build times

Measured with the Windows x64 release CLI (`--rebuild --seeds 1`, full simulation and formal equivalence checks enabled) on Windows 11 (Intel Core i7-14700). Each value is the median across paired rounds from [`results/build-performance/README.md`](../results/build-performance/README.md#release-executables):

| Target | Example | Wall time (s) | CPU time (s) | Estimated Fmax (MHz) |
|---|---|---:|---:|---:|
| iCE40 HX1K | `crc8_hx1k` | 2.94 | 3.80 | 176.85 |
| ECP5 25F | `crc8_ecp5` | 4.44 | 6.02 | 217.34 |
| MachXO2 2000 | `crc8_xo2` | 3.56 | 4.81 | 163.69 |
| MachXO3 | `acc8_xo3` | 4.37 | 6.36 | 123.67 |
| Nexus LIFCL-40 | `crc8_lifcl` | 5.99 | 7.83 | 458.51 |
| Gowin GW1NZ-1 | `counter` (trial pins) | 0.93 | 1.56 | 192.23 |
| GateMate A1 | `gatemate-evb` counter | 2.82 | 2.98 | 175.59 |
| Cyclone V | `de10nano` counter | 5.31 | 5.38 | 249.25 |

- **Cached repeats (Windows native):** Across **16 installed-build projects**, restoring verified results reduced total CLI wall time from **62.036 s** fresh to **1.247 s** repeat (**49.73×** speedup; **87.53×** inside the engine alone, **61.366 s** to **0.701 s**), preserving identical bitstreams, timing and verification digests. See [`results/build-performance/log.md`](../results/build-performance/log.md).
- **Linux / WSL Python CLI:** Across five Lattice benchmarks (`crc8_hx1k`, `acc8_hx1k`, `acc8_xo2`, `acc8_lifcl`, `acc8_ecp5`), fresh verified builds with the updated Python CLI took **6.54–19.06 s** and cached repeats took **0.20–0.59 s** (**23.8×–80.4×** faster than the updated CLI's own fresh builds, and **116×–243×** faster than the previous Icarus-only CLI on the four designs with a previous timing verdict; `acc8_xo2` lacked a previous timing verdict). See [Linux and WSL in the benchmark log](../results/build-performance/log.md#linux-and-wsl).
- **Xilinx 7-series delay tables:** Precomputing placement delay tables with `python scripts/build_series7_delays.py` reduced Fast build elapsed time by **15.52%** across 16 cases with identical output payloads ([delay table report](../results/series7/delays/README.md)).

## Optimization objectives

Set **Files → Build settings → Objective** in Studio, `OBJECTIVE=` in `design.cfg`, or `--objective` in the native CLI. Objectives control logic mapping and packing tradeoffs; **Effort** and **Seeds** control the place-and-route trial budget independently.

| Family | Available objectives (`--objective`) | Summary |
|---|---|---|
| **ECP5** | `performance` (default), `balanced`, `automatic`, `minimum-area` | `performance` runs one standard mapping; `balanced` adds 5-input LUT mapping; `automatic` adds a no-wide-LUT mapping; `minimum-area` adds 4-input LUT mapping. Picks the smallest packed `TRELLIS_COMB` candidate that meets timing. In [ECP5 objective trials](../results/build-performance/README.md#ecp5-objective-check), `minimum-area` cut `acc8_ecp5` from 1,069 to 959 `TRELLIS_COMB` while raising Fmax from 163.29 to 177.27 MHz. |
| **Xilinx 7-series** (Artix-7, Spartan-7, Kintex-7, Zynq-7000 PL) | `performance` (default), `fast-build`, `balanced`, `automatic`, `minimum-area` | `fast-build` uses a shorter ABC9 pass, LUT pairing and size-aware placement for fast iteration. `balanced` / `automatic` / `minimum-area` test up to four synthesis mappings plus dual-output LUTs, shared XOR, shared clock enables and DSP48E1 product pairing, selecting the fewest physical `LUT_SITES` that meet timing. See [Choose an Artix-7 objective](guide/build.md#choose-an-artix-7-objective). |
| **Gowin** | `performance` (default), `minimum-area`, `fast-build` | `minimum-area` maps to LUT4 with full ABC9 area recovery and pairs registers next to arithmetic cells. `fast-build` keeps LUT4 + register pairing, skips `&mfs` and can use shared-XOR parity rewrites and Router2 with automatic Router1 fallback. Requires the [optional Gowin area router](guide/setup.md#gowin-with-oss-cad-suite). See [Choose a Gowin objective](guide/build.md#choose-a-gowin-objective). |

Other families (iCE40, MachXO2/3/3D, Nexus, GateMate, Cyclone V) use the standard mapping flow; tune them with **Effort**, **Seeds** and target frequency.

## Effort presets and multi-seed search

Each seed starts an independent placement and routing trial from the same synthesized netlist. Leaving **Seeds** on **Automatic** selects the trial budget from **Effort**:

| Preset | CLI `--effort` | iCE40 trials | ECP5, MachXO and Nexus trials | When to use |
|---|---|---:|---:|---|
| **Fast** | `fast` | 4 | 2 | Fast edit-and-build iteration |
| **Normal** | `default` | 8 | 4 | Balanced default and comparisons |
| **High** | `high` | 16 | 8 | Tight timing or placement-sensitive designs |

- **Parallelism and overlap:** Synthesis runs once and is shared across all seeds. Routing workers are bounded automatically to available CPU cores and memory; bitstream packing, post-route simulation and formal equivalence checks overlap once a winning route is selected.
- **Seed diversity on iCE40:** Short manual runs (`< 4` seeds) use standard placement settings only. With four or more seeds, logic-only designs keep standard placement on the first two trials of each group of four and alternate criticality exponents 3 and 4 on the remaining two (with visit-factor limiting on the first eight trials); designs with `SB_MAC16` DSP blocks keep two standard trials and run selective/broader LUT-cascade profiles (`0.7` and `0.6`); and `SB_CARRY` / Ultra-family carry designs use dedicated LUT-cascade, timing-weight, criticality-exponent and visit-factor profiles across trials 2–8 (keeping seed 1 at default settings). Each successful iCE40 route is timed with `icetime`.
- **Expanding a search without starting over:** In **Reports**, click **Try Normal** or **Try High** (with **Seeds** on **Automatic**) to run additional seeds while reusing matching trials from an already-verified Verilog/SystemVerilog build. Setting an explicit seed count overrides the effort preset.

## Build caching and reuse

LogicRook tracks exact source, constraint, configuration and toolchain fingerprints so unchanged work is skipped safely while edits never serve stale results:

| Reuse level | Report label / `flow.json` flag | What runs |
|---|---|---|
| **Full verified restore** | **Restored verified build** (`"reused": true`) | Restores verified routes, bitstream, timing report and verification digests without launching tools. |
| **Synthesis reuse** | **Reused synthesis** (`"synthesis_reused": true`) | Keeps `synth.json` and reruns place-and-route, packing, timing and verification (e.g. after changing target frequency, seed count or eligible pin assignments). |
| **Implementation reuse** | `"implementation_reused": true` | Reruns synthesis after a Verilog/SystemVerilog edit; if `synth.json` and constraints match byte for byte, reuses routes, bitstream and formal proof while recompiling and rerunning RTL simulation. |

Press **Ctrl+Shift+B**, hold **Shift** while clicking **Build**, or pass `--rebuild` on the CLI to force a fresh run of all requested stages. Set `FPGAFLOW_NO_CACHE=1` to disable cache lookup and storage completely.

## When a previous native build is eligible

- The engine checks the staged source and header contents, constraints, configuration, target,
  effort, seed count and build options. It checks installed tools and chip data by path, size and
  modification time. Rebuild explicitly if files were replaced while preserving this metadata.
- The previous run must have met timing, passed simulation and formal checks, and completed all seeds
  successfully. Before restoring, the engine verifies the saved report and the hash of each copied file.
  Missing or changed files invalidate that entry. The engine declines reuse for known dynamic file reads,
  external include paths and builds with disabled checks.
- A smaller seed budget can reuse a verified result when every requested seed ran with the same
  placement and routing settings and the original winner is still included. Clock target, constraints,
  tools and all other build inputs must match. The new report lists only the requested seeds. An
  explicit count equal to the automatic count uses the same cache entry.
- When expanding a verified Verilog or SystemVerilog build, the engine can keep previous seed scores
  if the original winner remains eligible. It checks the build identity, generated pin file, resource
  class, timer and individual placement options. It reruns changed profiles and tries the extra seeds.
  A new winner goes through packing, simulation and formal verification. If the old route still wins,
  its files must pass checksum verification. Missing timing or a failed restore triggers a retry of
  the omitted seeds. The `reused_seeds` array in `flow.json` lists the retained trial numbers and
  `verification_reused` indicates that the winner's checks were restored during an expansion.
- Changing the clock target in `design.cfg` or on the command line can reuse synthesis. A changed
  constraint file can also reuse synthesis if all source inputs to Yosys are Verilog or SystemVerilog
  and none has an include, macro, string or system task that could read the file. The engine still
  fingerprints the constraints for routing. A new clock target or pin assignment requires fresh
  placement, routing, packing, timing and verification. These builds have `"synthesis_reused": true`
  and `"reused": false` in `flow.json`. Changes to effort or seed count can also use this path.
- A Verilog or SystemVerilog edit triggers new synthesis. If the resulting `synth.json` and the
  generated constraint file each match a prior verified build byte for byte, the native engine can
  restore the routes, bitstream, timing report, gate model and formal proof. Device, package, source
  order, other staged inputs, tool installation, clock target, effort and seed count must match.
  The proof compares two unchanged netlists. The engine recompiles and runs the RTL comparison
  with the edited sources because they can behave differently in simulation. These runs set
  `implementation_reused` to true and leave `reused`, `synthesis_reused` and `verification_reused`
  false. A simulation failure still fails the build and prevents a new receipt. The next unchanged
  repeat of a successful build can use the complete verified result.
- The normal cleanup policy retains up to 20 native build directories under `fpgaflow_runs` in the
  system temporary directory. On Linux and macOS the name ends in the user number. Clearing these
  directories removes the saved results. A restore copies independent files so an edit to a restored
  artifact cannot modify its source.
- Choose **Rebuild all stages** in Studio or pass `--rebuild` to refresh a result. Set
  `FPGAFLOW_NO_CACHE=1` to disable both lookup and saving. Use this for build inputs outside the staged
  project or environment-dependent tools the engine cannot track.

### Build reuse in the Linux/WSL Python CLI

`bin/fpgaflow` stores a digest receipt in `.fpgaflow-verified` and reuses a verified build in place when the project, constraints, options, environment and tool metadata match. Projects with external includes, dynamic file reads, custom testbenches or disabled checks are excluded from full reuse. Use `--rebuild` to force requested stages, `FPGAFLOW_NO_CACHE=1` to bypass both verified reuse and the synthesis cache, or `FPGAFLOW_SERIAL_CHECKS=1` to disable parallel simulation and formal checks on memory-constrained hosts.

## How to benchmark builds

For repeatable comparisons, record the device, package, toolchain versions, HDL revision, target clock, verification flags, objective, effort, seed count and whether caching was disabled (`--rebuild` or `FPGAFLOW_NO_CACHE=1`).

**Compare two native CLIs across all installed families (fresh single-seed builds):**

```powershell
py -3 scripts/benchmark_build.py path/to/before.exe --compare path/to/after.exe --rounds 5 --out trials.csv
```

**Measure fresh vs. cached repeat builds and verify bitstreams, netlists or profiles:**

```powershell
cargo build --locked --release --manifest-path gui/Cargo.toml --bins
python -B scripts/benchmark_native.py gui/target/release/fpgaflow.exe
```

Useful `benchmark_native.py` flags:

- `--baseline PATH` — time and check against an older native executable.
- `--compare-netlists` — require matching seed results, device configurations and post-route netlists.
- `--compare-gates` — replay both gate models on the same stimulus with four-state bitwise comparison.
- `--compare-profiles` — validate placement/routing profile changes while ensuring Fmax matches or improves.
- `--retune` — compare synthesis reuse at 90% of the target clock against a forced full build.

**Benchmark the Linux/WSL Python CLI:**

```sh
python3 scripts/benchmark_linux.py --output /var/tmp/flow-report
```

Add `--compare-icarus` to cross-check every compiled gate replay against full Icarus simulation.

**Benchmark Studio UI waveform redraws:**

```powershell
cargo run --release --locked --manifest-path gui/Cargo.toml --example benchmark_waveform -- --redraw
```

## Detailed benchmark reports and engineering log

- [`results/build-performance/log.md`](../results/build-performance/log.md) — complete chronological engineering benchmark log (Studio UI, Yosys passes, nextpnr placement/routing patches, ABC9, simulation/formal checks and caching experiments)
- [`results/build-performance/README.md`](../results/build-performance/README.md) — eight-family Windows release build times, stage breakdown and ECP5 objective check (`trials.csv`, `release.csv`, `objectives.csv`)
- [`results/series7/profiles/README.md`](../results/series7/profiles/README.md) & [`results/series7/large/README.md`](../results/series7/large/README.md) — Xilinx 7-series objective, delay-table and large-design benchmarks
- [`results/gowin/README.md`](../results/gowin/README.md) — Gowin fast-build, area, parity and multiplier benchmarks
- [`results/artix7/README.md`](../results/artix7/README.md) — Artix-7 router and placement benchmarks
- [`results/clocked/README.md`](../results/clocked/README.md) — native clocked simulation and transition proof measurements
