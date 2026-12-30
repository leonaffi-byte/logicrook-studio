# Build performance

> Chronological engineering benchmark log for LogicRook Studio and the native/Python build engines. For the user-facing overview of build speed, optimization objectives and build caching, see [docs/performance.md](../../docs/performance.md). For the structured eight-family Windows release comparison, see [README.md](README.md).

Studio and the native `fpgaflow` CLI share the Rust build engine. A **fresh build** runs all requested
tools. An **unchanged repeat** can restore a previous verified result, with the bitstream, post-route
netlist, logs and report in a new run directory. The report identifies a restore with `"reused": true`.
Seed timings and verification details describe the original run. The elapsed time describes the current run.

## Timing and Netlist in Studio on Windows

The Timing tab reads the placement log and optional `timing.txt`. When icetime
provided the build's final frequency and the file matches that frequency, the
summary uses its path delay and logic depth. Expand **icetime report** for the
raw path. Changing the nextpnr path selection leaves the sign-off result intact.
Studio loads the larger design JSON on first opening **Netlist**. For a flat
design the summary reader skips routing strings and cell connections. Hierarchical
designs and other file layouts retain the general JSON reader.

An optimized Windows test used the same saved outputs from 16 designs across
iCE40, ECP5, MachXO2 and Nexus. It alternated three loading modes on new
analysis views, discarded the first round, then summed the per-design medians
of 11 rounds. These are warm file and parsing times, excluding rendering and
building the design.

| Data loaded | Total across 16 designs | Speedup |
|---|---:|---:|
| Timing and full JSON reader | 126.29 ms | 1× |
| Timing only | 6.58 ms | 19.2× |
| Timing and new Netlist summary | 56.84 ms | 2.2× |

All three modes used the same timing parser. After opening Netlist the summaries
matched on every routed design, including top module, port order and widths,
cell types, resource counts and visible nets.

## Editor navigation and completion on Windows

The editor builds the Outline on demand. Each entry identifies the name's
character range, including on lines containing several ports. Clicking one
selects that name and scrolls it into view. Moving to another declaration
reveals the corresponding row once, leaving manual scrolling available.
Line jumps reuse the active document's line table after an exact text check.

Autocomplete indexes the names in each open tab in blocks of approximately
8 KiB ending at line breaks. An edit reuses blocks that still match on either
side. A prefix lookup narrows the search before collecting and sorting
matches. Built-in snippets and keywords keep priority. The popup shows up
to 24 choices, with case-sensitive names in their original lexical order.

A Windows test compiled both editor implementations with Rust optimization
level 3. It opened three synthetic Verilog tabs with 10,000 wire declarations
each. It jumped near the end of the third tab, looked up `lane_1_099`, then
appended a digit and refreshed suggestions again. The test checked the
result count and an expected name at each step. Each of five alternating
runs discarded two warm-up rounds and took the median of 21 more. The table
shows the median across runs. It excludes initial indexing, text layout,
painting and display latency.

| Operation | Before (µs) | After (µs) | Speedup |
|---|---:|---:|---:|
| Jump to line | 130.1 | 4.8 | 27.1× |
| Refresh after removing the last digit | 10,169.3 | 33.6 | 302.7× |
| Refresh after typing a digit | 10,370.0 | 30.6 | 338.9× |

To measure these operations on the current editor, run

```powershell
cargo test --release --locked --manifest-path gui/Cargo.toml --lib large_buffer_navigation_cost -- --nocapture
```

## Find and replace on Windows

**Ctrl+H** uses the same literal matches as **Ctrl+F**. The editor keeps
each match's starting byte and character offsets and uses the document
line table for navigation. Replace All builds a new string in source order,
records the original for Undo and refreshes the matches. This avoids moving
the remaining text once per edit. It also removes the old 100,000-match
limit. A separate test replaced 100,002 matches with non-ASCII text,
verified the complete result and recovered the original from Undo.

The timing test used 30,000 copies of `assign data = data_in & en;`.
It replaced the whole word `data` with `bus_data` and checked that
`data_in` stayed intact. The editor implementations were compiled with
Rust optimization level 3. The table shows the median of seven paired runs
after one warm-up pair, alternating execution order. Replacement includes
updating the document and search results. The updated implementation also
records an undo point. These times exclude text layout and painting.

| Operation | Before (ms) | After (ms) | Speedup |
|---|---:|---:|---:|
| Find 30,000 whole words | 2.319 | 0.729 | 3.2× |
| Replace all 30,000 matches | 163.082 | 1.684 | 96.9× |

Run the current test with

```powershell
cargo test --release --locked --manifest-path gui/Cargo.toml --lib bulk_replace_cost -- --nocapture
```

### Find in project

**Ctrl+Shift+F** takes a snapshot of the open tabs, including unsaved text,
when a nonempty search starts. A background worker reads the other project
files and caches lowercase text on demand. New queries supersede older ones.
The dialog lists one entry per matching line. It highlights and opens
the first occurrence on each line, checking the original line before
selecting the text. Refresh reloads the file list and rebuilds the snapshot.
Closing the dialog releases the snapshot and stops the worker. Memory use
grows with project text, its lowercase copy and the line and match indexes.

The comparison used three open Verilog tabs with 30,000 generated assignments
each, on the same Windows machine. No disk reads were necessary. Each round
started a new search session for `lane_`, narrowed the query to
`lane_1_2999`, then searched for `payload`. The previous version returned
at most 500 rows. Times are medians over seven alternating pairs after two
warm-up pairs. The dispatch column measures time on the UI thread until
the request was sent. The final column includes the worker and waiting for
its response. Both exclude display and rendering.

| Query | Rows before / after | Previous synchronous (ms) | Dispatch (ms) | Total after (ms) |
|---|---:|---:|---:|---:|
| First query, all lines | 500 / 90,000 | 25.139 | 0.734 | 5.201 |
| Narrow query | 10 / 10 | 3.302 | 0.067 | 2.729 |
| New query, all lines | 500 / 90,000 | 24.573 | 0.005 | 3.325 |

A separate 1100 × 700 egui frame test with the final query measured
7.963 ms before and 0.263 ms after. This is the median of 11 redraws
after four warm-ups, using optimized application code with the same
debug-profile GUI libraries in both versions. It covers CPU layout and
drawing commands, excluding GPU rendering. The dialog now lays out just
the visible rows. A keyboard test goes directly from the first to the
5,000th line and opens the selected match in the correct unsaved tab.

## Studio file lists on Windows

Studio groups the project files on a scan. The project pane lays out only the
visible rows. Switching editor tabs reveals the active file once. Quick Open
updates the results when the query, project files or running jobs change. A
job finishing can add commands above a selection, so Quick Open tracks the
selected title and category across updates.

These measurements cover CPU time for a steady egui redraw on the Windows
workstation. They exclude directory scanning, opening the dialog, changing
the query, graphics rendering and display latency. The test uses synthetic
SystemVerilog paths, an empty Quick Open query, a 250 × 710 project pane
and a 1440 × 900 screen for Quick Open. Each release build ran five times,
alternating the order. The table shows the median of the five runs. Each
run discarded five warm-up frames and took the median of the next 31.

| Files | Project pane before (µs) | After (µs) | Quick Open before (µs) | After (µs) |
|---:|---:|---:|---:|---:|
| 8 | 31 | 26 | 42 | 23 |
| 1,000 | 1,345 | 29 | 885 | 22 |
| 5,000 | 7,086 | 29 | 4,851 | 21 |

At 5,000 files these two operations improved by 244× and 231× respectively.
The project pane emitted 60 drawing shapes instead of 10,035. Quick Open
emitted 54 instead of 15,102. The test checks the amount of drawing work
independently of the machine's speed. To time the current version, run

```powershell
cargo test --release --locked --manifest-path gui/Cargo.toml --bin fpgaflow-studio project_list_redraw_cost -- --nocapture
```

### Typing in Quick open

The file explorer prepares each display name, lowercase search key and icon
when it scans the project. Quick open reuses them as the query changes.
The measurements below cover filtering the list and preparing the matches
for display. They exclude the initial scan, rendering and keyboard latency.
Each cell gives the median of 41 calls with 5,000 SystemVerilog filenames.

| Query | File matches | Before (µs) | After (µs) |
| --- | ---: | ---: | ---: |
| Empty | 5,000 | 5,632.1 | 51.5 |
| `block` | 5,000 | 6,020.8 | 81.5 |
| `SV 049` | 115 | 5,856.4 | 47.5 |
| `04999` | 1 | 5,807.7 | 222.3 |

Run the filter benchmark separately from the redraw benchmark.

```powershell
cargo test --release --locked --manifest-path gui/Cargo.toml --bin fpgaflow-studio quick_open_filter_cost -- --ignored --nocapture
```

## Studio chip view on Windows

The chip canvas uses the placement map to visit the visible rectangle when
zoomed in. It keeps scanning occupied tiles for sparse designs and at lower
magnification. With no active search, overview rectangles use one paint-list
lock. The inspector indexes I/O cells at load time. It lays out the pins
visible in the scrolling inspector and no longer cuts off the list at 200.

These measurements compare the old and new implementations in one optimized
Windows process. They measure CPU layout and drawing commands only. They
exclude parsing, tessellation, GPU presentation, and the rest of Studio. Both
versions used the same egui release libraries. Each of five runs alternated
execution order for seven pairs after a warm-up pair. Each measurement used
the median of 31 frames after five warm-ups. The table shows the median across
runs for each version.

| Synthetic case | Before (µs) | After (µs) | Speedup |
|---|---:|---:|---:|
| Inspector, 883 cells and 37 I/O pins | 28.0 | 21.8 | 1.28× |
| Inspector, 100,000 cells and 400 I/O pins | 253.5 | 21.7 | 11.68× |
| Full device, 1× zoom | 2,128.0 | 1,858.5 | 1.15× |
| 16× zoom, coordinates off | 314.8 | 29.9 | 10.53× |
| 16× zoom, coordinates on | 690.1 | 51.6 | 13.37× |
| 64× zoom, coordinates off | 294.1 | 8.3 | 35.43× |
| 64× zoom, coordinates on | 641.8 | 7.5 | 85.57× |

The inspector used a 300 × 700 viewport at the top of the list. The device
test used a 920 × 680 viewport on a 200 × 160 grid with 26,000 occupied
tiles and no routing lines. Both versions emitted identical counts of shapes
and labels in every canvas case. The full-device view has no room for
coordinate labels. Additional work such as drawing nets can reduce the
relative gain. These numbers do not measure FPGA compilation.

The chip planner tests exercise both Y-axis orientations, a fully off-screen
device, keyboard search, and scrolling to pin 400.

```powershell
cargo test --locked --manifest-path gui/Cargo.toml --lib chip_planner::tests
```

## Studio editor tabs on Windows

Use **Ctrl+Tab** and **Ctrl+Shift+Tab** to move between files, or the arrow
at the end of the tab strip to pick a file. A change to the selection or
layout reveals the active tab once. The strip reserves space for groups
of offscreen tabs and draws the visible ones. It groups errors by path
before matching file names, so opening more tabs no longer multiplies
the cost of scanning the diagnostic list.

The table measures CPU time for the tab strip alone, including the egui
frame and excluding GPU presentation. Both Windows builds used the same
optimized dependencies, Rust optimization level 3 and full LTO. Each
result is the median of eight process medians, alternating the order of
the two builds. Each process discarded 10 warm-up frames, then timed
31 redraws in a 720 × 440 window. Diagnostics cycle through the files
with two errors per warning.

| Tabs | Diagnostics | Before (µs) | After (µs) | Speedup |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 0 | 9.90 | 9.70 | 1.02× |
| 8 | 200 | 63.95 | 13.25 | 4.83× |
| 48 | 1,000 | 1,546.85 | 24.95 | 62.0× |
| 128 | 3,000 | 11,816.60 | 55.10 | 214.5× |

To measure the current strip, run

```sh
cargo test --release --locked --manifest-path gui/Cargo.toml --lib tab_strip_redraw_cost -- --ignored --nocapture
```

## Studio waveform redraws on Windows

The waveform canvas keeps row positions and determines which signals intersect the viewport.
It rebuilds this list when the row order, height, analog display or trace changes. The default
selection skips repeated aliases with the same wave identifier, name, width and range. Manually
selected aliases remain available and the viewer qualifies duplicate names with their scope.

The benchmark draws a 1440 × 900 window of one-bit signals while moving cursor A, with the
signal browser closed. Times cover egui layout and drawing commands. They exclude parsing,
initial layout, GPU rendering and display latency. Each release binary ran seven times in
alternating order. These are medians of the seven runs, each using 31 frames after five warm-up
frames. The 100,000-signal redraw improved by 4.8×. The 32-signal result changed by under 1%.

| Selected signals | Previous redraw (µs) | Updated redraw (µs) |
|---:|---:|---:|
| 32 | 59.6 | 60.1 |
| 1,000 | 62.7 | 59.6 |
| 10,000 | 86.9 | 61.2 |
| 100,000 | 391.4 | 81.6 |

```powershell
cargo run --release --locked --manifest-path gui/Cargo.toml --example benchmark_waveform -- --redraw
```

## Reproduce the native measurements

From the repository root with a native backend and all four device databases installed, run

```powershell
cargo build --locked --release --manifest-path gui/Cargo.toml --bins
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe
```

Use `--baseline PATH` to also time an older native executable and `--output DIRECTORY` to name a new
results directory. Each project gets a private temporary directory. The script times the CLI from
process launch through copying the results. It forces a fresh build, then measures three repeats and
records the median. It checks the bitstream against its SHA-256 digest on disk, requires a verified
verdict, and compares timing, seed reports, device, utilization and verification results on every repeat.
The CLI summary divides the sum of fresh times by the sum of median repeat times.
When every report has `elapsed_s`, a separate Engine line uses the same calculation for the
build engine alone. The JSON lines include `engine_fresh_s`, `engine_repeat_s` and
`engine_median_repeat_s` in that case. See `results.jsonl` and the per-run `build.log` and
`flow.json` files in the results directory.

For changes to the native netlist export, use `--baseline PATH --compare-netlists`
with two builds of the same design and toolchain. The script requires matching
seed results, device configurations and post-route connections for every seed.
It checks the generated simulation sources and the exact known, unknown and
mismatch counts from each primary and supplemental simulation. It compares generated constraint files by filename and contents
across build directories and records synthesis and route JSON sizes and omitted
black boxes in `results.jsonl`. The comparison allows consistent renumbering of wires.

When testing a change to simulation, use `--baseline PATH --compare-gates` with two native
versions that generate the same bitstream, test stimuli and primitive libraries. The script
removes the known-bus shortcut from the generated testbenches and requires the remaining
bitwise comparison loops to match. It connects both gate models to one stimulus generator and compares every
output bit with Verilog case inequality. The comparison includes reset and warm-up cycles
and distinguishes unknown (X) and floating (Z) outputs. It also repeats any supplemental
stable-configuration run. Inspect `gate-comparison/` for the testbench and logs.

For a placement or routing settings change, use `--baseline PATH --compare-profiles`.
Both builds must pass formal checks, simulation and timing with the same trial
count, device, utilization, synthesis files, constraints and simulation stimulus.
The winning clock must match or improve. The script compares the two winning
gate models using the same four-state replay as `--compare-gates`. For each
unchanged trial it also checks the clock, routed JSON and configuration. See
`changed_profiles` for the affected seeds and `gate_bits_compared` for the
number of simulated output bits. The other comparison modes retain their
stricter requirements for identical routes.

```powershell
python -B scripts/benchmark_native.py gui/target/release/fpgaflow.exe crc8_ecp5 uart_ecp5 --baseline path/to/previous/fpgaflow.exe --compare-profiles --require-compact-json --same-output --repeats 2
```

Pass `--retune` on eligible projects to change the requested clock to 90% of the original target.
The script compares a run that reuses synthesis with a forced full build at that same frequency.
Their bitstreams, device, timing, individual seed results, resource counts and check results must
agree. To exercise the extra RAM and CRC designs, run

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe ebrw_xo2 acc8_hx1k --retune
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe crc8_xo2 crc8_ecp5 crc8_lifcl
```

## Native measurements on Windows before the iCE40 update

Windows x64, Intel Core i7-14700, release binaries, bundled toolchain. These are wall-clock
measurements on one workstation with variable background load. Each fresh time is one run. Repeats
are medians of three separate CLI invocations. Each speedup is the **previous fresh build time**
divided by the new fresh or repeat time.

| Design | Previous (s) | Fresh (s) | Repeat (s) | Fresh speedup | Repeat speedup | New Fmax (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| `acc8_hx1k` | 100.45 | 5.111 | 0.365 | 19.7× | 275× | 154.43 |
| `crc8_hx1k` | 29.27 | 5.065 | 0.323 | 5.8× | 91× | 199.34 |
| `acc8_lifcl` | 65.62 | 8.801 | 0.411 | 7.5× | 160× | 315.16 |
| `acc8_xo2` | 91.81 | 6.062 | 0.371 | 15.1× | 247× | 130.65 |
| `acc8_ecp5` | 399.69¹ | 7.287 | 0.356 | — | — | 169.69 |
| `uart_xo2` | — | 6.605 | 0.347 | — | — | 122.73 |
| `fir_ecp5` | — | 8.775 | 0.336 | — | — | 135.94 |
| `crc8_xo2` | — | 5.329 | 0.305 | — | — | 168.63 |
| `crc8_ecp5` | — | 6.365 | 0.302 | — | — | 230.52 |
| `crc8_lifcl` | — | 9.312 | 0.407 | — | — | 459.56 |
| `ebrw_xo2` | — | 18.541 | 0.266 | — | — | 115.29 |

¹ The previous ECP5 accumulator run ended with inconclusive verification. Dashes indicate designs
without a comparable verified baseline. All 11 current builds and all 33 repeats verified. The iCE40
examples use eight seeds each. The other examples use four each. The earlier MachXO accumulator
binary was timed again after refreshing the local chip database so both versions could complete.

Compared with the engine immediately before the routing and verification changes, six of ten
previously verified designs improved their reported clock frequency. Four retained the same
bitstream. Resource counts stayed the same across those ten designs. These are static timing
estimates. The UART randomized test reported 57% unknown RTL samples. The second test with
stable configuration compared all 15,792 samples after warm-up.

| Design | Prior Fmax (MHz) | New Fmax (MHz) |
|---|---:|---:|
| `acc8_xo2` | 125.09 | 130.65 |
| `acc8_lifcl` | 305.81 | 315.16 |
| `crc8_xo2` | 163.69 | 168.63 |
| `crc8_ecp5` | 221.39 | 230.52 |
| `crc8_lifcl` | 458.51 | 459.56 |
| `fir_ecp5` | 134.44 | 135.94 |

Across the routing and verification changes, the ECP5 FIR build fell from 19.671 to 8.775 seconds.
A paired comparison used the same routing settings in both versions to measure the latest
simulation and proof changes. All 11 fresh builds finished faster, with a median speedup of 1.15×.
The iCE40 accumulator took 5.943 seconds before the verification changes and 5.111 seconds after.
Background activity, including compilation of Studio, varied during these measurements.

The paired builds had identical bitstreams, clock estimates, resource counts and formal results.
The gate comparison covered 338,000 output bits across all 11 designs, including both UART
stimuli, with no differences. Its execution time is excluded from the build measurements.

In a separate clock-change test, reusing synthesis for `ebrw_xo2` took 2.180 seconds against
17.944 seconds for a forced build at 45 MHz (8.23×). For `acc8_hx1k` at 90 MHz it made
little difference (5.832 against 5.843 seconds). Both pairs produced identical bitstreams, seed
results and check outcomes. These tests preceded the Windows configuration export fix.

The earlier Windows RAM simulation misinterpreted the 18-bit write port and reported 9,041
bit differences. The corrected model compared 17,766 known bits with zero differences on the
same circuit. The native SAT check matched 82 registers and seven RAM blocks. The Windows
Trellis export now uses LF line endings so a Linux packer can reproduce the bitstream header.
The Linux check of this exported image passed both 20,001-cycle simulations, with and without
periodic reset pulses, and the independent equivalence check against the decoded bitstream.
The same equivalence check passed on the native MachXO accumulator, CRC and UART exports.

A separate synthetic VCD with 750,000 changes in 14,140,567 bytes took 154 ms to parse before and
40 ms after the changes. SHA-256 over the same bytes went from 43 ms to 6 ms. Both figures are
medians of five in-memory runs. These measurements exclude file loading, rendering and tool startup.
Run the same workload with
`cargo run --locked --release --manifest-path gui/Cargo.toml --example benchmark_waveform`.

## Native synthesis exports on Windows

The native engine omits unused black-box library modules from its synthesis
exports. It preserves the top module and every instantiated module. It also exports just the normalized modules consumed by
the transition check. Routing options, verification inputs and proof criteria stay
the same. Signal IDs in the post-route JSON are local to each export and may change.

On the Windows workstation, one pair of forced builds for each of 16 designs took
74.66 seconds in total with the previous CLI and 72.64 seconds with the smaller
exports. The order alternated by design. Aggregate `synth.json` size fell from
31,574,551 to 15,279,339 bytes. Aggregate `synth_formal.json` size fell from
19,653,585 to 9,045,595 bytes. Two designs were slower in this single trial.
The size reduction is repeatable. The 2.7% elapsed-time reduction is sensitive
to machine load.

The comparison checked every retained module and confirmed the removed modules
were unused black boxes. The post-route comparison allowed a consistent renumbering
of wire IDs across ports, net names and cell connections. All 88 seed configurations,
16 bitstreams, generated testbenches and simulation models matched byte for byte.
Timing, utilization, simulation and formal verdicts matched. The workload included
the accumulator and CRC examples for all four families, both FIR and UART examples,
the three `hip_mac` examples and `ebrw_xo2`.

## Yosys 0.70 netlist passes on Windows

Patches 0007–0010 apply to both pinned Yosys 0.70 builds. On Windows,
`--perffile` now reports elapsed time from a monotonic clock, including
time waiting for subprocesses. Previously the Windows timer returned zero
and even long passes were recorded as one nanosecond. Other platforms keep
their existing CPU time measurements.

The JSON reader consumes the input through its stream buffer and retains
key order for port lists. Flattening maps individual bits directly and
only builds the extra driver information when handling bidirectional
connections. Expression simplification reuses graph indices when looking
up drivers. The patches preserve source line numbers where Yosys includes
them in generated identifiers.

For an isolated comparison, six previously routed designs were each run
six times per compiler in alternating order. The baseline included only
the timer fix. Values below sum the per-design medians in milliseconds.
Both Verilog models were byte-identical in every pair.

| Operation | Baseline (ms) | Updated (ms) | Time saved |
| --- | ---: | ---: | ---: |
| Read JSON | 122.8 | 91.1 | 25.8% |
| Flatten hierarchy | 514.3 | 357.6 | 30.5% |
| Simplify expressions | 491.2 | 403.0 | 18.0% |
| Generate both Verilog models, including startup and I/O | 3,303.8 | 2,979.4 | 9.8% |

The six inputs were `acc8_ecp5`, `acc8_hx1k`, `acc8_lifcl`, `fir_up5k`,
`uart_ecp5` and `crc8_ecp5`. The three individual passes are part of the
last row. To check the compiler changes independently, run
`python tests/yosys/compare_passes.py ORIGINAL CANDIDATE` with the paths
to the previous and updated executables. This compares generated netlists,
port order, hierarchy, bidirectional connections, aliases, driver conflict
warnings and error handling.
The adjacent `compare_json.py` and `compare_ram_init.py` take the same arguments.

In separate paired Normal builds of 28 designs, the interval from writing
the routed JSON to finishing Verilog generation fell from 13.598 to 12.588
seconds in total. It improved for 24 designs. The full CLI runs took
108.518 and 108.333 seconds respectively. Seventeen projects finished
sooner and eleven took longer. One pair per design is too little evidence
to conclude that fresh builds got faster overall. All 136 seed configurations,
winning bitstreams, timing results, simulation checks and formal verdicts
matched. Two additional designs that missed their clock targets still
failed and did not receive verified build receipts.

A separate run using the installed CLI and 16 projects took 93.20 seconds
for fresh builds and 1.82 seconds for unchanged builds in the same output
directories (sum of three-run medians for repeats). Reuse was 51.1× faster
in aggregate in that run. Nine of the sixteen projects reached 50×.
This comparison measures the advantage of verified reuse over rebuilding
from scratch. It does not measure the speedup from the four Yosys patches.

### Removing unused cells and wires on Windows

[Yosys patch 0011](../../patches/yosys/0011-reduce-cleanup-work.patch)
also applies to both pinned 0.70 builds. It creates the extra wire map
for driver warnings only when there is a conflict. It shares the set of cell connections used to decide which
signals survive cleanup. Module ports, kept signals and public aliases
retain their separate rules. Wires without an initial value avoid a
temporary vector of unknown bits.

The comparison used Yosys 0.70 through patch 0010 as the baseline and
changed only the two cleanup source files. Both builds used the same
allocator. The 16 designs were `acc8` and `crc8` on hx1k, ecp5, lifcl and
xo2, plus `ebrw_xo2`, `fir_ecp5`, `fir_up5k`, `hip_mac_u4k`,
`hip_mac_up3k`, `hip_mac_up5k`, `uart_ecp5` and `uart_xo2`.

The isolated test loaded the saved routed netlist and simulation library
as in `post_route_model_script`. After `proc; flatten -noscopeinfo;
opt_expr; opt_merge; opt_dff; design -save test`, each invocation ran
`design -load test; opt_clean; clean -purge` six times. Each pair of
executables ran twice per project, reversing order the second time.
The table sums per-project means from `--perffile`. It excludes design
loading, tool startup and export. The two Verilog exports after the last
iteration matched byte for byte in each pair.

| Pass | Baseline (s) | Updated (s) | Time saved |
| --- | ---: | ---: | ---: |
| `opt_clean` | 3.698 | 3.343 | 9.6% |
| `clean` | 1.166 | 1.015 | 13.0% |
| Combined | 4.864 | 4.357 | 10.4% |

The end-to-end comparison used forced Normal builds with one toolchain
directory and swapped only `fpgaflow-synth.exe`. The first compiler
alternated by project. A second round reversed both the project order
and the first compiler for each project. The 64 builds all passed
simulation, formal checks and timing. All 176 pairs of routing
configurations matched byte for byte. Each project produced the same
bitstream in all four runs. The comparison also checked both Verilog
exports and the routed JSON including the contents of the pin files
referenced by run-specific paths.

| Elapsed time across 16 designs | Baseline (s) | Updated (s) |
| --- | ---: | ---: |
| Fresh builds, first round | 60.776 | 60.462 |
| Fresh builds, reverse round | 60.277 | 60.051 |
| Both rounds | 121.054 | 120.512 |
| Verilog generation within those builds, both rounds | 15.133 | 14.504 |

The interval from writing the routed JSON to completing Verilog
generation fell by 4.2%. Full builds took 0.45% less time in aggregate.
Nine designs finished sooner on average and seven took longer. Two
samples per compiler and design give limited confidence in small timing
differences. In separate runs, `acc8s_u4k` and `crc8_u2k` still missed
timing with identical configurations. Neither received a verified receipt.

## Placement and routing memory on Windows

The common nextpnr patches 0004 and 0005 apply to the pinned 9691ce8c
sources for all four backends. The search stores a compact index by physical
wire and allocates detailed records only for wires reached by the current
search. A queue entry keeps its own path cost and original random tie breaker.
For a placed net with a single sink, the placer calculates both bounds from
the two final locations once per move. General nets still use incremental
bounds. The placement and routing effort, scoring criteria and timing checks
are unchanged.

These measurements precede the carry logic update described below. The table
shows the sum of elapsed times in seconds for forced native builds.
Each design had one pair of runs with the same Windows CLI, device data and
other tools. The order alternated between designs. The only executable that
changed in each pair was that family's nextpnr binary. Twelve designs finished
sooner. The other four, all iCE40, took between 12 and 31 ms longer.

| Family | Designs | Seeds | Previous (s) | Updated (s) |
|---|---:|---:|---:|---:|
| iCE40 | 6 | 48 | 19.03 | 19.00 |
| ECP5 | 4 | 16 | 25.18 | 23.83 |
| MachXO2 | 4 | 16 | 18.55 | 17.87 |
| Nexus | 2 | 8 | 11.38 | 10.53 |
| Total | 16 | 88 | 74.15 | 71.23 |

The total fell by 3.9%. Across all 88 seed logs the sum of Router1 times fell
from 38.97 to 33.70 seconds and the sum of annealing times fell from 47.70
to 43.52 seconds. These phases run in parallel across seeds, so their sums
can exceed the elapsed time. Individual times vary with machine load.

In separate single-process tests on the same synthesis input, Windows peak
working set fell from 501 to 280 MiB on `crc8_lifcl` seed 1 and from 530 to
313 MiB on `acc8_lifcl` seed 3. The `fir_ecp5` seed 1 process went from
234 to 177 MiB. These measurements include device data and placement.

All 88 configurations, synthesized netlists, final bitstreams and simulation
sources matched byte for byte. Post-route JSON matched after substituting the
temporary build path. Every clock result, chosen seed, resource count,
simulation and formal verdict matched. A separate replay matched 48 saved
configurations on six additional iCE40 designs, including earlier timing
misses. Those 48 comparisons covered routing only.

After installing both the routing patches and the carry logic update, a
separate run of 16 fresh builds took 70.34 seconds. The sum of the per-design
medians for three unchanged repeats each was 2.13 seconds, or 33.1× faster
than building from scratch. Individual medians ranged from 97 to 161 ms.
The largest speedup was 57.7× on `fir_ecp5` (8.13 s to 141 ms). Each fresh
build passed timing, simulation and formal checks. All 48 repeats restored
the same bitstreams and verification results as their fresh builds. To
reproduce this workload with the packaged native tools, run

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_ecp5 acc8_hx1k acc8_lifcl acc8_xo2 crc8_ecp5 crc8_hx1k crc8_lifcl crc8_xo2 ebrw_xo2 fir_ecp5 fir_up5k hip_mac_u4k hip_mac_up3k hip_mac_up5k uart_ecp5 uart_xo2
```

For a paired comparison, keep the CLI and toolchain path fixed and substitute
the corresponding nextpnr executable in a separate test installation between
forced runs. Use the `compare_netlists` function from `scripts/benchmark_native.py`
on the two reports while both temporary build directories are still present.

## Analytical placement on Windows

Common patch 0021 indexes the driver and live users of each net once.
Each axis keeps its own matrix columns across successive solves and frees
them before detailed placement. HeAP still refreshes timing weights and
reads the current coordinates and variable indices. The initial solves
use the same 500-cell threading threshold as the refinement passes.

The Windows comparison used the same CLI, synthesis and verification
tools, presets and seed budgets. The benchmark alternated the order of
the old and new executables at a fixed toolchain path. Each fresh build
was followed by three unchanged builds using the same output folder.
The repeat column sums the median wall time per project on the new build.
HeAP and solve are sums of per-seed log times rounded to 0.01 s. Solve
is part of HeAP, and concurrent seeds overlap in wall time.

| Family | Designs | Seeds | Solve before / after (s) | HeAP before / after (s) | Fresh before / after (s) | Repeat (s) |
|---|---:|---:|---:|---:|---:|---:|
| iCE40 | 6 | 48 | 3.45 / 2.65 | 9.28 / 8.29 | 17.095 / 17.199 | 0.467 |
| ECP5 | 4 | 16 | 1.18 / 1.02 | 2.29 / 2.20 | 19.265 / 18.996 | 0.430 |
| MachXO2 | 4 | 16 | 0.94 / 0.89 | 1.60 / 1.60 | 14.413 / 14.598 | 0.371 |
| Nexus | 9 | 36 | 5.15 / 3.92 | 7.93 / 6.78 | 45.445 / 45.346 | 0.824 |
| Total | 23 | 116 | 10.72 / 8.48 | 21.10 / 18.87 | 96.218 / 96.139 | 2.092 |

All 116 configurations and 23 selected bitstreams matched byte for byte.
Every build passed timing, simulation and formal checks. Solver time fell
20.9% and HeAP time fell 10.6%. Total fresh build time changed by less
than 0.1%, with 10 of 23 projects faster. Other stages varied, including
50.86 s versus 52.49 s of summed simulated annealing time. These results
show no meaningful change in end-to-end wall time. Both versions took
2.092 s for the unchanged repeats, about 46× as fast as fresh builds.

The first run stopped at `uart_xo2` when an unchanged build reran the tools
while disk space was low. The table includes the 15 completed comparisons
and a new run of the remaining eight projects after freeing space. Totals
use the displayed per-project times.

```powershell
python tests/nextpnr/compare_routes.py --heap-times --repeats 3 gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin acc8_ecp5 acc8_hx1k acc8_lifcl acc8_xo2 crc8_ecp5 crc8_hx1k crc8_lifcl crc8_xo2 ebrw_xo2 fir_ecp5 fir_up5k hip_mac_u4k hip_mac_up3k hip_mac_up5k uart_ecp5
python tests/nextpnr/compare_routes.py --heap-times --repeats 3 gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin uart_xo2 acc8_lfd2nx crc8_lfd2nx uart_lifcl uart_lfd2nx uart_lifcl17 fir_lifcl fir_lfd2nx
```

## Router1 search time and memory on Windows

The [shared nextpnr patch 0007](../../patches/nextpnr-common/0007-reuse-routing-target-and-bindings.patch)
uses the device's wire and pip bindings to find routes that a net already
owns. This removes one device-sized index and a copy of the net's connections
for each sink. On ECP5 and MachXO2 the router also calculates the destination
coordinates and direct connections once per search. It reads source fanout
once per expanded wire. A new search after a rip-up sees the changed delays.
The priority order, timing model, placement options and seed budgets remain
the same.

A Windows i7-14700 ran one pair of forced Normal builds on each project,
alternating which version ran first. Both used the same CLI and isolated
toolchain path. Only the four Router1 executables changed. The router
columns sum the phase times in the individual seed logs. Seeds run in
parallel, so these times overlap. The full builds include startup and export.

| Family | Projects | Seeds | Router before (s) | Router after (s) | Build before (s) | Build after (s) |
|---|---:|---:|---:|---:|---:|---:|
| ECP5 | 4 | 16 | 12.20 | 8.02 | 23.132 | 21.376 |
| MachXO2 | 4 | 16 | 6.30 | 4.99 | 17.067 | 16.793 |
| Nexus | 2 | 8 | 7.11 | 6.89 | 9.927 | 10.008 |
| iCE40 | 11 | 88 | 22.20 | 20.92 | 37.774 | 37.644 |
| Total | 21 | 128 | 47.81 | 40.82 | 87.901 | 85.820 |

Total Router1 time fell 14.6% and full build time fell 2.4%. Thirteen
projects finished earlier, including `fir_ecp5` by 1.27 s. Eight took
5 to 284 ms longer, with the largest increase on `acc8_lifcl`. The
unchanged annealing stage also varied, taking 49.83 s before and 50.97 s
after across all logs. Results from a single pair include machine load.

The 16 regular projects plus `acc12_hx1k`, `acc8s_u4k`, `crc8_u2k`,
`uart_lp1k` and `acc8_lp4k` produced byte-identical configurations for
every seed and matching selected bitstreams. The comparison also checked
netlists, timing, utilization, simulation models, simulation logs and
formal verdicts. Both versions passed simulation and formal checks on
all 21. The same two missed 100 MHz, `acc8s_u4k` at 59.19 MHz and
`crc8_u2k` at 82.56 MHz. Neither received a verified receipt.

A separate instrumented router checked the new ownership and availability
decisions against the net's connection map and the architecture's wire
query during the search. It compared delay estimates and pip delays with
the original architecture methods. All checks passed on seeds 1 through 4
of `acc8_ecp5`, `fir_ecp5`, `crc8_xo2`, `acc8_lifcl`, `acc8_hx1k`
and `fir_up5k`. All 24 configurations matched the previous release.

To separate the router process from the rest of the build, the same PC
also ran the seed 1 command for each project below three times per
executable, alternating order. Each run used the same synthesis input and
placement settings, wrote the device configuration and omitted the JSON
export. The table gives medians of process wall time and Windows peak
working set. Every run matched the reference configuration byte for byte.

| Project | Before (s) | After (s) | Before (MiB) | After (MiB) |
|---|---:|---:|---:|---:|
| `fir_ecp5` | 3.381 | 2.816 | 176.9 | 172.4 |
| `acc8_lifcl` | 2.090 | 2.033 | 305.2 | 287.5 |
| `acc8_hx1k` | 0.552 | 0.534 | 95.4 | 94.5 |
| `crc8_xo2` | 1.076 | 1.021 | 103.1 | 102.5 |
| `acc8_ecp5` | 1.703 | 1.606 | 195.0 | 190.5 |
| `fir_up5k` | 1.421 | 1.422 | 142.5 | 141.9 |
| `uart_ecp5` | 1.709 | 1.637 | 170.9 | 167.7 |

The sum of the seven medians fell from 11.934 to 11.068 seconds. Peak
memory fell in every case. The largest reduction was 17.7 MiB on
`acc8_lifcl`. For a paired build comparison use the same temporary
toolchain path for both routers, as described
[above](#placement-and-routing-memory-on-windows). Yosys records the
toolchain path in synthesized netlists.

After installing all four binaries, a separate test ran each regular
project once from scratch and three more times unchanged. All 48 restores
matched their fresh builds. Summing the 16 per-project medians gave
1.330 s for the CLI, compared with 65.266 s fresh (49.08×). Six projects
individually reached 50×. The engine alone took 0.816 s compared with
64.572 s fresh (79.15×), and each project reached 50× there. Engine
measurements exclude process startup and report export.

### Reusing routing connections and checking placement moves

The next two shared nextpnr patches work on fresh builds and after source edits.
[Patch 0008](../../patches/nextpnr-common/0008-cache-downhill-connections.patch)
keeps the connections leaving recently visited wires in their original order.
The cache belongs to one router instance. It retains fixed placement restrictions
and delay coefficients. Each search still consults live wire and switch ownership
and uses the current fanout for Trellis delays. The index has 32,768 entries.
After storing 196,608 connections the router finishes the current wire's list
and recycles the storage on the next miss.
[Patch 0009](../../patches/nextpnr-common/0009-check-chain-legality-before-scoring.patch)
checks whether all cells in a proposed chain move can be placed before scoring
their timing and wirelength. Rejected moves still follow the same rollback steps.

The comparison used the same Windows release CLI, toolchain path, design inputs
and Normal effort settings. Each project ran once per version with a forced
rebuild. The order alternated across projects. Placement refinement and Router1
columns sum time in the individual worker logs. Workers run concurrently.
The final columns measure elapsed time including verification and export.

| Family | Projects | Seeds | Refinement before / after (s) | Routing before / after (s) | Build before / after (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| iCE40 | 6 | 48 | 3.42 / 3.42 | 7.52 / 6.84 | 17.212 / 16.908 |
| ECP5 | 4 | 16 | 17.12 / 16.83 | 7.24 / 6.15 | 20.756 / 20.083 |
| MachXO | 12 | 48 | 36.24 / 33.91 | 13.95 / 12.06 | 46.308 / 44.612 |
| Nexus | 6 | 24 | 14.94 / 14.79 | 23.15 / 17.01 | 31.515 / 28.401 |
| Total | 28 | 136 | 71.72 / 68.95 | 51.86 / 42.06 | 115.790 / 110.003 |

Router1 time fell 18.9% and complete build time fell 5.0%. Of 28 projects,
23 finished sooner. The other five took 1 to 92 ms longer. Single pairs are
sensitive to other activity on the PC. The largest gain was on
`crc8_lfd2nx`, from 8.579 to 6.125 seconds at the same 466.85 MHz estimate.

All 136 device configurations matched byte for byte. Routed connectivity and
metadata matched after normalizing generated constraint paths and wire numbers.
Every winning seed, timing result, utilization report, bitstream hash, simulation
and formal result matched. All 28 projects passed both versions. A separate
instrumented run reduced the index to 256 slots and recycled storage after 2,048
connections. Across 16 routes, the checks compared the connection order,
destination and current availability of 127,133,203 connections with the
architecture methods. They also checked the computed delay for each connection
that passed the initial availability test. The cache recycled 58,907 times.
All 16 configurations and routed JSON files matched exactly.

Six single-worker tests measured the memory cost. These used the same
synthesis inputs and wrote both the device configuration and the routed JSON.
Each value is the median of three process runs per router, alternating order.
Each worker used 1.38–9.80 MiB more peak working memory on this sample. The
sum of the six median elapsed times fell from 9.593 to 8.994 seconds.

| Design | Seed | Before (s) | After (s) | Before (MiB) | After (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: |
| `acc8_hx1k` | 1 | 0.593 | 0.590 | 96.12 | 99.26 |
| `fir_up5k` | 7 | 1.005 | 0.986 | 130.56 | 131.94 |
| `fir_ecp5` | 4 | 2.734 | 2.552 | 171.21 | 176.29 |
| `uart_xo2` | 3 | 1.762 | 1.694 | 98.66 | 100.81 |
| `crc8_lifcl` | 1 | 1.525 | 1.376 | 256.65 | 266.45 |
| `acc8_lfd2nx` | 3 | 1.974 | 1.796 | 287.23 | 293.93 |

After installing the four routers, another check changed one RTL constant in
each of four private project copies. It changed the accumulator threshold
(`acc8_hx1k`), UART divider (`uart_xo2`), CRC output selector (`crc8_lifcl`)
and FIR input mask (`fir_ecp5`). All four edits triggered fresh synthesis and
changed the bitstream. Each result matched a forced build of the edited source,
including all 20 placement attempts. A subsequent unchanged repeat took 79–88 ms.
Reverting each copy to its original contents restored its original verified
artifacts in 85–103 ms. The edited builds themselves took 3.26–5.67 seconds.

The regular 16-project workload then ran one forced build and three unchanged
repeats per project with the installed tools. All 48 repeats reproduced the
selected routes, checks and artifact hashes. The CLI took 61.779 seconds fresh
and 1.255 seconds for the sum of median repeat times (49.24× using unrounded
measurements). Seven projects reached 50× individually. The engine alone took
61.110 seconds fresh and 0.713 seconds for repeats (85.71×), with all 16
reaching 50×. Restoring previously verified artifacts avoids a new compilation.

To reproduce the paired comparison, supply an existing native toolchain and a
directory with all four candidate `fpgaflow-pnr-*` executables. The test stages
a separate toolchain in temporary storage. It links the shared device data when
possible and copies the executables. It accepts an identical timing miss if both
simulation and formal checks still pass. The measurements above had no misses.

```powershell
python tests/nextpnr/compare_routes.py gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin acc8_ecp5 acc8_hx1k acc8_lifcl acc8_xo2 crc8_ecp5 crc8_hx1k crc8_lifcl crc8_xo2 ebrw_xo2 fir_ecp5 fir_up5k hip_mac_u4k hip_mac_up3k hip_mac_up5k uart_ecp5 uart_xo2 uart_lifcl acc8_lfd2nx crc8_lfd2nx uart_lfd2nx acc8_xo3 acc8_xo3d uart_xo3 uart_xo3d ebrw_xo3 ebrw_xo3d ebrw_xo640 acc2_xo256
```

### Scoring placement moves and checking output buses

[Patch 0010](../../patches/nextpnr-common/0010-score-placement-arcs-once.patch)
scores each affected timing arc on its first visit after the placer has bound
all moved cells. For a net with two real endpoints it keeps the weighted
distance between them. The placer still commits costs only on accepted moves.
In a separate instrumented comparison, 14 placement attempts across eight
projects matched full recalculation for 23,893,606 two-pin costs and the
previous scoring pass for 77,573,466 arc costs. The routed files matched
byte for byte in these runs.

Studio and the native CLI count a known, equal output bus in one operation
during automatic post-route simulation. Differences and unknown or floating
bits take the original per-bit path. On Windows the automatic simulation
also starts the noninteractive VVP process without a console. User testbenches
keep their usual launch behavior.

The following comparison used the same 28 designs as the preceding table.
It paired the previous CLI and routers through patch 0009 with the updated
CLI and routers through patch 0010. Each pair used Normal effort, forced
builds and the same toolchain path. The first version alternated by project.

| Family | Seeds | Placement refinement before / after (s) | Whole build before / after (s) | Builds that finished sooner |
| --- | ---: | ---: | ---: | ---: |
| iCE40 | 48 | 3.76 / 3.65 | 17.558 / 17.155 | 5 of 6 |
| ECP5 | 16 | 18.30 / 17.70 | 21.792 / 21.106 | 4 of 4 |
| MachXO | 48 | 34.54 / 33.40 | 44.611 / 44.221 | 8 of 12 |
| Nexus | 24 | 15.13 / 14.28 | 28.727 / 28.365 | 5 of 6 |
| Total | 136 | 71.73 / 69.03 | 112.688 / 110.847 | 22 of 28 |

Placement refinement took 3.8% less time summed across concurrent workers.
Elapsed time across complete builds fell 1.6%. The six slower builds took
16–223 ms longer. With one pair per design, small differences can reflect
other activity on the machine. Every configuration, winning seed, bitstream,
timing estimate and utilization result matched. All builds passed formal
verification. The 28 primary and six supplemental simulations per version
each produced the same counts as their counterparts. The totals per version
were 673,710 known bits, 54,696 unknown bits and zero mismatches.

A separate test isolated the comparison loop. Two matching models repeated
one input byte across the output for 2,000 cycles, including 26 warm-up
cycles. Times are medians of five alternating VVP runs per version, including
process startup and excluding compilation. These measurements describe a
favorable case for the bus comparison. Real gate models spend much of their
simulation time evaluating the circuit.

| Bus width | Per-bit loop (ms) | Bus comparison (ms) |
| ---: | ---: | ---: |
| 8 | 39.80 | 25.01 |
| 32 | 80.95 | 22.67 |
| 256 | 620.71 | 76.91 |
| 1,024 | 3,126.43 | 768.57 |

The installed Windows release ran the 16-project workload again. Every one
of the 48 unchanged repeats reproduced the selected route, verification and
artifact hashes. Across projects, the CLI took 61.221 seconds fresh and
1.284 seconds for the sum of median repeat times (47.68× using unrounded
values). Six projects reached 50×. The engine alone took 60.555 seconds
fresh and 0.728 seconds for repeats (83.20×), with all 16 reaching 50×.
These ratios measure the time saved by restoring a verified result when
the request and all inputs still match.

Four further tests compared a one-time increase from Normal to High with
a forced High build. All 40 placement scores, winning bitstreams and checks
agreed with the forced results. On `acc8_hx1k`, seed 13 raised the timing
estimate from 161.25 to 161.80 MHz. The original winners held on
`acc8_ecp5` (173.58 MHz), `crc8_xo2` (168.63 MHz) and `acc8_lifcl`
(317.97 MHz). Use `--compare-high` with those four design names to repeat
the check.

For an independent check of the simulation change, run the following with
both CLI versions using the same toolchain. This compared 32,000 output bits
on each design, including the UART's supplemental run.

```powershell
$env:FPGAFLOW_TOOLCHAIN = (Resolve-Path gui/target/release/toolchain).Path
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k uart_ecp5 --baseline path/to/previous/fpgaflow.exe --compare-netlists --compare-gates --repeats 1
```

### Wire lookup during ECP5 and MachXO routing

[Patch 0011](../../patches/nextpnr-common/0011-reuse-trellis-wire-data.patch)
stores each destination wire's index and physical coordinates alongside the
cached connections. Router1 looks up the driving connection and its strength
together. It still checks ownership and fanout during each search. A single
integer comparison orders the queue by cost and then by the original random
tie breaker.

The Windows release CLI ran one forced Normal build per toolchain per project,
alternating which toolchain ran first. The baseline included patches through
0010. Each build ran four seeds concurrently. Router1 time sums the four logs,
so it can exceed elapsed time. The elapsed column covers the entire command
including verification and export.

| Designs | Seeds | Router1 before / after (s) | Elapsed before / after (s) |
| --- | ---: | ---: | ---: |
| Eight smaller examples | 32 | 19.22 / 14.15 | 52.21 / 51.64 |
| Two ECP5 processors | 8 | 24.22 / 18.86 | 64.64 / 64.69 |
| Two MachXO processors | 8 | 183.07 / 136.94 | 89.40 / 77.08 |
| All 12 projects | 48 | 226.51 / 169.95 | 206.25 / 193.41 |

All 48 seed configurations matched byte for byte. The winning seeds,
bitstreams, clock estimates, resource counts, post-route checks and formal
results agreed. Each toolchain also restored all 12 builds on unchanged
repeats. Routing took 25.0% less time in aggregate, with a decrease
on every project. Complete builds took 6.2% less time overall. Nine were
faster and three were 0.14–0.66 seconds slower. The two ECP5 processor
builds together finished within 0.05 seconds of the baseline. A single
pair per design is sensitive to background load.

For a comparison that also checks every routed JSON netlist, use the repository
test with a baseline toolchain and a folder containing all four updated routers.

```powershell
python tests/nextpnr/compare_routes.py gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin acc8_ecp5 acc8_xo2 crc8_ecp5 crc8_xo2 ebrw_xo2 fir_ecp5 uart_ecp5 uart_xo2 rv32i_ecp5 rv32i_xo3 rv1_ecp5 rv1_xo2
```

### Fewer reroutes on busy MachXO devices

[Patch 0012](../../patches/nextpnr-common/0012-weight-machxo-routing-conflicts.patch)
changes how Router1 prices a wire occupied by another net. On a busy device,
displacing one route can trigger a long chain of other displacements. The
router now charges more for that choice while still giving critical paths
priority. The rule applies to timing-driven MachXO routing with at least
two critical passes, 4,096 queued arcs and eight arcs per grid tile. Other
searches keep the earlier cost. The seed budget and verification steps stay
the same.

The Windows release CLI ran one forced Normal build per version on each
project, alternating order. Each build tried four seeds concurrently. The
baseline included patch 0011. Router1 time sums all four workers. Elapsed
time includes synthesis, routing, verification and export. The clock column
shows the winning timing estimate for each build.

| Project | Router1 before / after (s) | Elapsed before / after (s) | Best clock before / after (MHz) |
| --- | ---: | ---: | ---: |
| rv32i_xo3 | 27.45 / 5.45 | 16.80 / 10.63 | 84.14 / 84.18 |
| rv32i_xo2 | 26.84 / 5.60 | 17.36 / 10.50 | 82.86 / 84.05 |
| rv1_xo2 | 54.65 / 20.08 | 29.01 / 21.25 | 80.81 / 81.18 |
| rv1_xo3 | 53.52 / 20.31 | 28.69 / 21.27 | 81.32 / 82.51 |
| multi_rv2_xo3 | 148.26 / 34.43 | 86.44 / 55.44 | 77.12 / 77.74 |
| Five projects | 310.72 / 85.87 | 178.29 / 119.07 | |

The workers reported 322,334 arcs requiring displacement, down from
1,903,156. Routing time fell 72.4% and complete builds took 33.2% less time.
Unchanged repeats took 2.42 seconds total versus 2.37 before. The sparse
control, `rv32i_xo3d`, kept all four seed configurations byte for byte
and reached 80.42 MHz in both versions.

A second run of the five projects reproduced all ten winning clock estimates.
It checked identical synthesis files, pin constraints, test stimuli, comparison
counts and resource use. Every seed routed and both verification checks passed
on each winning build. The strict comparison also matched the routed netlists
and configurations of all 16 seeds across `acc8_xo2`, `uart_xo2`,
`ebrw_xo640` and `acc8_ecp5`.

The five projects informed the tuning. Other designs can behave differently,
and individual seeds can lose frequency even if the winning clock improves.
A different physical route can change the bitstream. To compare the same
inputs, resource counts, simulation coverage, verification outcomes and
winning clocks with an older toolchain, run the following command. Omit
`--compare-clocks` to require identical configurations and routed netlists.

```powershell
python tests/nextpnr/compare_routes.py --compare-clocks gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin rv32i_xo3 rv32i_xo2 rv1_xo2 rv1_xo3 multi_rv2_xo3
```

### Refining large ECP5 placements

[Patch 0013](../../patches/nextpnr-common/0013-ecp5-placement-refinement.patch)
reduces how many times the placer visits every cell at each temperature.
During broad exploration the placer refreshes timing after two or three
sweeps. Near convergence it takes 10 to 15 sweeps. Trials with four or
more critical reroutes give extra weight to the most timing-sensitive paths.
The rule applies only to timing-driven refinement with a movable carry
chain, at least 2,048 packed cells, at least two critical reroute rounds
and a starting temperature at or below 0.005. Initial placement,
legalization and the number of seeds are unchanged.

The comparison ran the same Windows release CLI and updated verifier
with both versions of the ECP5 backend. Each forced Normal build tried four
concurrent seeds. We ran two pairs per processor, swapping the order
for the second pair. Each build had one unchanged repeat in the same
output folder. Placement time sums simulated annealing across four
workers. Elapsed time includes the entire command. Clock speeds are
static timing estimates. Times in the table are means of two runs.

| Project | Placement before / after (s) | Elapsed before / after (s) | Best clock before / after (MHz) |
| --- | ---: | ---: | ---: |
| rv32i_ecp5 | 24.56 / 10.53 | 16.49 / 12.97 | 101.05 / 105.73 |
| rv1_ecp5 | 62.86 / 35.12 | 37.18 / 29.93 | 96.37 / 96.71 |
| multi_rv2_ecp5 | 186.11 / 111.70 | 95.62 / 85.20 | 92.91 / 93.70 |
| Three projects | 273.52 / 157.34 | 149.29 / 128.10 | |

Across the three projects the placement workers took 42.5% less time.
Router1 time increased from 40.96 to 58.92 seconds. The full commands
took 14.2% less time on average. Other builds ran on this workstation
during parts of the comparison and times varied substantially. In the
first pair the two-core build slowed from 67.87 to 76.26 seconds. In
the reverse order the new build took 94.15 seconds and the previous
one took 123.37. Both rounds produced the same four configurations
for each combination of project and placer.

Unchanged repeats averaged 2.03 seconds total before the change and
2.13 seconds after it. With the new placer that is about 60× faster
than building the three projects from scratch. This ratio measures
reuse of verified artifacts. The placement change affects fresh builds.

All four seeds routed on each processor. Both versions used the updated
register matcher. The synthesis files, resource counts and simulation
coverage matched. Simulation compared 2,000 cycles with no mismatches
on known outputs. The simulator skipped unknown RTL outputs, 12% of
samples for `rv32i_ecp5` and 22% for the other two. The separate formal
checks passed for all three designs.

In a separate 16-lane accumulator test the winning clock rose from
164.66 to 167.11 MHz and the build fell from 8.22 to 6.90 seconds.
The first version of the change also shortened searches without carry
chains. On a 24-lane CRC test this reduced the best clock from 217.06 to
213.40 MHz. Restricting the change to movable carry chains restored
all four original CRC routes. The four seeds on each of `acc8_ecp5`,
`crc8_ecp5`, `uart_ecp5` and `fir_ecp5` also retained identical routed
netlists and configurations.

These examples informed the tuning. Individual seeds can lose frequency
and a different route can change the bitstream. To check the processor
examples with an earlier toolchain and the current CLI, run the following
command. Omit `--compare-clocks` for designs that should keep the same routes.

```powershell
python tests/nextpnr/compare_routes.py --compare-clocks gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin rv32i_ecp5 rv1_ecp5 multi_rv2_ecp5
```

### Placement on busy MachXO devices

[Patch 0014](../../patches/nextpnr-common/0014-machxo-placement-refinement.patch)
adjusts simulated annealing for large designs with movable carry chains.
It requires timing-driven refinement, at least two critical reroute rounds,
a positive starting temperature up to 0.0002, at least 4,096 packed cells
and an average of at least three packed cells per grid tile.

The previous placer tried 15 sweeps at every temperature. At starting
temperatures up to 0.0001 the new placer tries five sweeps per temperature,
then ten below 0.000005. With at least four cells per tile it tries seven
and twelve respectively and increases the timing criticality exponent to
ten. At higher starting temperatures only that denser group changes.
It uses two sweeps above 0.0001, five in the middle and eight below
0.000005, with more weight on short wires to limit congestion. The initial
placement, seed count, legality checks and verification steps stay the same.

The Windows release CLI ran a forced build and a verified repeat with each
backend, alternating which version ran first. Fast ran two seeds. Normal ran
four. Elapsed times include synthesis, placement, routing, verification and
export. Placement times sum the annealing work of concurrent seeds. Each
row represents one pair on a shared machine.

| Design | Effort | Placement before / after (s) | Elapsed before / after (s) | Best clock before / after (MHz) |
| --- | --- | ---: | ---: | ---: |
| rv1_xo2 | Fast | 4.52 / 2.99 | 16.516 / 16.577 | 74.47 / 77.43 |
| rv1_xo3 | Fast | 4.30 / 2.84 | 16.556 / 15.538 | 74.39 / 76.51 |
| multi_rv2_xo3 | Fast | 17.29 / 13.69 | 34.892 / 35.595 | 69.86 / 74.84 |
| rv1_xo2 | Normal | 15.70 / 12.35 | 21.101 / 21.846 | 81.18 / 81.18 |
| rv1_xo3 | Normal | 15.60 / 12.00 | 20.641 / 20.705 | 82.51 / 82.51 |
| multi_rv2_xo3 | Normal | 67.42 / 43.31 | 55.619 / 44.936 | 77.74 / 78.62 |

Normal builds took 87.486 seconds in total, down from 97.361 (10.1%).
The two-core project accounted for the saving. The single-core projects
retained the same winning fourth trial, which finished last in both
versions. Fast took 67.710 seconds, down from 67.963 (0.4%). All three
Fast winners improved by 2.12 to 4.98 MHz.

Across the six pairs, placement took 30.2% less worker time. Routing
took 15.6% more. Total build time fell from 165.324 to 155.196 seconds
(6.1%). Four of the six builds took 0.06 to 0.75 seconds longer. Other
work ran during part of the comparison. Treat small differences as
inconclusive. Unchanged repeats totaled 3.785 seconds versus 3.814.

All 18 trials routed on each version. The first two configurations of
each Normal build matched its Fast build byte for byte. Synthesis,
constraints, utilization, stimuli and verification coverage matched
between versions. Each simulation ran 2,000 cycles and found no
mismatches on known bits. The simulator excluded 22% of output samples
that were unknown in RTL. All six formal checks passed on each version.

Five smaller projects (`rv32i_xo2`, `rv32i_xo3`, `rv32i_xo3d`,
`acc8_xo2` and `ebrw_xo2`) retained the previous settings. Their
20 Normal trials produced matching configurations and routed netlists.
A High build of `crc8_xo2` matched all eight original trials as well.
The timing pairs above used the build before a Windows log formatting
fix. The corrected binary reproduced all 12 Normal configurations in
staging and all six Fast configurations after installation. All six
winning bitstreams matched the timed version byte for byte.

The three designs informed the tuning. Other designs and individual seeds
can lose frequency, and a changed placement can produce a different
bitstream. Compare each effort preset with an earlier toolchain as follows.
The comparison requires every seed to route, both verification checks to pass,
equal resource use and simulation coverage, and no loss of winning frequency.

```powershell
foreach ($effort in @("fast", "default")) {
    python tests/nextpnr/compare_routes.py --effort $effort --compare-clocks gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin rv1_xo2 rv1_xo3 multi_rv2_xo3
    if ($LASTEXITCODE -ne 0) { throw "Comparison failed for $effort" }
}
```

### Router1 consistency checks and Trellis connections on Windows

Patch 0015 reuses one mark per wire on backends with dense wire indices.
Each check verifies that every forward connection has a reverse entry
and compares the totals. A mismatch triggers the individual reverse
membership checks. The checks still run at the original points in routing.

Patch 0016 stores the location of each reached wire once on ECP5 and
MachXO. The router preserves the device's outgoing switch order, reads
current fanout and ownership on every expansion, and refreshes the driving
switch on each new binding. It clears the tables between expansions when
either limit is reached. The limits scale with the initial queue, up to
2,359,296 connections or 393,216 endpoints, plus room to finish the last
list. A separate index uses four bytes per physical wire.

A diagnostic build reduced the connection limit to 32,768 to exercise
frequent resets. On six ECP5 and MachXO trials, 53,314,004 occupied-wire
lookups matched the live bindings across 10,942 resets. The diagnostic
build also checked destinations, locations, placement restrictions and
delays against direct device lookups. All six configurations and clock
results matched the previous version.

The Windows comparison used one forced Normal build per version per
design, alternating which version ran first. Each fresh build was followed
by a verified repeat. Router1 seconds sum the seed logs. Concurrent
workers overlap, so the build columns give the user-visible elapsed time.

| Family | Designs | Seeds | Router1 before (s) | Router1 after (s) | Build before (s) | Build after (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MachXO | 5 | 20 | 101.08 | 60.22 | 97.232 | 86.282 |
| ECP5 | 4 | 16 | 14.28 | 11.61 | 36.110 | 35.854 |
| iCE40 | 2 | 16 | 3.23 | 3.28 | 6.518 | 6.690 |
| Nexus | 1 | 4 | 2.84 | 2.93 | 4.563 | 4.733 |
| Total | 12 | 56 | 121.43 | 78.04 | 144.423 | 133.558 |

Router1 used 35.7% less time in total. Fresh builds took 7.5% less time.
MachXO accounted for most of the savings. Eight projects finished sooner
and four took 0.06 to 0.17 seconds longer. Unchanged repeats totaled
3.827 seconds before and 3.938 seconds after. The machine was shared and
placement times also varied. Small differences are inconclusive.

Every seed produced the same configuration bytes, routed netlist and
clock result. All 12 winning bitstreams matched byte for byte. All builds
passed formal checks and 2,000-cycle simulations. The simulations had
identical coverage and zero mismatches on known bits. As before, the
simulator skipped unknown RTL outputs on the six processor designs.

In separate single-seed runs, Windows reported an increase of 8.8 to
52.7 MiB in peak working set per router process. The largest increase
was on `multi_rv2_xo3` seed 2, from 600.6 to 653.3 MiB. This cost can
add up when multiple seeds run at once. These measurements used the
release binaries on the same six trials as the diagnostic build.

To compare the routes, keep the earlier toolchain and point the last
directory argument at the four updated routers. The default comparison
checks every seed and requires identical winning bitstreams.

```powershell
python tests/nextpnr/compare_routes.py gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin rv1_xo2 acc8_hx1k acc8_lifcl rv32i_ecp5 multi_rv2_xo3 acc8_ecp5 rv32i_xo3 rv1_ecp5 acc8_xo2 crc8_hx1k rv32i_xo3d fir_ecp5
```

### Placement timing updates on Windows

[Patch 0017](../../patches/nextpnr-common/0017-index-placement-timing-arcs.patch)
builds a list of active timing connections for each cell when the placer
updates timing weights. During the subsequent moves it visits those
connections in the original order and reads the current positions of
both cells. ECP5 and MachXO now share the placement distance calculation.
Each architecture still handles its dedicated pin connections.

A diagnostic build compared the connection index, individual cost and
running timing delta with the previous scoring loop. All 145,623,205
connection evaluations agreed in ten trials across the four families.
The timed builds omitted this extra work.

The comparison used the same Windows CLI and staged toolchain directory
for both versions. The baseline included patches through 0016. Each
design ran once per version at Normal effort in alternating order.
Placement seconds sum the simulated annealing times in the seed logs.
Several seeds can run at once. The build columns measure elapsed time
including synthesis, routing, verification and export.

| Family | Designs | Seeds | Placement before (s) | Placement after (s) | Build before (s) | Build after (s) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| MachXO | 6 | 24 | 75.40 | 68.09 | 86.069 | 83.966 |
| ECP5 | 5 | 20 | 40.58 | 37.18 | 40.156 | 40.061 |
| iCE40 | 3 | 24 | 3.27 | 3.11 | 12.533 | 12.585 |
| Nexus | 2 | 8 | 4.99 | 4.72 | 9.116 | 9.048 |
| Total | 16 | 76 | 124.24 | 113.10 | 147.875 | 145.660 |

Placement used 9.0% less time in total. Fifteen placement totals fell
and one was unchanged at the log precision. Fresh builds took 1.5% less
time overall. Ten finished sooner and six took 0.03 to 0.31 seconds
longer. Router1 time rose from 83.79 to 84.95 seconds. Unchanged repeats
totaled 4.615 and 4.640 seconds. These are single measurements on a
shared workstation, so the small differences are inconclusive.

All 76 configuration files matched byte for byte, as did the 16 winning
bitstreams. Routed netlists, clocks, utilization and simulation coverage
agreed. All fresh builds passed formal checks and 2,000-cycle simulations.
The simulator skipped unknown RTL bits on the six processor designs and
the UART. The UART also passed its supplemental simulation with all bits
known. With timing-driven placement disabled, a separate trial on one
design per family reproduced all four previous configurations.

A second comparison ran six individual place-and-route processes per
version with no parallel seeds. It used seed 3 of `rv32i_ecp5`, seed 1 of
`rv1_ecp5` and `rv32i_xo3`, and seed 2 of `rv1_xo2`, `rv32i_xo3d` and
`multi_rv2_xo3`. Windows process CPU times summed to 36.672 seconds
before and 34.438 seconds after, a 6.1% reduction. Combined elapsed time
fell from 36.975 to 34.298 seconds. Peak working set changes ranged
from 1.2 MiB less to 2.9 MiB more per process.

The following comparison alternates which version runs first and times
one verified repeat after each forced Normal build. With more than one
repeat, the last two time columns give the medians for each project and
the totals sum those medians. Without `--repeats`, the comparison only
runs the two forced builds.

```powershell
python tests/nextpnr/compare_routes.py --repeats 1 gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin rv1_xo2 acc8_hx1k acc8_lifcl rv32i_ecp5 multi_rv2_xo3 acc8_ecp5 rv32i_xo3 rv1_ecp5 acc8_xo2 crc8_hx1k rv32i_xo3d fir_ecp5 fir_up5k crc8_lifcl ebrw_xo2 uart_ecp5
```

### Scoring small nets on Windows

[Patch 0022](../../patches/nextpnr-common/0022-score-small-nets-directly.patch)
extends the two-pin placement calculation to nets with up to eight sinks.
After binding all cells in a proposed swap, the placer reads the final pin
positions and calculates each affected net’s wire length once. It keeps
incremental bounds for larger nets, unplaced endpoints and pseudo cells.
Timing still considers moves within a tile. The search uses the same
random choices, timing weights and number of trials.

For a separate diagnostic run, the placer checked the proposed wire
length against `get_net_bounds(net_by_udata[nid]).hpwl(cfg)` before
recording each small net cost, including costs of rejected moves.
All 29,143,385 checks agreed. Of these, 14,951,252 involved two to
eight sinks, including 823,017 at the eight-sink limit. We also ran
`--debug-placer` to verify the committed costs at each iteration. These
checks ran on seed 1 of `acc8_ecp5`, `acc8_hx1k`, `acc8_lifcl`, `acc8_xo2`,
`crc8_ecp5`, `crc8_lifcl`, `fir_up5k` and `uart_xo2`. The timed runs
excluded the extra instrumentation and debug logging.

On Windows with a Core i7-14700, two rounds of forced Normal builds
used the same CLI, toolchain directory and chip data. Each pair changed
only the four nextpnr binaries. The starting version alternated between
projects and reversed in the second round. Refinement time sums the
annealing times in all seed logs. Worker time sums the seed timers,
including independent iCE40 timing. Workers run concurrently. The
place-and-route interval runs from writing `synth.log` to writing
`post_route.json`, including preparation for the checks.

| Measurement | Previous | Updated | Time saved | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| Placement refinement | 87.13 s | 75.97 s | 12.8% | 35 of 36 |
| All seed workers | 260.072 s | 247.543 s | 4.8% | 29 of 36 |
| Place-and-route interval | 64.711 s | 61.006 s | 5.7% | 29 of 36 |
| Full fresh CLI builds | 142.381 s | 138.073 s | 3.0% | 30 of 36 |

Across both rounds, 16 of 18 designs built faster on average.
The largest average increase was 0.080 s on `crc8_hx1k`.
Both versions agreed on all 176 seed configurations and routed circuits,
winning bitstreams, timing, simulation counts and formal results. Each
forced build also had one unchanged repeat. All 72 restored the verified
results. Two additional designs, `acc8s_u4k` and `crc8_u2k`, still missed
their targets, passed simulation and formal verification, and received
no verified receipt.

Two rounds on four larger designs used saved synthesis and pin files for
seed 1 on `rv32i_ecp5`, `rv1_ecp5`, `rv32i_xo3` and `rv1_xo2`.
Each pair reversed order in the second round. The configurations and
routed JSON matched byte for byte across versions. The sum
of refinement times went from 14.03 to 12.44 s. The complete
nextpnr invocations took 30.804 and 29.504 s respectively. Of eight pairs,
7 finished sooner. The first `rv1_xo2` run took 0.495 s longer, and the
second took 0.339 s less. These timings exclude synthesis and verification.

To compare the two sets of routers on the 18 projects, run

```powershell
python tests/nextpnr/compare_routes.py gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin acc8_ecp5 acc8_hx1k acc8_lfd2nx acc8_lifcl acc8_xo2 crc8_ecp5 crc8_hx1k crc8_lifcl crc8_xo2 ebrw_xo2 fir_ecp5 fir_lfd2nx fir_lifcl fir_up5k hip_mac_up5k uart_ecp5 uart_lifcl uart_xo2 --heap-times --repeats 1
```

## Windows synthesis and routing with mimalloc

On the Windows x64 i7-14700 workstation the same native CLI ran one pair of forced
builds per design, alternating the order of the two toolsets between designs. The
five MinGW executables (Yosys and four nextpnr variants) used the same build
objects. The second toolset included a static C++ runtime and mimalloc 2.3.2 for
C++ allocations. The combined executable size went from 49.15 to 64.76 MB.

Across 13 designs the sum of fresh build times fell from 79.12 to 71.90 seconds,
a 9.1% reduction. All 64 routed configurations, the synthesized netlists, selected
bitstreams and gate models matched byte for byte. Timing, utilization, simulation
and formal results also agreed. The measurements isolate the allocator and link
changes and predate the additional iCE40 DSP routing profile below. Each design
had one paired trial, so individual speedups are sensitive to background load.

To repeat the comparison, use two separate Windows build directories and output
directories with `scripts/build_win64_backend.sh`. Set `FPGAFLOW_MIMALLOC=0` for
the control and leave it unset for the default. Run the same CLI against each
toolchain with `FPGAFLOW_TOOLCHAIN` pointing at its root. The workload was

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe ebrw_xo2 acc8_lifcl acc8_hx1k crc8_hx1k acc8_xo2 acc8_ecp5 crc8_lifcl crc8_xo2 crc8_ecp5 fir_up5k uart_xo2 fir_ecp5 uart_ecp5
```

## iCE40 timer and Windows tool packaging

IceStorm patch 0003 reads the chip database in blocks. It records net rows during the scan,
then builds the segment indexes only for the endpoints of programmed switches. This leaves
the delay tables and the path analysis unchanged. The four Windows nextpnr executables now
keep their debug sections in the build tree. The packaged copies measured 18.3 MB combined,
down from 577.1 MB. On this PC their median launch times for `--version` dropped from
29–34 ms to 22–24 ms over 20 runs per executable.

To check the timer independently, build the pinned `icetime` before and after patch 0003.
For example, use an HX1K route from a native build directory and run

```powershell
python tests/parts/compare_icetime.py old.exe new.exe hx1k toolchain/share/icebox/chipdb-1k.txt s1.asc --repeats 3
```

The script alternates execution order and compares stdout, stderr, JSON and generated Verilog
byte for byte. The Windows and Linux comparisons each matched in 48 cases. These covered
two timing modes, all 16 HX1K accumulator and CRC routes, a counter on all seven die databases
and an extra input with tab separators and no final newline. The Windows counter test with
`-t -m -i` took 0.020–0.087 s with the patch compared with 0.054–0.815 s before it (2.68–9.35×,
medians of three). The counter spends a large fraction of its time loading the database.

With the original seed settings, a controlled Windows comparison changed only the timer
and router executables in the same toolchain directory. Median fresh build time over four
trials went from 5.092 to 4.815 s for `acc8_hx1k` and from 4.523 to 4.443 s for
`crc8_hx1k`. All seed frequencies and bitstreams agreed. A separate run across the 11
designs above produced identical bitstreams and 338,000 matching gate output bits.
Wall times in that run varied in both directions between the two installation paths.

### Placement and verification on iCE40

Two runs used the revised placement settings with eight seeds per design. Each run verified
seven fresh builds and 21 repeats. The final run below followed the reset change. Both runs
produced identical bitstreams, per-seed frequencies, utilization and check results on these
projects, which all use the default reset window. The unmodified timer reproduced the winning
path reports, JSON and Verilog for every design. These are static timing estimates on the
Windows workstation. This earlier FIR route had a 0.04 MHz margin and was not tested on hardware.
The earlier UART and FIR routes lacked a complete verification result.

| Design | Prior Fmax (MHz) | New Fmax (MHz) | Fresh (s) | Median repeat (s) |
|---|---:|---:|---:|---:|
| `acc8_hx1k` | 154.43 | 157.85 | 4.607 | 0.333 |
| `crc8_hx1k` | 199.34 | 213.05 | 4.059 | 0.300 |
| `acc12_hx1k` | 153.77 | 154.43 | 6.971 | 0.415 |
| `acc8_lp4k` | 105.30 | 108.25 | 5.605 | 0.320 |
| `acc2_lp384` | 113.72 | 113.72 | 2.397 | 0.205 |
| `uart_lp1k` | 102.52 | 102.52 | 6.008 | 0.280 |
| `fir_up5k` | 35.52 | 40.04 | 7.982 | 0.317 |

Compilation overlapped part of this run. A separate comparison of the first
five projects, using the same toolchain directory, kept resource counts unchanged. The placement
changes added 0.23 s and 0.44 s to the two HX1K eight-channel accumulator and CRC builds in
that trial. Differences for the other three projects were under 0.1 s. Placement quality and
wall time depend on the circuit.

The UART randomized test compared 6,676 known output bits and skipped 9,116 unknown bits.
With the configuration held at zero it compared all 15,792 bits. The FIR test compared
31,584 bits. Each comparison found zero mismatches. SAT checked 496 registers and four RAM
blocks on the UART and 522 registers and eight multipliers on the FIR.

To repeat this suite, run

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k crc8_hx1k acc12_hx1k acc8_lp4k acc2_lp384 uart_lp1k fir_up5k
```

## Yosys memory initialization on Windows

The native backends and both Yosys 0.70 builds in `scripts/fetch_sources.sh` include
two memory optimizations. Patch 0004 indexes declarations for long procedural loops
and avoids temporary enables for unconditional constant writes to complete words.
Patch 0005 fills wholly out-of-range RAM slices with the appropriate unknown bits and
zero padding. Partly initialized slices still use the original bit mapping.
The separate Yosys 0.33 build is unchanged.

One fresh build per design used the same Rust CLI with the previous and updated
Windows toolchains. The first two columns are synthesis times rounded by the build
log. The next two include routing, timing, simulation, formal verification and export.

| Design | Synthesis before (s) | Synthesis after (s) | Fresh before (s) | Fresh after (s) |
|---|---:|---:|---:|---:|
| `ebrw_xo2` | 15.2 | 2.6 | 17.033 | 4.864 |
| `acc8_lifcl` | 2.6 | 1.2 | 7.649 | 6.406 |
| `crc8_lifcl` | 2.7 | 1.2 | 8.243 | 6.831 |
| `acc8_hx1k` | 1.1 | 0.8 | 4.434 | 4.139 |
| `acc8_ecp5` | 1.0 | 0.8 | 6.765 | 6.768 |
| `acc8_xo2` | 0.7 | 0.6 | 5.870 | 5.924 |

Across all twelve designs, the sum of fresh times went from 87.413 to 71.115 seconds.
Most of that difference came from `ebrw_xo2` (3.50× faster). Small differences in
either direction are within normal run-to-run variability. All twelve bitstreams
matched byte for byte by SHA-256. The sixty routing seeds, clock estimates, resource
counts, simulation and formal verdicts matched. Direct comparisons of the two gate
models found zero differences over 370,000 output bits, including X and Z. All 36
unchanged repeats with the new compiler passed. Changing the requested clock on
`ebrw_xo2` and `acc8_lifcl` also reproduced the corresponding forced builds.

To compare the two compilers, keep the reference and updated executables in separate
installations, each with its own `bin` and `share/yosys` directories. The test checks
initial values and memory parameters, including nested scopes, writes to part of a
word, repeated writes and signed extension. It compares all five RAM templates with
five different initializer widths per template.

```powershell
python tests/yosys/compare_ram_init.py old/bin/fpgaflow-synth.exe new/bin/fpgaflow-synth.exe
```

For the end-to-end measurements, run the following once with `FPGAFLOW_TOOLCHAIN`
pointing to each installation. Use a separate output directory for each run.

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe ebrw_xo2 acc8_lifcl acc8_hx1k crc8_hx1k acc8_xo2 acc8_ecp5 crc8_lifcl crc8_xo2 crc8_ecp5 fir_up5k uart_xo2 fir_ecp5
```

## Native placement and ECP5 memory checks

The nextpnr placement patch reuses storage for moves involving chains of cells.
The placer still visits cells in order and reverses moves on rejection. The
12 designs in the preceding command produced identical routing configurations
for all 60 seeds. The final bitstreams and reported frequencies also matched.
The sum of the reported annealing times across those seeds fell from 52.14 s
to 46.76 s in one comparison. Seeds run concurrently, so these figures
measure work across workers, not build latency. The 12 fresh builds took
71.11 s before and 71.94 s after in separate runs under varying machine load.
There was no clear overall speedup from this placement change.

For supported ECP5 DP16KD blocks, the native simulation now reads initial
contents from the routed netlist. The formal check compares configuration
and initial contents, then verifies that the logic driving the paired blocks
is equivalent. It assumes the same RAM behavior on each side. The simulation
uses the local ECP5 model with a picosecond time unit to distinguish
simultaneous reads and writes from accesses on different clock edges.

Adding `uart_ecp5` to the command above gave 13 verified fresh builds
(78.21 s total) and 39 verified unchanged repeats (4.67 s for the sum of
the per-design medians). The UART build took 6.27 s and met timing at
112.42 MHz. The generated RTL stimulus produced 57% unknown output samples.
The extra fixed-configuration check passed. Independently, the four-channel
testbench in `lib/tb/tb_uart.v` ran for 200,000 cycles against the RTL and
the selected routed netlist. All 199,961 sampled TX and LED values matched,
with no unknown or high-impedance outputs.

Separate checks outside this set have limits. The ECP5 `rv1_ecp5` example
matched the known RTL outputs in a 2,000-cycle simulation after modeling the
distributed register file. That run predated the distributed RAM proof below. The
`hip_mac_up5k` example uses an unsupported DSP configuration. Neither example
counts toward the 13 verified builds.

## MachXO placement and distributed RAM on Windows

For MachXO2, MachXO3 and MachXO3D, the first four placement trials now
use the synthesized LUT4 and TRELLIS_FF count. Large designs have smaller
normalized move costs. A high initial annealing temperature can undo a
legal placement and increase congestion. The search keeps a wider range
of temperatures for DP8KC and PDPW8KC designs.

| LUTs and flip-flops combined | Initial temperatures for seeds 1 through 4 | Extra critical rerouting rounds |
| --- | --- | --- |
| Under 512 | 0.001, 0.005, 0.05, 0.05 | 4, 2, 2, 2 |
| 512 through 2,047 | 0.001, 0.0002, 0.001, 0.0001 | 4, 2, 2, 2 |
| 2,048 or more | 0.00001, 0.00002, 0.00004, 0.00008 | 2, 2, 2, 2 |

With block RAM, the middle group uses 0.05 for seed 3 and the largest
group uses 0.0002 for seed 4. Single-seed builds and trials beyond the
first four retain their previous settings. Fast, Normal and High still
use 2, 4 and 8 trials. Each new trial runs placement, routing and timing
analysis. On `acc8_xo3d`, `uart_xo3` and `ebrw_xo640`, increasing the
effort from Fast to Normal to High produced the same winning bitstreams
as fresh High builds.

In a paired comparison of Windows release builds with the same native
toolchain, `fir_xo2` used 6,673 of 6,864 combinational cells. Its four-seed
build fell from 176.73 s to 70.47 s. The winning frequency rose from 59.26
to 62.06 MHz against a 40 MHz target. Both builds passed 2,000 simulation
cycles and a SAT check covering 523 matched registers. Restoring the new
verified result took 0.71 s. After the RAM model change, another fresh
build took 72.50 s and produced the same bitstream. The repeat took 0.84 s.
These are wall-clock observations under varying load. A repeat avoids
placement entirely and should be measured separately from a fresh build.

In 12 smaller examples, summed Normal build time went from 43.84 s to
42.00 s. Four clocks improved and eight stayed the same. Seven Fast builds
took 27.77 s before and 26.28 s after, with three clocks higher and four
unchanged. Some individual builds took longer. On five additional modified
designs, the best Normal frequency ranged from 2.51 MHz lower to 3.83 MHz
higher. Check the actual timing report after changing versions.

The post-route simulator now uses MachXO pin order for distributed RAM.
On the same routed `rv1_xo2` netlist, a 12,000-cycle replay went from 6,064
mismatches to zero across 11,526 comparable samples. The comparison skipped
448 unknown RTL samples after warm-up. The general induction checker could
not process these memories, leaving the two MachXO processors unverified
until the following change.

### Distributed memory verification on MachXO and ECP5

The native engine now makes the device packer's startup choice explicit in
`synth.json` before placement. Only unspecified bits of valid 64-bit
`TRELLIS_DPR16X4.INITVAL` parameters become zero. Unspecified signal pins,
defined memory bits and the RTL used for simulation stay untouched. A
missing or unknown initial state remains ineligible for the new proof.

For each 16×4 memory, the checker compares the four routed 16×1 LUTs to
the synthesized contents in physical address order. MachXO uses the
natural order. ECP5 swaps address bits 0 and 3. Each matched LUT supplies
a separate arbitrary read value to both sides of the SAT comparison.
The solver checks all input functions including the write decoder, clocks,
enables, addresses and data. A repeated input pair requires just one
comparison. Equal initial contents and equal write histories preserve
equal memory contents, so identical read addresses give identical outputs.
This assumes the two devices follow their respective primitive models.

Some single-port ECP5 9-bit memories have an unused 18-bit port B. An
inverted high tie has the same effective clock as a low tie. The checker
requires the clock, chip enable and write enable to be low on both sides
before accepting unspecified data or address bits for that unused port.
The effective clock and both enables still enter the proof.

The automated fault tests change read and write addresses, data, clock,
write enable and output connections. The dual-family SAT tests require a
counterexample for each faulty circuit. Other tests reject mismatched or
unknown memory contents, unexpected connected outputs and conflicting
drivers before constructing the SAT problem. A separate trial initialized
all 16 words to different values and passed simulation and formal checks
on MachXO2, MachXO3, MachXO3D and ECP5 using automatically assigned pins.

To measure fresh builds and restores on these processors with a local
Windows installation, run the following from the repository root.

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe rv32i_ecp5 rv32i_xo3 rv1_ecp5 rv1_xo2 --same-output --repeats 3
```

The benchmark requires each build to verify. The older release could
not verify these four designs, so it needs a separate timing run.

In the Windows comparison below, each design used four placement seeds.
The updated CLI ran a forced build and then three ordinary builds into
the same output directory. The previous CLI repeated a full build even
with unchanged inputs. We timed one such repeat per design, alternating
which version ran first. We ran the jobs serially after compilation
finished. Times include CLI startup, checks and export.

| Project | Previous unchanged build | Updated fresh build | Updated unchanged build, median | Both clocks |
| --- | ---: | ---: | ---: | ---: |
| `rv32i_ecp5` | 20.04 s | 13.37 s | 0.164 s | 101.05 MHz |
| `rv32i_xo3` | 23.77 s | 21.11 s | 0.149 s | 84.14 MHz |
| `rv1_ecp5` | 31.79 s | 29.66 s | 0.212 s | 96.37 MHz |
| `rv1_xo2` | 39.69 s | 34.88 s | 0.214 s | 80.81 MHz |

The sum of the previous unchanged times was 115.29 s. The new medians
totaled 0.740 s, about 156× faster for these unchanged projects. The
updated fresh builds took 99.02 s combined. The gain on repeats comes
from reuse after a successful proof. It does not apply to changed HDL
or designs that were already eligible for reuse.

All four winning bitstreams, the 16 routing configurations and the
generated Verilog were byte-identical across versions. All 16 routed
netlists matched after rebasing the path to the identical pin file.
The simulation stimuli and comparison counts matched. Each processor
passed 2,000 simulation cycles with zero mismatches. The smaller examples
had 239 unknown RTL samples each and the larger examples had 448 each.
The proof compared 32 distributed memories, four block memories and
either 453 or 1,061 registers per project. The repeats also passed
independent SHA-256 checks of every file in their verification receipts.
Separate Fast trials verified and restored `rv32is_ecp5`, `rv32i_xo2`,
`rv32i_xo3d` and `rv1_xo3`.

### Matching registers after lookup-table input swaps

When routing ECP5 designs, nextpnr can permute interchangeable lookup-table
inputs. A short input-pin name can then refer to a different register on the
two sides of a proof. On `multi_rv2_ecp5` the previous matcher used those
names first and paired only 2,120 of 2,122 registers. Simulation passed, but
the fallback checker could not handle the remaining memories. The result
was unverified and ineligible for a repeat build.

The native verifier now tries matching primary ports first, then register
output aliases ending in `.Q`, then other shared names. Every pairing must
remain one-to-one and agree on initial value and clock polarity. The solver
must still prove all outputs, clocks, next states and memory inputs. On the
saved two-core design it proved all 2,122 registers, eight hard blocks and
64 distributed memories under the same memory assumptions described above.
Changing the data input of one divider register to a constant in a separate
copy produced a SAT counterexample. A Rust regression also covers a swapped
lookup-table input alias and a mismatched initial value.

With the previous ECP5 placer and the updated register matcher, the
two-core example produced the same four routing configurations, winning
bitstream SHA-256, 92.91 MHz estimate and simulation results as the
unverified build. Because the proof now succeeds, unchanged repeats can
reuse the result. Two repeat commands took 0.91 and 1.21 seconds on Windows.
The earlier unverified result cannot be reused.

## Restoring verified artifacts on Windows

The native engine restores artifacts with up to six workers. Each worker
verifies the bytes of one file before writing them to a new destination.
If any check fails, the engine removes the files that attempt created.
Existing files in the destination are left in place.

### Checking device data on Windows

The cache key covers installed tools, libraries and device databases. The
engine scans up to six installation roots in parallel. A directory with at
least 32 subdirectories can split its entries among additional workers,
with a budget based on available CPUs and the number of root workers.
Each worker walks its assigned subtrees serially. The engine concatenates
the results in sorted directory order, regardless of completion order.

On a Windows Core i7-14700, 30 alternating pairs after two warm-up pairs
produced byte-identical key text on all four installed families. Median
scan time fell from 9.47 to 4.12 ms for ECP5 and 10.30 to 6.11 ms for
MachXO. Both versions took about 3.2 ms on iCE40 and 3.3 ms on Nexus.

The release CLI test used `acc8`, `crc8` and `uart` on ECP5 and MachXO2,
plus `fir_ecp5` and `ebrw_xo2`. Each round forced a Normal build and ran
seven unchanged repeats per executable into the same output directory.
The starting executable alternated between projects and repeats. Round
two reversed the order after a background compile ended. Times below
sum per-project medians. The combined rows use all 14 repeats per version.

| Unchanged repeats | Previous | Updated |
| --- | ---: | ---: |
| CLI, round one | 705.1 ms | 692.2 ms |
| CLI, round two | 665.4 ms | 636.1 ms |
| CLI, combined | 677.8 ms | 658.3 ms |
| Engine, combined | 421.0 ms | 396.2 ms |
| CLI, combined iCE40 and Nexus controls | 161.7 ms | 162.3 ms |

Six of the eight ECP5 and MachXO2 projects had faster median repeats.
The other two, `acc8_xo2` and `fir_ecp5`, took 0.05 ms and 2.04 ms longer
respectively. Fresh builds averaged 30.71 s before and 30.50 s after per
eight-project round.
This small sample does not establish a fresh build speedup. The controls
were `acc8_hx1k` and `acc8_lifcl`. All 20 comparison pairs matched on
bitstreams, timing, routed netlists and seed configurations. Four-state
replay matched on 612,000 output bits, and all 280 repeats passed the
artifact checksum and export comparisons.

### Input staging and artifact restore on Windows

Plain Verilog and SystemVerilog projects can skip copying the bundled CPU
firmware. The engine checks the staged bytes as it hashes them. Includes,
macros, system tasks, HDL strings, mixed-language designs, data files and
unrecognized inputs keep the firmware directory populated. Disabled caching
or an incomplete scan also keeps the full directory. Installation metadata
and staged input checks run concurrently. File workers take the next
available item as they finish. Results retain the original file order.

A paired Windows release test used the 16 designs listed under placement
and routing. It compared the previous CLI with the input, scheduling and
transition proof changes using the same toolchain. Each program ran one
forced build and five unchanged repeats per design. The order alternated
between designs and between successive repeats. Times include process
startup and file export. The repeat column sums the median for each design.

| Release | Fresh builds (s) | Unchanged repeats (s) | Fresh divided by repeat |
|---|---:|---:|---:|
| Before | 73.32 | 2.219 | 33.05× |
| After | 71.11 | 1.542 | 46.13× |

The repeat time fell by 30.5%. All 16 repeat medians improved. Total fresh
time fell by 3.0% in this run. Four fresh builds took longer, by 2–3 ms on
the Nexus and ECP5 accumulators, 127 ms on `crc8_xo2` and 264 ms on
`fir_ecp5`. Single fresh runs are sensitive to background load.

All 88 seed configurations matched, as did the winning bitstreams, clock
estimates, utilization, verification results and simulation models. Routed
netlists were compared with temporary paths normalized. The test checked
the saved artifact hashes and independent export contents for every run.
In a separate private fixture, changing a firmware header without changing
its size or timestamp forced a fresh synthesis and produced a different
verified bitstream. Removing that header caused the build to fail.

A separate installed run used one fresh build and three repeats on each of
the same 16 projects. The two rows below describe those same 64 invocations.
The CLI timer includes process launch and result export. The engine timer
comes from `elapsed_s` in `flow.json`. It ends before writing the final report
and excludes CLI startup, export and any GUI work.

| Timer | Fresh builds (s) | Unchanged repeats (s) | Fresh divided by repeat | Designs at or above 50× |
|---|---:|---:|---:|---:|
| CLI | 68.468 | 1.485 | 46.10× | 4 of 16 |
| Engine | 67.822 | 0.907 | 74.80× | 15 of 16 |

All 48 repeats matched their fresh build. The CLI repeat medians ranged
from 60 to 127 ms. The engine medians ranged from 25 to 90 ms. None of
these ratios measures the gain for a design with edited logic.

### Overlapping native build stages on Windows

Studio and the native CLI read the synthesized netlist once for pin mapping,
routing options, simulation ports and formal input preparation. The coordinator
prepares a separate copy for the prover while the seed workers route the
original design. After selection, the packer reads the winning configuration
while the engine prepares the routed netlist. Icarus can compile the comparator
as soon as the gate model exists. Simulation waits for a successful pack and a
valid bitstream. A failed pack still fails the build even if the proof finishes.

The Build pane counts finished trials in completion order. It shows the timing
result while verification runs and keeps a finished proof pending until the
simulation result is available. Disabling a check keeps its row marked as
skipped during the build.

Two paired tests on the same Windows i7-14700 used the same previous release
and bundled toolchain. The first tested the engine changes. The second tested
the final release with progress events. Each pair used one forced build and
three unchanged repeats per CLI on all 16 designs. The order alternated between
projects and repeats. The second comparison reversed the starting order.
The table sums fresh times and per-project median repeat times in seconds,
including process startup and export.

| Candidate | Previous fresh | Candidate fresh | Faster fresh builds | Previous repeat | Candidate repeat |
|---|---:|---:|---:|---:|---:|
| Overlapping stages | 69.160 | 67.759 | 15 of 16 | 1.514 | 1.534 |
| With live progress | 70.295 | 69.173 | 11 of 16 | 1.511 | 1.541 |

The final comparison saved 1.6% on fresh builds in total. Five fresh builds
took 41–138 ms longer. The sum of median repeat times increased 1.9%. Single
fresh runs vary with system load. Both comparisons reproduced all 88 seed
configurations and the 16 winning bitstreams. Reported clocks, utilization,
simulation verdicts and formal results matched. The checks compared the
synthesis inputs to the prover, gate models, testbenches and simulation logs,
normalizing the run path in Icarus output. They also checked routed
connectivity, artifact digests and exported file contents.

One further run of the installed release used bundled tool discovery and
the same 16 designs. Each of the 48 unchanged builds reproduced the fresh
result. The two rows time the same 64 invocations. The CLI includes startup
and export. Engine time comes from `elapsed_s` in the report.

| Timer | Fresh builds (s) | Unchanged repeats (s) | Fresh divided by repeat | Designs at or above 50× |
|---|---:|---:|---:|---:|
| CLI | 69.078 | 1.503 | 45.97× | 4 of 16 |
| Engine | 68.377 | 0.927 | 73.74× | 15 of 16 |

CLI repeat medians ranged from 60 to 121 ms. This ratio applies to unchanged
inputs. For example, a fresh `acc8_hx1k` build took 3.309 s and reached
161.25 MHz. Its unchanged repeat took 103 ms. The historical fresh build
in the earlier Windows measurements took 100.45 s, giving a 30.35× improvement
on that design across the full series of changes.

### Routed JSON and restore scheduling on Windows

Studio and the native CLI request compact JSON from the bundled nextpnr
writer for every seed. A direct invocation of nextpnr keeps the indented
layout by default. Set `FPGAFLOW_COMPACT_JSON=1` when invoking nextpnr
directly to select the compact layout. Both formats use the same field
order and wire assignments. The writer batches text, formats bit indices
directly and escapes special characters in strings. Earlier tools ignore
the setting.

The engine scans installation metadata while staging project files. Fresh
builds hash independent artifacts in parallel. A restored run writes its
report and prepares its verification receipt concurrently. Other runs can
discover that receipt only after the report has been saved.

On the Windows i7-14700, a paired test compared the previous CLI and
routers with the new CLI and routers in the same isolated toolchain
directory. Each version ran one forced build and five unchanged repeats
for each of 16 designs. The order alternated between projects and between
repeats. The times below include startup and export. The repeat column
sums the per-project medians. The file sizes are the total for the 88
routing trials, in decimal megabytes.

| Version | Fresh builds (s) | Unchanged repeats (s) | Fresh divided by repeat | Seed JSON (MB) |
|---|---:|---:|---:|---:|
| Previous | 67.626 | 1.568 | 43.12× | 153.0 |
| Updated | 67.593 | 1.418 | 47.68× | 104.8 |

The sum of repeat medians fell by 9.6%. All 16 medians improved. Total
fresh time changed by less than 0.1%. Seven fresh builds were faster
and nine were slower, with differences ranging from 370 ms faster to
377 ms slower. The JSON files used 31.5% less space.

All 88 configurations matched byte for byte. Every routed JSON file
matched after parsing and normalizing temporary paths, including the
original wire numbers. The selected bitstreams, clocks, resource use,
gate models, stimulus, simulation and formal results agreed on every
project. All 160 repeats reproduced their respective fresh results.
Separate tests using the standard writer layout on one project per
family reproduced the prior JSON bytes after normalizing temporary paths.

A separate installed run used bundled tool discovery and three repeats per
project. These two timers cover the same 64 invocations. Engine time excludes
CLI startup, report publication and export.

| Timer | Fresh builds (s) | Unchanged repeats (s) | Fresh divided by repeat | Designs at or above 50× |
|---|---:|---:|---:|---:|
| CLI | 67.286 | 1.347 | 49.94× | 8 of 16 |
| Engine | 66.611 | 0.821 | 81.13× | 16 of 16 |

CLI repeat medians ranged from 58 to 119 ms. All 48 repeats matched the
corresponding fresh result. A separate test changed a value in a restored
netlist without changing its length or modification time. The original
netlist stayed intact. Reuse rejected the altered copy, a full rebuild
reproduced the original circuit, and the following repeat verified.

Two additional 100 MHz designs still missed timing at 53.99 MHz for
`acc8s_u4k` and 82.56 MHz for `crc8_u2k`. Neither published a verified
receipt. The Fast build of `uart_lp1k` still met its target at 103.61 MHz.
All three passed simulation and formal checks. See [additional carry placement
trials](#additional-carry-placement-trials-on-windows) for the later timing results.

### Checking compact output in the Windows bundle

A Windows bundle can pass a functional test with older, indented
nextpnr writers. The release workflow now builds one example per family
and checks the synthesis netlist, every successful seed and the selected
netlist in the staged toolchain. It also verifies a repeat into the same
output directory. Run this check locally with

```powershell
python -B scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k acc8_ecp5 acc8_xo2 acc8_lifcl --require-compact-json --same-output --repeats 1
```

The flag checks that the JSON parses, contains modules and occupies a
single line. It also requires the winning export to match the selected
seed byte for byte. The result includes the total bytes in the successful
seed netlists. These checks run outside the build timer. External routers
can still use the usual benchmark without the flag.

A Windows i7-14700 comparison restored the common JSON writer patch
to four locally linked routers. The previous CLI ran both versions with
the same project, options and toolchain path. Each of 23 projects ran
one forced Normal build and three repeats into its populated output
directory per version. The starting version alternated by project.
The repeat times sum the per-project medians. CLI timing includes
startup and export.

| Router writers | Fresh CLI (s) | Repeat CLI (s) | Repeat engine (s) | Seed JSON (MB) |
| --- | ---: | ---: | ---: | ---: |
| Indented | 92.230 | 2.057 | 1.205 | 217.80 |
| Compact | 91.766 | 1.851 | 1.040 | 149.86 |

The seed files shrank by 31.2%. Repeat CLI time fell by 10.0%, with
21 faster project medians. The two slower projects were `ebrw_xo2`
and `uart_lifcl17`. Fresh CLI time differed by 0.5% with just one
sample per project. The ratio between fresh and repeated CLI time was
49.57× in aggregate. Eight individual projects reached 50×.

The check compared all 116 seed configurations byte for byte, parsed
the routed JSON including wire numbers with run-specific pin paths
normalized, and matched the winning bitstreams, utilization, clocks,
simulation counts, verification results and generated gate models.
All 138 restores passed artifact hash and export comparisons.

### First repeat into an existing Windows export directory

On this Windows installation, the first open of a previously copied
netlist could take longer than reading all its bytes. For a native build
eligible for reuse with `--out`, the CLI now opens prior exports read-only
while the build worker runs. It skips missing outputs, read-only files,
offline files and reparse points. It keeps no handles, bytes or metadata
from this step. Export still compares the live contents and preserves the
original overwrite order for hard links. A copy error now returns status
4 if the build passed. A pre-existing nonzero build status takes priority.

On the i7-14700, both releases used the same tools and Normal settings.
Each of the 23 projects had a forced build and six repeats per release in
separate temporary roots. Each repeat exported to the same directory as
its own forced build. The starting release alternated by project and by
repeat. These are CLI times in seconds, including startup and export.

| Measurement across 23 projects | Previous | Updated |
| --- | ---: | ---: |
| Fresh builds | 92.479 | 93.381 |
| First repeat | 2.590 | 1.753 |
| Later repeats, sum of project medians | 1.782 | 1.753 |
| All six repeats, sum of project medians | 1.817 | 1.750 |

First repeats took 32.3% less time, with all 23 improving. Later medians
improved by 1.6% overall, with 15 faster and eight slower. Fresh builds
skipped the new preparation and took 1.0% longer in this comparison.
The updated CLI took 53.27× as long to build from scratch as to do the
first repeat. Ten projects reached 50× individually on that repeat and
12 reached it on the later medians. The engine alone took 92.173 s fresh
and 1.024 s on the first repeats. The export optimization did not speed
up the engine.

The largest swings on fresh builds led to four additional pairs per
project for `crc8_lfd2nx`, `fir_lfd2nx` and `acc8_lifcl`. Summed CLI
medians were 17.79 s before and 17.82 s after. This experiment did
not establish an improvement on new builds.

All 116 seed configurations and winning bitstreams matched. The runs
also agreed on timing, utilization, netlist connectivity, generated
Verilog, test stimuli and simulation counts. All 276 restores passed
artifact hash and export checks.

Run the benchmark with a populated export folder to see both intervals.
It retains the fresh export separately and populates the repeat folder
from it. The paired measurements above used the original folder directly.

```powershell
python -B scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k acc8_ecp5 acc8_xo2 acc8_lifcl --same-output --repeats 6 --require-compact-json
```

### Repeats with a full build history on Windows

Studio and the native CLI retain up to 20 build directories. The engine
chooses the oldest directories before creating the next one. It removes
them while preparing the sources, then waits for cleanup before looking
up a previous result. Cleanup also finishes if staging fails.

On the same Windows machine, the previous and updated CLIs both used
the compact routers. Each built `acc8_hx1k`, `hip_mac_up5k`, `acc8_xo2`,
`uart_ecp5` and `acc8_lifcl` in separate temporary roots. Each project
had a forced build and 35 repeats into its existing output directory.
The starting CLI alternated after each pair. The table sums per-project
medians for repeats 2–19 and 21–35, excluding the first export overwrite
and the first removal of a fresh run.

| History | Previous CLI (ms) | Updated CLI (ms) | Previous engine (ms) | Updated engine (ms) |
| --- | ---: | ---: | ---: | ---: |
| Filling | 397.5 | 394.3 | 235.2 | 231.9 |
| Full | 422.8 | 410.3 | 256.4 | 242.2 |

With a full history the CLI took 2.9% less time and the engine took 5.5%
less time. Four projects had faster CLI medians. The fifth changed by
less than 0.1 ms. All 360 runs passed the directory count, route,
verification, artifact checksum and export checks.

A final check of the installed release used all 23 projects with a
separate run root per project, one forced build and five repeats into
the same export directory. Summed CLI time was 91.627 s fresh, 2.717 s
for the first repeat and 1.869 s for the per-project repeat medians.
That is 33.72× for the first repeat and 49.02× for the medians. Nine
projects reached 50× end to end. Inside the engine, the corresponding
fresh and median totals were 90.678 s and 1.050 s (86.35×). All 23
projects reached 50× for this narrower measure. All 116 seed results
matched the comparison builds and all 115 restores passed the checksum
and export checks. These ratios describe unchanged projects only.

### Preparing simulation models before flattening

Native builds now run Yosys `opt_clean` on the primitive models after
`proc`, before copying their logic into each instance. The routed top
is excluded. The script temporarily protects named wires and preserves
existing `keep` attributes. It removes its temporary settings before
flattening. The synthesis, routing and proof scripts are unchanged.

The initial experiment removed named wires even when every output
sample matched. The revised version was compared with the original on
`acc8_hx1k`, `acc8_xo2`, `hip_mac_up5k`, `fir_lfd2nx` and `uart_ecp5`.
The Icarus harness compared the named wires and registers in both debug
models at each testbench sample, including reset and warm-up. It also
replayed UART with configuration held steady. All 189,708,000 sampled
bits agreed, including X and Z. Generated internal temporary names were
excluded. The five release models matched those tested files exactly.

In five alternating pairs per saved design, summed median model generation
time fell from 1.8255 s to 1.7231 s (5.6%). Each run regenerated both
Verilog files and checked their hashes against the corresponding version.

The Windows i7-14700 ran a separate comparison with 23 projects and
both releases using the updated export code. Each project had one
forced build and four repeats per release. The starting release
alternated by project and by repeat. Model and compile intervals
start at the modification time of `post_route.json` and end at the
model or compiler log. These intervals overlap packing and proof.
CLI wall time includes startup and export.

| Total across 23 projects | Previous (s) | Updated (s) |
| --- | ---: | ---: |
| Verification netlist to simulation models | 9.775 | 9.138 |
| Verification netlist to compiled testbench | 14.434 | 13.904 |
| Complete fresh builds | 90.593 | 90.754 |
| First repeats | 1.726 | 1.770 |
| Later repeats, sum of project medians | 1.758 | 1.759 |

Model generation took 6.5% less time overall. Only `acc8_lifcl` and
`ebrw_xo2` took longer for that step. Fresh build time was 0.18%
higher in this comparison. A first repeat was 51.27× faster than a
fresh build across the suite. Eleven projects reached 50× individually
on the first repeat and 12 on the later medians.

The checks matched all 116 seed configurations, winning bitstreams,
timing, resource use, verification results, generated stimuli and
simulation counts. The two automatic comparators agreed on 632,000
four-state output samples including reset and warm-up. The public
signal declarations matched across the debug models. The order of
internal assignments and generated Verilog can change. Use
`--compare-gates` with a baseline for functional replay. The stricter
`--compare-netlists` also requires identical generated Verilog bytes.
All 184 restores passed the checksum and export checks.

### Direct ABC9 launches on Windows

`patches/yosys/0013-launch-bundled-abc9-directly.patch` starts the bundled ABC
executable directly from Yosys on Windows. The original command path remains
available for external ABC commands and launch failures. The Windows packaging
script strips unneeded symbols from Yosys (34,080,392 to 27,401,332 bytes in
this build). ABC itself stayed unchanged. Profiling found ABC9 was the longest
pass in 15 of 16 examples.

The following comparison alternates installed and candidate binaries at the
same tool path, forces a rebuild in a separate temporary folder, and leaves
the target, effort, and routing seeds fixed. The second round reverses each
pair and runs `-V` outside the timer before measuring each version to reduce
the cost of replacing the executable. Each row sums 20 designs in seconds.
Synthesis includes preparation up to the synthesis log timestamp. Wall time
includes CLI startup, verification and export.

| Run | Synthesis before | After | Wall before | After | Lower wall time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Alternating | 18.819 | 17.744 | 76.571 | 74.502 | 12/20 |
| Reversed and warmed | 17.284 | 16.904 | 75.127 | 74.208 | 12/20 |
| Combined | 36.103 | 34.649 | 151.699 | 148.709 | 24/40 |

Synthesis time fell 4.03% overall and wall time fell 1.97%. Individual
runs varied, including a 0.69% increase in repeat time in the warmed round.
All 208 paired seed results, chosen routes, utilization, simulation counts,
checksums and verdicts matched. Synthesis JSON, formal JSON and the three
generated Verilog files were byte-identical within each pair. Each round
verified 18 designs. The two 100 MHz controls still missed timing at
59.57 MHz (`acc8s_u4k`) and 84.88 MHz (`crc8_u2k`), with simulation and
formal checks passing. The 72 restores of verified builds also passed
route, receipt and artifact digest comparisons.

`python tests/yosys/compare_abc9.py ORIGINAL CANDIDATE` checks mapping and
failure handling. A separate Windows fixture with 1,000 stdout lines, a
stderr marker and exit code 23 preserved all output and the child error.
An installation path containing a literal `%PROJECT_TAG%` worked with the
direct launch even with that variable defined in the environment. The old
shell path expanded the name and failed.

A separate installation check ran 16 examples with three unchanged repeats
per example using `scripts/benchmark_native.py --same-output --require-compact-json`.
All verified. The CLI total was 53.386 s fresh and 1.216 s for the sum of
repeat medians (43.90×). The engine alone took 52.697 s and 0.693 s (76.07×).
These ratios measure verified reuse and do not apply to fresh synthesis.

### ABC mapper setup on Windows

The Windows builder applies `patches/abc/0001-reduce-mapper-setup.patch` to
its temporary ABC source copy. The four-input lookup table now uses two
byte lookups per permutation. It visits phases and permutations in the
original order so ties still select the same implementation. The minimum
initial capacity of a SAT solver falls from 50,000 to 4,096 variables.
Larger problems still grow the solver as needed.

Before installation, the builder links `tests/yosys/check_abc.cpp` against
the same library as the mapper. It compares the SHA-256 of the 327,680
bytes of canonical functions, phases, permutations and class numbers with
the tables from unmodified ABC `6c5104934c90`. The test also checks
satisfiable and contradictory assumptions on implication chains up to
131,100 variables, checks every model bit and reuses the solver after
restarts.

Replaying eight ABC9 scripts from iCE40, ECP5, MachXO2 and Nexus designs
took 3.246 s before and 3.061 s after, a 5.7% reduction in the sum of
per-design medians over five alternating trials. Each run passed ABC
equivalence. The mapped files matched byte for byte after excluding
the generated timestamp in the footer.

The full CLI comparison used the same executable path, ran the mapper's
version command outside the timer and reversed the order in the second
round. Each row sums 20 forced rebuilds. Synthesis includes preparation
through the timestamp of the synthesis log.

| Round | Synthesis before (s) | After (s) | Wall before (s) | After (s) |
| --- | ---: | ---: | ---: | ---: |
| Alternating | 17.072 | 16.836 | 75.390 | 75.140 |
| Reversed | 17.086 | 16.410 | 75.265 | 73.828 |
| Combined | 34.158 | 33.246 | 150.655 | 148.968 |

Synthesis time fell 2.67% overall and improved in 33 of 40 pairs.
Wall time fell 1.12% overall and improved in 22 of 40 pairs. Other
stages varied enough to obscure the gain on individual builds.

All 208 paired routing trials, selected seeds, timing, utilization,
simulation and formal outcomes, bitstream digests and verdicts matched.
Both synthesis JSON files and all three verification Verilog files were
byte-identical within each pair. Each round verified 18 designs. The two
100 MHz controls still missed timing at 59.57 MHz (`acc8s_u4k`) and
84.88 MHz (`crc8_u2k`). All 72 restores passed route and artifact checks.

The standalone `tests/yosys/compare_abc9.py` test also matched netlists,
commands and error handling. On Windows, run it with a space-free temp
path. Yosys interpolates the directory into its ABC9 commands. Studio
and the native CLI use the short Windows alias when one exists.

After installation, 16 fresh builds and all 48 repeated exports verified.
The CLI took 51.203 s fresh and 1.175 s for the sum of repeat medians
(43.59×). The engine alone took 50.597 s and 0.682 s (74.22×).
These ratios describe verified reuse on unchanged inputs.

### Native worker startup and verification on Windows

Standalone placement, packing, timing and verification commands use redirected
streams without allocating a Windows console. The engine keeps the existing
hidden console for synthesis and other commands that can launch additional
tools, including the user simulation path. The same cancellation and timeout
checks apply in both cases.

For post-route simulation, the last step of Yosys `opt -fast` already cleans
the design. The engine writes the interactive Verilog model at that point,
then purges dead aliases before writing the comparison model. For iCE40 logic
cells the first formal comparison keeps flip-flops intact during optimization.
It still folds combinational logic to a fixed point, checks the entire circuit,
pairs registers and verifies all outputs, clocks and next-state bits. If the
registers cannot be paired, the engine retries with full normalization and
the original aliases. It can read the normalized models in parallel when
the combined files fit in 32 MiB and the existing CPU and memory checks allow
parallel normalization.

In separate process traces the console host count fell from 24 to 3 for
`acc8_hx1k` and `hip_mac_up5k`, from 12 to 3 for `acc8_ecp5`, and from 13
to 3 for `crc8_xo2` and `acc8_lifcl`. These counts come from sampling child
processes during the builds. The timing comparison below ran without tracing.

The Windows i7-14700 ran one pair of forced Normal builds for each of 21
projects, alternating which release ran first. Each release used the same
bundled tools and ran all 128 routing seeds. The first row includes CLI
startup and export. The other rows use file timestamps from completion of
the routed JSON file and include any time spent waiting. Those intervals
overlap.

| Total across 21 projects | Previous (s) | Updated (s) | Time saved |
|---|---:|---:|---:|
| Full build | 88.384 | 86.390 | 2.3% |
| Routed JSON to Verilog model log | 11.641 | 10.915 | 6.2% |
| Routed JSON to formal log | 26.264 | 24.134 | 8.1% |

The 16 regular projects took 67.619 s before and 66.470 s after. The five
additional designs took 20.765 s and 19.921 s. Nineteen builds finished
earlier. `crc8_ecp5` took 44 ms longer and `fir_up5k` took 106 ms longer.
With one pair per design these measurements include run-to-run variation.

Every pair matched on seed configurations, selected bitstream, timing,
netlists, simulation models and verification results after accounting for
temporary paths. Both releases passed simulation and formal checks for all
21 designs. Two still missed 100 MHz, `acc8s_u4k` at 59.19 MHz and
`crc8_u2k` at 82.56 MHz. Neither received a verified receipt.

For all 11 iCE40 designs the proof also ran separately with both
normalization methods on the same input files. Five produced identical
SAT inputs. For the other six, independent SAT comparisons proved that
the two methods produced equivalent transition functions for both the
synthesized and routed circuits.

After installation the CLI discovered the bundled toolchain and built
each of the 16 regular projects from scratch, then repeated each build
three times with unchanged inputs. All 48 repeats matched the fresh
results. The table divides total fresh time by the sum of per-project
median repeat times. CLI medians ranged from 56 to 107 ms. The engine
timer excludes startup, report publication and export.

| Timer | Fresh builds (s) | Unchanged repeats (s) | Fresh divided by repeat | Designs at or above 50× |
|---|---:|---:|---:|---:|
| CLI | 65.561 | 1.340 | 48.93× | 7 of 16 |
| Engine | 64.900 | 0.810 | 80.11× | 16 of 16 |

### Overlapping configuration checks on Windows

When the randomized check reaches enough unknown outputs to account for
25% of all expected samples, a second simulation can start with the
configuration inputs held at zero. The trigger also requires a known
comparison and no mismatches so far. Both simulations share one time
limit. A late failure in the first check discards the second run. A failure
in the second check still fails verification. Each successful run must now
account for every expected output bit after reset and warm-up, including
unknown samples.

This optimization requires an input named `mode`, `cfg` or `config` and at
least two logical CPUs. If a source contains a dollar sign or a backtick,
or the engine cannot read a source, it keeps the checks sequential. The
testbench comparison recognizes the specific observer with its calculated
threshold and checks the remaining stimulus and comparison code as before.

One paired run used the same Windows tools and Normal effort for both
versions, alternating which ran first. The configuration group covered the
UART examples for ECP5, MachXO2, MachXO3, MachXO3D, LIFCL, LIFCL17, LFD2NX,
LP1K, UP3K, UL1K and U1K. The controls were `acc8_hx1k`, `crc8_ecp5`,
`acc8_lifcl`, `ebrw_xo2` and `hip_mac_up5k`. The simulation window is the
elapsed time between the last write to `check_compile.log` and the final
check log. Fresh time covers the entire forced CLI build.

| Group | Simulation window before / after (s) | Fresh before / after (s) |
|---|---:|---:|
| 11 UART projects | 7.957 / 6.500 | 44.176 / 42.814 |
| 5 controls | 2.143 / 2.077 | 15.578 / 16.071 |

The simulation window shrank on all 11 UART projects, by 18.3% in total.
Nine fresh builds were faster, reducing the group total by 3.1%. The five
control builds took 3.2% longer in this run. None triggered a second check.

Across the two groups all 88 seed configurations, bitstreams, simulation
counts and timing results matched. The UART runs each recorded 6,676 known
and 9,116 unknown samples, then 15,792 known samples with configuration
held at zero. All simulations and formal checks passed. Eight UART projects
met timing. The other three missed 100 MHz in both builds, at 58.87 MHz
for UP3K, 56.62 MHz for UL1K and 58.50 MHz for U1K. An independent replay
compared all 256,000 four-state output bits of the eight verified UARTs,
including reset and warm-up. All matched.

To compare verified examples with an earlier CLI using the same toolchain,
run

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe uart_ecp5 uart_xo2 uart_lifcl uart_lp1k --baseline path/to/previous/fpgaflow.exe --compare-netlists --compare-gates --same-output --repeats 1
```

### Four-state lookup tables for automatic simulation

[Yosys patch 0012](../../patches/yosys/0012-emit-simulation-lookup-tables.patch)
lets the native simulation script opt into shared Verilog user-defined
primitives. The script sets `fpgaflow.sim_luts` immediately before generating
the private `gate_check.v`. Earlier Yosys versions ignore the scratchpad key.
The interactive `post_pnr.v` is already complete at that point. Synthesis,
placement, routing and the separate formal proof use their usual inputs.

Only an unsigned index of one to four bits selecting a single bit from a
fully defined constant table of exactly the corresponding size is eligible.
Known constant inputs select rows at generation time. All dynamic inputs
remain, even if two rows have the same value. An unknown or floating
address bit must still produce X. Other expressions use the normal writer.

The fixture in [compare_sim_luts.py](../../tests/yosys/compare_sim_luts.py)
drives all 256 four-state combinations of four address bits, compares the
original model with two optimized models in one simulation and checks
fallbacks for signed indices, unknown data and other unsupported cases.

```powershell
python -B tests/yosys/compare_sim_luts.py PREVIOUS_YOSYS UPDATED_YOSYS
```

On a Windows Core i7-14700, an isolated test regenerated both models,
compiled the testbench and ran the primary 2,000-cycle comparison on
eight saved designs. Three pairs per design alternated the starting
version. Summed project medians fell from 9.558 to 8.836 s. The two
versions generated byte-identical interactive models. The eight designs
were `acc8_hx1k`, `acc8_ecp5`, `acc8_xo2`, `acc8_lifcl`, `crc8_ecp5`,
`fir_up5k`, `uart_ecp5` and `fir_lifcl`.

For the end-to-end comparison, both releases used the same toolchain
directory and device data. The test alternated the first executable by
project and reversed the order for the second round. The full set included
the eight designs above plus `crc8_xo2`, `uart_xo2`, `crc8_hx1k`,
`crc8_lifcl`, `fir_ecp5`, `ebrw_xo2`, `hip_mac_up5k`, `uart_lifcl`,
`acc8_lfd2nx` and `fir_lfd2nx`.

The table sums 36 pairs of forced Normal builds. The simulation interval
starts at the compile log and ends at the last simulation log. The
longer interval starts at `post_route.json` and includes model generation
and compilation. Both overlap the separate proof. Some early runs also
overlapped a background compile.

| Measurement | Previous | Updated | Reduction | Faster pairs |
| --- | ---: | ---: | ---: | ---: |
| Icarus compile | 7.945 s | 7.131 s | 10.2% | 31 |
| Simulations including any wait for packing | 22.730 s | 20.664 s | 9.1% | 30 |
| Routed model through simulation | 46.732 s | 43.881 s | 6.1% | 29 |
| Full fresh CLI build | 149.921 s | 147.225 s | 1.8% | 23 |

Across both rounds, 14 of 18 projects had a lower average fresh CLI time.
The largest average increase was 0.153 s on `crc8_xo2`.
The compiled simulation programs occupied 24.5% less space in total.
The full builds varied with background load. Each pair matched on
synthesized circuits, timing, bitstreams, testbenches, interactive Verilog
and all seed configurations (176 trials per version). Direct gate-to-gate
replay matched across 1,064,000 output bits including warm-up and stable
configuration runs. All 144 unchanged repeats reproduced their fresh
results and passed the artifact and export checks.

### Shorter wire names in the automatic simulation model

The interactive Verilog model `post_pnr.v` keeps its internal signal names
for the waveform viewer and user testbenches. After writing that file the
native engine purges dead aliases and runs `rename -hide w:*` on the private
copy used by Icarus. This gives the Verilog writer short names for internal
wires. The pass skips module ports and leaves cell names alone. The change affects
`gate_check.v` and the program compiled from it. It does not change the
synthesis inputs, routed design, simulation stimuli or formal proof.

The test used saved routed circuits from ten projects on Windows. Each
pair regenerated the Verilog models with Yosys, compiled the same RTL
and testbench with Icarus, and ran VVP for 2,000 cycles. The table shows
the medians of three runs per version, alternating which ran first.
The last column includes generation, compilation and execution. Total
times sum per-project medians. This experiment excludes unrelated stages
of the build.

| Project | Icarus compile before / after (s) | Simulation path before / after (s) |
| --- | ---: | ---: |
| acc8_hx1k | 0.178 / 0.153 | 1.051 / 1.013 |
| acc8_xo2 | 0.203 / 0.190 | 1.387 / 1.368 |
| acc8_lifcl | 0.201 / 0.178 | 1.114 / 1.082 |
| crc8_ecp5 | 0.201 / 0.178 | 1.264 / 1.220 |
| fir_ecp5 | 0.291 / 0.226 | 1.575 / 1.478 |
| ebrw_xo2 | 0.135 / 0.134 | 0.696 / 0.695 |
| rv32i_xo3 | 0.422 / 0.301 | 2.090 / 2.123 |
| rv32i_ecp5 | 0.555 / 0.369 | 2.951 / 2.810 |
| rv1_ecp5 | 1.357 / 0.620 | 5.488 / 4.742 |
| multi_rv2_ecp5 | 4.849 / 1.563 | 14.737 / 13.133 |
| Total | 8.393 / 3.912 | 32.352 / 29.664 |

Icarus compilation took 53.4% less time. The whole simulation path
took 8.3% less time. Generation and VVP execution varied with other work
on the machine. The simulation path for `rv32i_xo3` took 0.034 seconds
longer despite a shorter compile. Both versions produced identical
interactive netlists and simulation counts on each run.

A separate Windows comparison used the previous and updated CLI with the
same toolchain. Each project ran one forced Normal build and one unchanged
repeat per version, alternating which version went first. The ten automatic
Verilog files totaled 6.876 MB, down from 25.626 MB. Fresh build times
totaled 117.099 seconds, down from 122.184 (4.2%). Four builds finished
sooner. The other six took 9 to 365 ms longer. The machine was also running
other work during part of the test, so these are single-pair observations.
The biggest improvement was on `multi_rv2_ecp5`. The build fell from 51.488
to 48.385 seconds, with the same 93.70 MHz clock. The CLI reported 4.0
seconds for compilation and simulation, down from 7.8 seconds.

The interactive models and winning bitstreams matched byte for byte.
The comparison checked all 44 routed netlists and seed configurations,
timing, utilization, formal results and simulation stimuli. The usual
RTL checks counted 183,734 known and 1,822 unknown output bits on each
version, with no mismatches on known bits. To also cover warm-up cycles
and unknown values, Icarus drove both versions of each gate model with
the same inputs for all 2,000 cycles. All 188,000 output bits matched,
including the distinction between X and Z.

To compare automatic simulation models, use `--compare-gates`. The
separate `--compare-netlists` option requires byte-identical Verilog even
for the private model, so it will flag this intentional change in names.

```powershell
$env:FPGAFLOW_TOOLCHAIN = (Resolve-Path gui/target/release/toolchain).Path
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe rv32i_ecp5 acc8_xo2 acc8_lifcl acc8_hx1k crc8_ecp5 rv32i_xo3 fir_ecp5 ebrw_xo2 rv1_ecp5 multi_rv2_ecp5 --baseline path/to/previous/fpgaflow.exe --compare-gates --repeats 1 --same-output
```

### Source staging and compact synthesis output on Windows

The native CLI and Studio hash the bytes in the run directory. On Windows,
the engine keeps up to six newly written source or constraint files open
through that step. It rewinds each handle and reads the staged bytes for
the content hash and dependency checks. Closing the files can overlap a
lookup and restore. It completes before synthesis starts or the engine
returns a result. Larger files, read-only source files and additional files
use the ordinary file operations. The checks for missing dependencies,
changed toolchains and damaged artifacts remain in place.

Yosys patch 0006 separates indentation from string data. It writes literal
JSON tokens directly and reuses the text for repeated signal identifiers.
Studio and the native CLI request compact JSON from the synthesis tool.
A standalone invocation retains the usual indentation unless
`FPGAFLOW_COMPACT_JSON=1` is set. AIG output keeps the annotated format
in either mode. Earlier synthesis tools ignore the setting.

To compare the two writers directly, use two matching installations of
Yosys 0.70, one built before the patch and one after it. The test checks
the default layout byte for byte, including AIG models. It compares the
compact form with the same ordered JSON data, including escaped strings,
string parameters that look like bits, signed ports and memories.

```powershell
python tests/yosys/compare_json.py path/to/previous/fpgaflow-synth.exe path/to/updated/fpgaflow-synth.exe
```

The paired comparison used the same 16 projects as the earlier Windows
restore tests. It ran one forced Normal build and five unchanged builds
per project per release. The releases alternated order between projects
and repetitions. The same toolchain path was used for both releases.
The repeat column sums the median for each project.

| Version and timer | Fresh (s) | Repeat (s) | Fresh divided by repeat | Projects at or above 50× |
|---|---:|---:|---:|---:|
| Previous CLI | 65.304 | 1.387 | 47.09× | 6 of 16 |
| Updated CLI | 64.595 | 1.304 | 49.55× | 7 of 16 |
| Previous engine | 64.590 | 0.828 | 78.05× | 16 of 16 |
| Updated engine | 63.797 | 0.717 | 88.99× | 16 of 16 |

The sum of median end-to-end repeat times fell by 6.0%. Thirteen designs
improved. The medians for `crc8_ecp5` and `fir_ecp5` each increased
by about 4 ms. The change for `uart_ecp5` was under 1 ms. The engine
alone saved 13.4% on repeats. Fresh builds took 1.1% less time overall,
with 11 of 16 faster in a single pair per design. These measurements
depend on filesystem activity, process startup and the circuits tested.

The 16 synthesis netlists went from 15,625,731 to 9,313,691 bytes
combined, a 40.4% reduction. Each parsed synthesis netlist matched its
previous version. All 88 seed configurations matched byte for byte and
the routed netlists retained their connectivity and metadata after
normalizing run paths and wire identifiers. All 16 winning bitstreams,
clock estimates and verification results matched. All 160 unchanged
builds reproduced the corresponding fresh results and artifact hashes.

Formal comparison passed. Each simulation checked 2,000 cycles and found
no mismatches on known outputs. Both UARTs had 57% unknown RTL output
samples and passed the additional check with configuration held at zero.

A separate run used the installed CLI with automatic tool discovery. It
ran one forced Normal build and three unchanged builds on each of the
same 16 projects. All 48 repeats matched their fresh builds. End-to-end
repeat medians ranged from 52.3 to 97.5 ms.

| Timer | Fresh (s) | Repeat (s) | Fresh divided by repeat | Projects at or above 50× |
|---|---:|---:|---:|---:|
| CLI including startup and export | 64.048 | 1.237 | 51.77× | 8 of 16 |
| Engine | 63.344 | 0.704 | 89.92× | 16 of 16 |

Both comparisons divide a fresh build by an unchanged repeat of the same
version. The 49.55× and 51.77× measurements illustrate how the overall
ratio varies across runs. They do not measure the speedup of a fresh
build over the previous release.

A separate file-input test on a copy of `hip_mac_u4k` changed one RTL
output bit and then exchanged two pin assignments. Each edit preserved
the original file size and modification time. Both triggered new builds
with distinct bitstreams. The pin change matched a forced rebuild.
Changing a byte in that run's saved `synth.json` also triggered a rebuild.
It reproduced the forced result and the next unchanged run restored it.

Switching from Normal to Fast on `crc8_hx1k` restored seed three in
69 ms. The `acc8_lp4k` switch reused synthesis and ran four Fast seeds
in 2.56 s because the Normal winner was seed eight. Both switches matched
forced Fast runs. In both presets, `acc8s_u4k` and `crc8_u2k` still
missed 100 MHz at 59.57 and 83.19 MHz respectively. Neither miss produced
a verification receipt. These checks used static timing and simulation,
with no hardware programming.

### Comparing Normal and Fast on Windows

A release check on the i7-14700 covered the 13 designs from the allocator comparison plus
`hip_mac_up5k`, `hip_mac_up3k` and `hip_mac_u4k`. Each ran a forced Normal build, two unchanged
repeats, a switch to Fast and a forced Fast build. All 80 runs passed simulation and formal
checks and met timing. Every switch matched its forced Fast control in selected seed, bitstream
digest, timing, utilization and verification. Nine designs reused the winning route. The other
seven reran placement and routing. The switches took 24.08 seconds in total and the forced
Fast builds took 70.41 seconds. Normal builds took 81.14 seconds in total. The sum of the
per-design median repeat times was 2.94 seconds, a 27.6× speedup for these unchanged builds.
The benchmark includes CLI startup and output export.

### Repeating a native build into the same output folder

Each worker reads one saved artifact, checks its size and SHA-256, and writes the verified bytes
to a new run directory. This bounds the number of live file buffers by the worker count. A failed
restore removes the files created by that attempt before the build continues.

When a native export encounters existing files, it compares the eligible destinations in bounded
chunks. Identical writable regular files with matching permissions keep their modification times.
A difference, read error or symlink falls back to the ordinary copy path. The sequential path
compares each destination immediately before its turn so that hard links see earlier writes.
The report still records this run's paths and elapsed time.

The paired Windows test used the same toolchain, 16 designs and one forced Normal build per
design per executable. Each design then ran three alternating pairs per destination type, with
a log open in the export folder. A populated folder started with the complete fresh export.
The repeat columns below sum per-design medians in seconds. CLI wall time includes startup
and export. Engine time excludes both.

| Run | Previous CLI | Updated CLI | Updated engine |
|---|---:|---:|---:|
| Fresh | 89.856 s | 89.361 s | 88.380 s |
| Unchanged, populated folder | 3.716 s | 1.773 s | 0.886 s |
| Unchanged, new folder | 1.680 s | 1.648 s | 0.882 s |

Populated-folder repeats improved on all 16 designs, by 1.81× to 2.38× (2.10× overall).
New-folder repeats improved on ten. The updated CLI took 50.39× less time in aggregate to
repeat builds into populated folders than to build from scratch. Seven individual designs reached
50× there. The fresh times differ by under 1%, with just one fresh sample per design.
Both executables produced matching netlists, bitstreams, routes, timing and simulation counts.
All 192 repeated runs were checked against their receipts and exported files.

To exercise a populated output folder with the benchmark driver, run for example

```sh
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k uart_ecp5 --same-output --repeats 3
```

Omit `--same-output` for a different export folder per repeat. A baseline supplied with
`--baseline` is a fresh reference. To measure both versions' repeats, run each as the candidate.

### Winning netlist and output comparisons on Windows

The native engine reads the selected seed once. It saves those exact bytes
as `post_pnr.json` for Studio while it creates the private verification
input `post_route.json`. The latter keeps the `ROUTING` attribute keys with
empty strings. This preserves Yosys identifier ordering without copying
the physical paths into another file. Studio, raw exports and per-seed
netlists retain complete physical routes. The simulation and proof inputs
still carry the aliases, bit order and initialization values.

A paired Windows test used the 23 projects listed under
[analytical placement](#analytical-placement-on-windows). Both CLIs used
the same tools and Normal effort. Each project had a forced build per
version, then three alternating pairs of unchanged builds into populated
output folders. Fresh and repeat columns show CLI wall time. Repeat times
sum each project's median. File sizes count the private verification inputs
once per project, in decimal MB.

| Family | Fresh before / after (s) | Repeat before / after (s) | Private JSON before / after (MB) |
|---|---:|---:|---:|
| iCE40 | 16.782 / 16.559 | 0.450 / 0.463 | 5.175 / 3.292 |
| ECP5 | 18.345 / 18.124 | 0.396 / 0.393 | 6.777 / 4.465 |
| MachXO2 | 13.997 / 13.737 | 0.364 / 0.381 | 5.057 / 3.355 |
| Nexus | 44.574 / 44.630 | 0.833 / 0.803 | 15.003 / 8.363 |
| Total | 93.698 / 93.050 | 2.043 / 2.040 | 32.011 / 19.475 |

Private netlist size fell 39.2%. Fresh time was 0.7% lower in this run
and repeat time was similar. The updated CLI took 45.6× as long to build
from scratch as to restore the verified result. The engine alone took
91.957 s fresh and 1.182 s on repeats (77.8×), excluding process startup,
final report publication and CLI export.

All 116 seed configurations, winners, bitstreams, gate models and simulation
counts matched. All 138 restores used new run directories with valid file
hashes. On the UART projects 57% of random RTL output samples were unknown.
The additional stable-configuration simulations passed on both versions.
Seven independent gate replays compared 194,000 four-state output bits
including reset and warm-up. The replay uses matching Nexus RAM and
iCE40 multiplier libraries when present.

For an older baseline with full routing strings in the verification copy,
add `--expect-compact-verification` to the netlist comparison. This checks
the expected empty strings only in that private file and requires the
exported winner to match the selected seed byte for byte. The default
comparison remains strict on all files.

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k uart_lifcl hip_mac_up5k --baseline path/to/previous/fpgaflow.exe --compare-netlists --expect-compact-verification --compare-gates --same-output --repeats 3
```

For a populated export folder, the CLI overwrites the initial files through
`flow.json` in order when they differ. It compares the remaining files
concurrently and rechecks later files after the first write, since hard
links can make two names refer to one file. An isolated test on 16 saved
builds alternated the two export functions, with an outdated report and
otherwise matching outputs. After two warm-up rounds, the sum of the
per-project medians over 20 rounds fell from 94.51 ms to 74.66 ms.

### Export to a directory containing a log

A subsequent change scans independent tool directories concurrently and copies independent
outputs in parallel even when the CLI is logging to the same directory. An existing destination
name, including a symlink, keeps the original sequential overwrite order.

For `acc8_hx1k`, `crc8_xo2`, `crc8_ecp5` and `hip_mac_up5k`, the same toolchain was used with
two successive CLI releases. Each design had a forced build per CLI, then four alternating
pairs of repeats with a build log in each export directory. The sum of the four per-design
median repeat times went from 686.4 to 593.3 milliseconds. Every archived file matched its
digest and exported files matched their run directory copies. The 16-design figures above
predate this change.

### Earlier Windows measurements

In a paired comparison on the i7-14700 workstation, the previous and updated Windows binaries
used identical toolchain files and separate temporary directories. For each design, one forced
build per binary was followed by five alternating pairs of unchanged builds with output export.
The comparison checked the receipt, the copied file hashes and the new report against the fresh
result. Across 13 designs the median of the per-design medians fell from 373 ms to 187 ms. The
sum of those medians fell from 4.777 s to 2.598 s. Including the four-seed ECP5 refinement change,
the fresh runs took 77.41 s before and 77.23 s after. The ECP5 accumulator improved from 169.69
to 173.58 MHz. The other 12 selected bitstreams matched byte for byte.

A separate comparison switched each of the same 13 designs from Normal to Fast. Seven could
reuse a winning route. Their median time was 186 ms compared with 5.18 s for a forced Fast
build. The other six reused synthesis and reran routing. Across all 13 the Fast runs took
26.53 s in total, compared with 72.00 s forced. Each matched its forced Fast build in bitstream,
seed results, utilization and verification. For `fir_up5k`, Normal reached 40.04 MHz and both
Fast runs correctly reported a timing miss at 37.95 MHz against a 40 MHz target.
The later DSP profile described below improves this result.

Run the command below to check the smaller seed budget on a selection of designs. It compares
a normal build, unchanged repeats, a switch to Fast, and a forced Fast build. A reduced budget
may miss timing. Both simulation and formal checks must still pass, and a miss must also occur
in the forced control.

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k acc8_ecp5 uart_ecp5 fir_up5k --compare-fast
```

### Expanding a verified search on Windows

With **Seeds** set to **Automatic**, open **Reports**, then choose **Try Normal**
or **Try High** below the route chart. This builds the current project once at
the next effort level. The usual Build command continues to use your saved setting.
The report marks the original measurements under **Compare seeds** and in the
exported HTML and Markdown tables.

In a paired Windows run on 16 designs, both CLIs started with separate Fast
builds and the same installed tools. The previous CLI reused synthesis for the
switch to Normal. The updated CLI also reused 44 of the 88 trial results.
The timings below include launching the CLI and exporting the requested files.
They exclude the initial Fast builds. Each project ran once per condition, with
the order of the two CLIs alternating between projects.

| Normal build | Total for 16 designs |
| --- | ---: |
| Previous CLI after Fast | 52.30 s |
| Updated CLI after Fast | 34.17 s |
| Updated CLI with all stages forced | 66.78 s |

The switch took 34.7% less total time. Individual results varied. For
`hip_mac_up5k` the switch took 1.33 s versus 1.18 s previously. Nine designs
kept the Fast winner. Seven improved their clock frequency with the additional
trials, including `acc8_ecp5` from 169.00 to 173.58 MHz. The ordinary Normal
build achieved the same improvements. All 16 expanded results matched their
forced Normal controls in trial frequencies, selected seed, final bitstream
SHA-256, utilization, simulation and formal verification. The comparison also
checked routed connectivity for each trial, including those retained from Fast.

Use the following command to run an isolated Fast-to-Normal search alongside a
forced Normal control. The test also checks which seed files were actually generated.

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_hx1k acc8_ecp5 acc8_lifcl acc8_xo2 --compare-expansion
```

A final check of the installed release used one forced Normal build and
three unchanged repeats for each of the same 16 designs. All 48 repeats
matched the forced bitstreams, seed records and checksums of the saved files.
The sum of the forced CLI times was 62.661 s. The sum of the per-design
median repeat times was 1.316 s, or 47.60× faster. Six of the 16 CLI cases
exceeded 50×. The engine alone took 61.968 s and 0.744 s respectively
(83.33×). This comparison measures restoration of unchanged builds.
A project edit or an increase in effort can require additional work.

### Preserving Normal trials at High effort

The earlier ECP5 High preset changed seed three on logic designs and changed
all four initial trials on multiplier designs. Either change could discard the
best Normal result. The updated automatic High preset keeps those four settings
and uses the existing High settings on seeds five through eight. A manual
request for eight High seeds selects the same plan. The single-seed and
four-seed High overrides keep their existing settings.

| ECP5 project | Normal (MHz) | Previous High (MHz) | Updated High (MHz) |
| --- | ---: | ---: | ---: |
| `acc8_ecp5` | 173.58 | 169.69 | 173.58 |
| `fir_ecp5` | 136.33 | 132.98 | 136.33 |
| `crc8_ecp5` | 230.52 | 230.52 | 230.52 |
| `uart_ecp5` | 112.42 | 112.42 | 112.42 |

Every expansion matched a separate forced High build, including the bitstream,
simulation, formal check and all eight seed measurements. All sixteen additional
trials retained their previous placement settings and frequencies. The first four
can differ from earlier High releases, so other designs can produce different
bitstreams and clocks. These are tool estimates on the examples.

```powershell
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe acc8_ecp5 fir_ecp5 crc8_ecp5 uart_ecp5 --compare-high
```

### Grouped registers in the automatic simulation model

The bundled Verilog writer combines scalar register updates that have the
same clock edge, enable, synchronous reset, polarity and priority. Each bit
retains its own data and reset value. A single four-state majority primitive
can replace the iCE40 carry expression when its intermediate wires are private
and have no other consumers. Either two known zeros or two known ones settle
the output. All other combinations with an unknown input produce X.

Only the private `gate_check.v` uses these changes. The interactive
`post_pnr.v` is written first. The [writer test](../../tests/yosys/compare_sim_registers.py)
compares 1,024 four-state input combinations and 8,192 clock updates.
It checks opposite polarities, reset and enable priority, asynchronous
fallback, and carry intermediates that must stay visible or shared.

```sh
python -B tests/yosys/compare_sim_registers.py PREVIOUS_YOSYS UPDATED_YOSYS
python -B tests/yosys/compare_sim_luts.py PREVIOUS_YOSYS UPDATED_YOSYS
```

Two Windows rounds each compared 20 forced builds. The first version
alternated by design and the second round reversed that order. All runs
used the same native CLI and routing engines. The intervals below come
from file completion times and include scheduling and waits for parallel work.

| Sum over 40 pairs | Previous (s) | Grouped (s) | Faster pairs |
| --- | ---: | ---: | ---: |
| Compile the simulator | 7.819 | 7.556 | 30 |
| End of compilation to last simulation log | 22.381 | 19.891 | 34 |
| Routed JSON to final report | 48.166 | 45.791 | 33 |
| Full CLI build including export | 151.927 | 149.423 | 26 |

The compiled simulation programs shrank 9.93% in aggregate. The interval
to the last simulation log after compilation fell 11.13%. Full build
time fell 1.02% and 2.28% in the two rounds, or 1.65% overall.

Both versions agreed on all 208 paired seed trials, bitstreams, timing,
functional and formal results. Interactive models were byte-identical.
Side-by-side replay compared 1,144,000 output bits including warm-up and
unknown values, with zero mismatches. All 72 repeat builds passed artifact
and route checks. In both rounds, 18 projects verified. The same two
controls missed their 100 MHz targets, `acc8s_u4k` at 59.57 MHz and
`crc8_u2k` at 84.88 MHz. Both passed functional and formal checks.

### Streaming transition proofs

Studio and the native CLI pass the normalized reference and routed circuits
from Yosys to the verifier over separate pipes. After checking the pairing
and cutting the registers, the verifier sends the combined circuit to
the SAT process with `-f json -`. Diagnostic output remains separate from
the circuit data. The interactive netlists, exported artifacts, structural
checks, SAT obligations and general proof fallback are unchanged.

Each source must fit in 16 MiB to try streaming. A normalized circuit
that exceeds 16 MiB goes through the file reader. The combined circuit
uses a file above 32 MiB. The verifier requires a complete transfer and
a successful process with an explicit SAT success message. A warning
still requires a verbose replay within the original deadline.

Two Windows rounds each ran 20 pairs of forced builds. The first CLI
alternated by project, and round two reversed the order for each pair.
The formal interval runs from the timestamp of `post_route.json` through
completion of `formal.log`. It includes waits for other work. Simulation
and packing run alongside the proof.

| Sum over 40 pairs | Files (s) | Pipes (s) | Faster pairs |
| --- | ---: | ---: | ---: |
| Time to formal result | 39.793 | 35.181 | 40 |
| Time from routed JSON to final report | 48.051 | 47.202 | 25 |
| Full CLI build including export | 146.634 | 146.208 | 23 |

The formal result arrived 11.59% sooner overall. Full builds took 0.10%
longer in round one and 0.68% less time in round two. The combined
0.29% reduction is small relative to run-to-run variation. In the second
round, simulation finished after the proof on all 20 updated builds.
Generating the model took 8.472 s, compilation 3.760 s and simulation
including any wait for packing 11.035 s across those builds.

All 208 paired routing trials, bitstream
digests, timing results, simulation counts, SAT variable and clause counts
and verdicts matched. The same two designs missed 100 MHz, `acc8s_u4k`
and `crc8_u2k`. Both passed functional checks. The other 18 verified
in each round. All 72 repeat builds passed artifact and route checks.

In a separate replay, adding `-dump_cnf` to both versions of the SAT
command produced byte-identical solver input across 16 saved designs
(16,787,394 bytes). Tests also change the data, clock, output, memory
address, write enable and multiplier inputs and require those differences
to fail the proof. With the bundled toolchain installed, run

```powershell
cargo test --locked --manifest-path gui/Cargo.toml --lib engine::transition -- --include-ignored
```

### Smaller transition proofs on Windows

The native engine removes the cell display flag and redundant pin directions
from its private `transition_comb.json`. This file contains only built-in
combinational cells after the engine pairs and cuts all registers. The
public synthesis and post-route netlists keep their original metadata.

The proof still runs both structural checks and full combinational optimization
with `-keepdc`. It skips the flip-flop pass on the cut circuit. Yosys runs
the optimization under `tee -q` so per-cell dumps cannot fill the 16 MiB
capture buffer before the SAT verdict. A successful run with a warning
summary triggers a verbose replay within the original deadline. The engine
requires a successful exit and the explicit SAT success message. Failed
or inconclusive transition proofs still use the general prover.

For the 16 designs in the placement and routing comparison, the private
JSON files totaled 29.38 MB before and 23.76 MB after. Running both proof
scripts with `sat -dump_cnf` on the corresponding files produced byte-identical
DIMACS input for the solver in all 16 pairs. The scripts used
`sat -verify -prove trigger 0 -set-def-inputs miter`. The earlier script used
`opt -full -keepdc` in place of `tee -q opt -full -keepdc -noff`.
The sum of the medians of three alternating proof runs on each saved input
went from 5.40 s to 5.22 s. A single fast optimization pass without full
logic simplification was slower on the suite. On `crc8_ecp5` it increased
the SAT variable count from 14,220 to 256,540.

### Simplifying lookup-table logic before SAT

The reference and routed circuits can implement the same lookup table
with different groupings of multiplexer outputs. A vector multiplexer can
then hide common logic. The native transition checker now flattens the
miter explicitly with `flatten -wb` and maps only `$mux` cells to single-bit
gates before full combinational optimization. This lets Yosys merge
equivalent logic across the two circuits. The explicit flatten also
avoids a redundant expression pass before the multiplexer split.

The proof still checks the input circuits and final miter with
`check -assert`, preserves unknowns with `opt -full -keepdc -noff` and
requires an explicit success from
`sat -verify -prove trigger 0 -set-def-inputs miter`.
If Yosys reports warnings the checker repeats the same passes with
verbose output within the original deadline. The condition for accepting
a pair of register states and the fallback proof are unchanged.

On Windows, each version read the same saved `transition_comb.json` for
each of seven projects. The times below are medians of three runs,
alternating which version ran first. They include process startup, JSON
loading, miter construction, optimization, structural checks and SAT.
They exclude register matching, earlier netlist normalization, simulation
and the rest of the build.

| Project | SAT variables before / after | Proof before / after (s) |
| --- | ---: | ---: |
| acc8_hx1k | 24,562 / 22,172 | 0.277 / 0.272 |
| acc8_xo2 | 2,750 / 313 | 0.323 / 0.266 |
| acc8_lifcl | 424 / 424 | 0.281 / 0.230 |
| crc8_ecp5 | 14,220 / 12,950 | 0.327 / 0.295 |
| rv32i_ecp5 | 56,852 / 46,763 | 0.791 / 0.640 |
| rv1_ecp5 | 161,335 / 62,387 | 2.213 / 1.160 |
| multi_rv2_ecp5 | 292,094 / 110,961 | 8.391 / 2.471 |
| Total | 552,237 / 255,970 | 12.603 / 5.334 |

The sum of the medians improved by 2.36×. Both scripts proved every
original circuit. Inverting the final matched register's data input in
a separate copy of each routed model made the new SAT proof fail on
all seven. The Rust test `sat_proof_compares_all_bits_of_regrouped_muxes`
also checks a valid split from eight bits into two groups of four and
a miswired high bit that changes the next state.

The CLI then ran one forced Normal build per version on ten projects,
alternating which version ran first. The tools, source inputs and seed
settings were the same. The sum fell from 120.870 to 118.775 seconds
(1.7%). Eight builds finished sooner. `crc8_ecp5` took 0.010 seconds
longer and `rv32i_xo3` took 0.481 seconds longer. These are single pairs
on a shared workstation, so small differences can reflect other work.
The formal check runs alongside simulation. On `multi_rv2_ecp5` the
complete build took 51.954 seconds after the change and 52.356 before it.
Both simulations took 7.9 seconds.

Every project passed both verification checks. All 44 routed netlists
and seed configurations matched, and the winning bitstreams, clocks,
utilization, generated gate models, stimuli and simulation counts agreed.
Each version also restored one unchanged repeat of every build. The
repeat commands totaled 3.269 seconds before and 3.152 after.

To compare complete builds, point both executables at the same toolchain.
The following command also checks every seed and the generated gate models.

```powershell
$env:FPGAFLOW_TOOLCHAIN = (Resolve-Path gui/target/release/toolchain).Path
python scripts/benchmark_native.py gui/target/release/fpgaflow.exe rv32i_ecp5 acc8_xo2 acc8_lifcl acc8_hx1k crc8_ecp5 rv32i_xo3 fir_ecp5 ebrw_xo2 rv1_ecp5 multi_rv2_ecp5 --baseline path/to/previous/fpgaflow.exe --compare-netlists --repeats 1 --same-output
```

### Rebuilding after edits on Windows

The native comparison makes a private copy of each project, forces a verified
Normal build, appends a comment to a Verilog file, then builds the edited
project twice. It ends with a forced build of the edited project. The first
build after the edit must run synthesis and simulation. The next build must
restore a fully verified result. The test compares the original and forced
builds for every seed, including connectivity, configurations, winner, clock
and verification results. It also checks the files copied into the edited
build, the simulation counts and the generated stimulus.

```powershell
python -B tests/fpgaflow/compare_incremental.py gui/target/release/fpgaflow.exe --guards
```

The command uses seven representative projects by default. Pass the names in
the table after the CLI path to time all 16 projects across four families.
All times include process startup and export. Each case ran once in the same
order, so the elapsed times include filesystem warming and background work.

| Project | Seeds | Edited (s) | Forced (s) | Unchanged (s) | Forced / edited |
|---|---:|---:|---:|---:|---:|
| `acc8_ecp5` | 4 | 1.714 | 4.817 | 0.115 | 2.81× |
| `acc8_hx1k` | 8 | 1.455 | 3.283 | 0.093 | 2.26× |
| `acc8_lifcl` | 4 | 1.642 | 4.666 | 0.091 | 2.84× |
| `acc8_xo2` | 4 | 1.309 | 3.682 | 0.112 | 2.81× |
| `crc8_ecp5` | 4 | 1.598 | 3.937 | 0.089 | 2.46× |
| `crc8_hx1k` | 8 | 1.549 | 3.301 | 0.084 | 2.13× |
| `crc8_lifcl` | 4 | 1.710 | 4.397 | 0.083 | 2.57× |
| `crc8_xo2` | 4 | 1.488 | 3.114 | 0.090 | 2.09× |
| `ebrw_xo2` | 4 | 2.298 | 3.110 | 0.061 | 1.35× |
| `fir_ecp5` | 4 | 1.851 | 5.065 | 0.103 | 2.74× |
| `fir_up5k` | 8 | 3.026 | 5.927 | 0.095 | 1.96× |
| `hip_mac_u4k` | 8 | 0.810 | 1.713 | 0.051 | 2.11× |
| `hip_mac_up3k` | 8 | 0.816 | 1.552 | 0.059 | 1.90× |
| `hip_mac_up5k` | 8 | 0.864 | 1.713 | 0.061 | 1.98× |
| `uart_ecp5` | 4 | 1.846 | 4.813 | 0.095 | 2.61× |
| `uart_xo2` | 4 | 1.613 | 4.091 | 0.088 | 2.54× |
| Total | 88 | 25.588 | 59.180 | 1.370 | 2.31× |

The suite totals use unrounded times. Across these projects the unchanged
repeat was 43.20× as fast as the forced build. That comparison measures
reuse after a verified build. It does not measure a fresh compile.

All 88 seed configurations and all 16 winning bitstreams matched. The
comment edit left the Yosys output byte-for-byte identical on this set.
Both edited runs agreed with the forced builds on timing, selected seed,
resource use and verification. A source edit that changes the circuit,
source locations in the netlist or other synthesis metadata can require
a complete new build.

The additional tests use one seed on `acc8_hx1k`. An edit to the simulation
branch alone produced 7,932 mismatching output bits. Two attempts both
failed and neither published a verified result. Changing an arithmetic
operation in the actual circuit or corrupting a saved gate model forced
routing. Changing the clock from 100 to 80 MHz and swapping two output
pins each kept synthesis and reran routing. Both matched forced builds
with the new settings. The pin swap produced a different bitstream.
After adding a potential Verilog include of the pin file, a second swap
ran synthesis again. With `FPGAFLOW_NO_CACHE=1`, the same project ran
from scratch without publishing a receipt.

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
  system temporary directory. On Linux and macOS the name ends in the user number. Clearing these directories removes the saved results. A restore copies
  independent files so an edit to a restored artifact cannot modify its source.
- Choose **Rebuild all stages** in Studio or pass `--rebuild` to refresh a result. Set
  `FPGAFLOW_NO_CACHE` to disable both lookup and saving. Use this for build inputs outside the staged
  project or environment-dependent tools the engine cannot track.

## Native timing and verification

For iCE40, the engine runs `icetime` on each successful route. If a measurement is missing, it ranks
all seeds using nextpnr and reports the timing source for the selected route. Other families use nextpnr.
The time shown for a seed includes its timing analysis. With four or more iCE40 seeds, the first
two in each group of four keep the standard placement settings. The remaining trials
normally use criticality exponents of 3 and 4, alternating the order between groups.

When the synthesized top contains SB_CARRY and no SB_MAC16, trials three
and four use LUT cascades at a criticality threshold of 0.6 with ordinary carry
packing. Trial four also uses criticality exponent 3. Trial seven uses exponent
3 without cascades. Trial eight uses a more selective cascade threshold of 0.9
with the default exponent. Fast and the first four trials of Normal and High
use the same options. The engine records the resource class when saving a verified
build so a smaller request can check that the retained options still match.

SB_MAC16 takes precedence over carry logic. Trial three then enables LUT cascades
at a criticality threshold of 0.7 and every fourth trial uses 0.6. Both DSP profiles
also enable carry absorption and LUT duplication. The number of trials stays the
same. The report records the selected seed even for ties.

On selected trials, `--router1-visit-factor` limits the search for alternatives
once the router reaches its destination. Its default is 2. Carry designs
without a DSP block use 1.6 on trial four and 1 on trial eight. Designs
with neither carry nor DSP cells use 1 on trials three, four, seven and
eight. The router keeps its extra allowance for routes with a rip-up
penalty. DSP settings, manual runs with fewer than four seeds and trials
after the first eight keep their previous search settings.

### Carry logic timing on Windows

With the same updated routers, the Windows release CLI ran 11 forced Normal
and six forced Fast builds with each placement policy. The six designs below
used eight seeds in Normal and four in Fast. Only trials 3 and 7 changed in
Normal, and only trial 3 changed in Fast. Each number is the best estimated
frequency in MHz from `icetime`. These are static timing results. No board
measurement was made.

| Design | Normal before | Normal after | Fast before | Fast after |
|---|---:|---:|---:|---:|
| `acc8_hx1k` | 157.85 | 161.25 | 157.85 | 161.25 |
| `acc12_hx1k` | 154.43 | 158.03 | 150.36 | 153.44 |
| `acc8_lp4k` | 108.25 | 108.25 | 104.40 | 106.46 |
| `uart_lp1k` | 102.52 | 103.61 | 96.77 | 103.61 |
| `acc2_lp384` | 113.72 | 113.72 | 113.72 | 113.72 |
| `acc8s_u4k` | 51.77 | 53.99 | 51.66 | 53.99 |

Fast now meets the 100 MHz target on `uart_lp1k`. The `acc8s_u4k` design
still misses that target in both modes. Five Normal controls kept every
configuration and winning bitstream unchanged (`crc8_hx1k`, `crc8_u2k`,
`fir_up5k`, `hip_mac_up5k` and `acc8_ecp5`). Of those, `crc8_u2k` still
misses 100 MHz at 82.56 MHz. Different designs can favor other placements.

All 17 updated runs passed formal comparison and had zero mismatches on
known outputs in 2,000 simulation cycles. RTL produced unknown values for
10% of the output samples on `acc12_hx1k` and 57% on `uart_lp1k`. The
additional UART simulation with configuration held at zero also passed.

### Additional carry placement trials on Windows

The next comparison kept trials one, two, three, five, six and seven as above.
Only trials four and eight changed from the previous release. Each pair used
the same RTL, clock targets, seed counts and bundled tools. In 13 forced Normal
builds and ten forced Fast builds, the following four designs improved in at
least one preset. Frequencies are icetime estimates in MHz.

| Design | Normal before | Normal after | Fast before | Fast after |
|---|---:|---:|---:|---:|
| `acc8s_u4k` | 53.99 | 59.19 | 53.99 | 59.19 |
| `acc8_lp4k` | 108.25 | 111.75 | 106.46 | 106.46 |
| `uart_lp1k` | 103.61 | 106.11 | 103.61 | 105.30 |
| `uart_up3k` | 57.22 | 58.50 | 57.22 | 58.50 |

The other 16 pairs retained identical winning bitstreams. All 114 trials
whose settings stayed the same reproduced their configuration files byte
for byte. Across the 23 pairs, total wall time went from 86.68 s to 86.28 s.
One run per configuration is insufficient to establish a build speedup.

All runs passed formal comparison and simulation of known outputs over 2,000
cycles. The RTL produced unknown values on 10% of output samples for
`acc12_hx1k` and 57% for the UARTs. The additional UART check with configuration
held at zero passed. The 100 MHz target still failed on `acc8s_u4k`,
`acc2s_ul640`, `crc8_u2k`, `uart_u1k`, `uart_ul1k` and `uart_up3k`.
These are static estimates on selected examples. No board was measured.

A separate installed run repeated the 16 verified projects from the
routed JSON comparison. It used one forced Normal build and three unchanged
repeats per design. All 48 repeats matched their fresh results, including
the bitstream, seed results, simulation, formal checks and artifact hashes.
These are sums of the fresh times and the per-project repeat medians.

| Timer | Fresh (s) | Repeat (s) | Ratio | Designs at or above 50× |
|---|---:|---:|---:|---:|
| CLI including startup and export | 68.794 | 1.358 | 50.66× | 7 of 16 |
| Engine | 68.103 | 0.826 | 82.44× | 16 of 16 |

End-to-end repeat medians ranged from 57 to 109 ms. The earlier installed
run measured 49.94× overall. The small difference between the two runs
illustrates why this ratio for unchanged builds should not be treated as
a guarantee for individual designs or as a fresh-build speedup.

Four additional Normal-to-Fast switches reproduced their forced Fast
controls. For `acc8_hx1k` and `acc2_lp384`, restoring the winning route took
90 and 75 ms. The best Normal placement for `uart_lp1k` and `acc8_lp4k` used
seed eight, outside the Fast budget. These switches reused synthesis and
reran routing and verification in 2.78 and 2.87 s. A better Normal result
can therefore increase the cost of switching presets.

### iCE40 placement and routing trials on Windows

The timing optimizer still runs 30 rounds. It keeps the sorted list of nets
and shuffles a copy each round to preserve the seeded search. It recomputes
timing and delay limits after a committed move changes placement. When two
paths reach the same location, the queue keeps one entry and the best known
predecessor. Legality and delay checks still apply.

With the previous routing settings, all eight seeds on 14 iCE40 projects
reproduced the same 112 ASCII configurations and icetime frequencies. The
set included the 12 projects without DSP blocks described below, plus
`fir_up5k` and `hip_mac_up5k`.

A separate instrumented comparison ran three alternating pairs per case
using the original settings. It used seed one on `acc8s_u4k`, `crc8_u2k`,
`acc8_hx1k`, `acc12_hx1k`, `uart_lp1k`, `crc8_hx1k` and `fir_up5k`,
plus seed four on `crc8_u2k`. Each time below sums the eight case medians.

| Measurement | Previous | Updated |
|---|---:|---:|
| Timing updates, delay limits, critical paths and move search | 296.17 ms | 81.02 ms |
| Complete nextpnr process without routed JSON export | 5.494 s | 5.255 s |
| Candidate locations expanded | 27,461 | 9,827 |
| Candidate transitions examined | 354,170 | 147,722 |

The 3.66× improvement applies to the timed sections of the placement
optimizer. The released executables omit the instrumentation.

The next comparison included both the placement change and the new routing
settings. It alternated the build order between the previous and updated
Windows releases. Each design without DSP blocks ran once per version in
Normal and Fast. The six designs below improved in at least one preset.
Values are the best icetime estimates in MHz.

| Design | Normal before | Normal after | Fast before | Fast after |
|---|---:|---:|---:|---:|
| `acc8_lp4k` | 111.75 | 112.27 | 106.46 | 106.46 |
| `acc8s_u4k` | 59.19 | 59.57 | 59.19 | 59.57 |
| `crc8_hx1k` | 213.05 | 215.30 | 213.05 | 215.30 |
| `crc8_u2k` | 82.56 | 83.19 | 82.56 | 83.19 |
| `uart_lp1k` | 106.11 | 106.58 | 105.30 | 105.65 |
| `uart_up3k` | 58.50 | 58.87 | 58.50 | 58.87 |

Both presets kept the same winning bitstreams for `acc12_hx1k`,
`acc2_lp384`, `acc2s_ul640`, `acc8_hx1k`, `uart_u1k` and `uart_ul1k`.
The seven Normal controls covered four iCE40 DSP designs and one design
each for ECP5, MachXO2 and Nexus. All seven reproduced their bitstreams.
Of the 188 paired trials, 146 retained the previous options and reproduced
their configuration files. The other 42 matched independent runs with the
new router settings.

The 24 fresh builds without DSP blocks took 81.96 s before and 80.26 s
after. Including controls, 24 of 31 were faster and total time fell from
107.38 s to 105.34 s. The 1.9% difference is a single paired observation.
Timing and build duration can vary on other designs.

Formal comparison passed in all 31 pairs. Simulation found no differences
in known outputs over 2,000 cycles per build. RTL left 10% of output
samples unknown for `acc12_hx1k` and 57% for the UARTs. The UARTs also
passed a separate check with configuration held at zero. Both presets
still missed 100 MHz on `acc2s_ul640`, `acc8s_u4k`, `crc8_u2k`,
`uart_u1k`, `uart_ul1k` and `uart_up3k`. Those runs stayed unverified.
No hardware measurements were taken.

The installed release ran the same 16 verified designs used in the earlier
restore comparisons. Each design had one fresh Normal build and three
unchanged repeats. The table sums the fresh times and the per-design repeat
medians. All 48 repeats reproduced the fresh bitstreams, individual seed
results, verification outcomes and artifact hashes.

| Timer | Fresh (s) | Repeat (s) | Ratio | Designs at or above 50× |
|---|---:|---:|---:|---:|
| CLI including startup and export | 64.025 | 1.353 | 47.33× | 7 of 16 |
| Engine | 63.346 | 0.809 | 78.29× | 16 of 16 |

End-to-end repeat medians ranged from 56 to 117 ms. The ratio compares
an unchanged build with a fresh build of the same version. Faster fresh
builds reduce that ratio even when repeat times stay the same.

The installed release also reproduced the paired Normal and Fast results
on five designs. The two designs with timing misses, `acc8s_u4k` and
`crc8_u2k`, ran fresh in both modes. For the other three, switching from
Normal to Fast matched a forced Fast build. The switch restored seed
three on `crc8_hx1k` in 78 ms. On `uart_lp1k` and `acc8_lp4k`, the Normal
winner used seed eight. Fast reused synthesis, then reran routing and
verification within its four-seed budget in 2.70 s and 2.55 s.

### Fixed-pin Ultra placement and iCE40 routing on Windows

The comparison below starts with the previous release through common
patch 0017. Patch 0018 changes selected timing-driven HeAP trials with
`--opt-timing` on the Ultra family. It requires at least one fixed I/O
and no movable I/O or DSP cells. With the Studio presets, only trials 3
and 8 changed on the six fixed-pin examples below. The router in patch
0019 counts each displaced wire once and reuses the switch binding.
It keeps the ordinary rip-up cost, including for a switch shared by two
destinations. Replaying 96 placements with the new router alone matched
the configurations and clock estimates from the updated placer.

We compared one forced build per version and case, alternating which
version ran first at the same toolchain path. Phase times sum the workers'
logs. Seeds run concurrently, so the time a user waits is the CLI column.
These totals are a single Windows run and include run-to-run variability.

| Cases | Seeds per version | Placement, old → new (s) | Router, old → new (s) | CLI, old → new (s) |
|---|---:|---:|---:|---:|
| 16 Normal | 128 | 14.75 → 12.89 | 24.12 → 19.48 | 53.110 → 51.384 |
| 6 Fast | 24 | 2.63 → 2.18 | 3.73 → 3.10 | 20.389 → 19.710 |
| 2 manual budgets | 3 | 0.31 → 0.29 | 0.39 → 0.33 | 6.742 → 6.554 |
| Total | 155 | 17.69 → 15.36 | 28.24 → 22.91 | 80.241 → 77.648 |

The best clock estimate improved on three designs at both effort settings.
The remaining three fixed-pin examples kept their best estimates.

| Design | Fast, old → new (MHz) | Normal, old → new (MHz) |
|---|---:|---:|
| `crc8_u2k` | 83.19 → 84.88 | 83.19 → 84.88 |
| `uart_u1k` | 55.95 → 58.50 | 55.95 → 58.50 |
| `uart_ul1k` | 54.18 → 56.62 | 54.85 → 56.62 |
| `acc8s_u4k` | 59.57 → 59.57 | 59.57 → 59.57 |
| `uart_up3k` | 58.87 → 58.87 | 58.87 → 58.87 |
| `acc2s_ul640` | 66.14 → 66.14 | 66.14 → 66.14 |

**All six still missed 100 MHz.** Both versions passed the simulation
and formal checks in every pair. The timing misses account for all
14 failed verdicts, including two manual searches on `crc8_u2k` and
`uart_u1k`. The six HX/LP and four DSP controls kept identical Normal
configurations for all eight seeds. In total, 137 of 155 configurations
and 18 of 24 winning bitstreams were unchanged. Some individual trial
frequencies fell even though no winning estimate fell in this sample.
These designs informed tuning. The estimates come from static timing
analysis and do not establish performance on hardware or on other designs.

To compare a design that already misses timing, use the explicit option
below. This still rejects a new miss, a slower winning clock, a change
of inputs or an unsuccessful functional check. The default clock
comparison requires both runs to meet timing.

```sh
python tests/nextpnr/compare_routes.py --compare-clocks --allow-existing-miss \
    gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin \
    crc8_u2k acc8s_u4k uart_u1k uart_up3k uart_ul1k acc2s_ul640
```

### DSP timing and verification

After testing several thresholds on `fir_up5k`, the third route reached 40.52 MHz in
both Normal and Fast. A release run took 6.38 s for a fresh Normal build, 0.16 s
to switch to Fast by restoring the winning route, and 5.86 s for a forced Fast build.
The Fast results matched, including simulation and formal checks. The new margin of
0.52 MHz is a timing estimate on this example. No hardware measurement was made.

The native UP5K synthesis script now temporarily gives user-instantiated SB_MAC16
cells a separate copy of their black-box type during DSP inference. This preserves
their register settings and control connections while allowing arithmetic operators
to infer new multipliers. For fully connected clocked MACs the routed model restores
the scalar ports and array buses using the packer's constant rules. Simulation uses
the Yosys model. The formal comparison checks the configuration and proves the logic
driving every input, including the clock, resets and enables. It assumes identical
primitive behavior on both sides. The UP5K, UP3K and U4K `hip_mac` examples all
passed a 2,000-cycle simulation and a formal comparison of the surrounding logic.

On ECP5, MachXO and Nexus, multi-seed builds vary the placement refinement temperature and the
number of critical reroute rounds within the requested seed count. A single seed retains the previous
settings. With automatic seed counts, Normal includes the Fast placements and High includes
the Normal placements. On ECP5 multiplier designs, the first four placements omit extra critical
rerouting after the initial route. High uses those rounds for trials five through eight.
The chart tooltip, Markdown report and `seeds` in `flow.json` record the choices. Manual seed
counts may change a profile, so a larger manual budget can produce a different winner.

Packing, simulation netlist generation and the first formal proof run concurrently. The proof can
normalize both netlists in parallel when each file is at most 16 MiB and at least four CPUs are
available. Both preparations share one deadline. The compact proof keeps aliases of register
outputs and removes unused temporary wires. If the designs cannot be paired, it retries full
normalization with all names under that same deadline. For eligible designs the solver checks every
Boolean assignment of primary inputs and register states. Both sides must have a one-to-one pairing of
registers with known, matching initial values and clock polarities. SAT must prove equal primary outputs,
clock functions and next-state functions. Ineligible or inconclusive designs take the sequential proof
path. A simulation failure still fails the build.

The Verilog simulator indexes lookup tables directly after resolving the family-specific defaults
for unconnected pins. The formal model uses explicit multiplexers on binary inputs. To check the
flattened simulation logic against the expected LUT, carry and enable functions, run
`cargo test --locked --manifest-path gui/Cargo.toml --lib engine:: -- --ignored` with the native
tools installed. The test covers all 1,024 combinations of five four-state inputs for each of the
two Trellis pin-default configurations.

The native iCE40 simulation uses Yosys models for packed RAM and for an unregistered 16×16
SB_MAC16 product with A, B and O connected. It elaborates only the models in use. The SAT
check maps packed RAM pins to the original buses, matches clock polarities and configuration,
and compares each input including address and write mask. It can pair a multiplier only when
the parameters match and the input and output lanes are complete. Other DSP configurations
can still lack a post-route simulation model.

The native comparison includes the repository's behavioural models for MachXO block RAM and the
ECP5 multiplier. The SAT path supports matching DP8KC memories with symmetric 1, 2, 4, 9 or 18-bit
ports and unregistered MULT18X18D instances. It checks settings and initialization, supplies
arbitrary shared block outputs and compares
the input wiring including enables and clocks. It assumes identical blocks implement the same function.
The verification covers the synthesized and routed netlists. It does not establish correctness of the
primitive models, packed bitstream or physical hardware.

The native testbench uses `CHECK_RST` in `design.cfg` for the number of reset cycles, defaulting
to 10. The 16-cycle warm-up starts after reset. The reset and warm-up must leave time to
compare outputs within the 2,000-cycle run.

Two serial accumulators use 40 reset cycles to fill their input shift registers. Both
`acc8s_u4k` and `acc2s_ul640` compared 7,776 bits with zero unknowns or mismatches.
Their estimated clocks were 51.77 and 66.14 MHz. A third design, `crc8_u2k`, reached
82.56 MHz. These three additional builds passed simulation and the formal checks but
failed their 100 MHz constraints. They are excluded from verified build speedups.

If at least 25% of simulated output samples are unknown in the RTL and the design has a `mode`,
`cfg` or `config` input, the engine supplements a passing randomized comparison with a second run
holding those inputs at zero. The original warning remains visible. Inspect `check.log` and
`check_stable.log` for both comparisons.

### Medium ECP5 placements on Windows

For synthesized designs with 512 to 2,047 LUT4 and TRELLIS_FF cells combined,
the engine adjusts multi-seed placement according to the resources in the
top module. Designs with multipliers keep their DSP trials. Carry chains
without block RAM also keep the previous settings. A shorter search on
those chains reduced one modified accumulator from 168.95 to 158.13 MHz.
Keeping the original settings restored 168.95 MHz.

The table gives placement refinement temperature and critical reroute rounds.
Fast runs the first two seeds, Normal runs four and High adds four unchanged
trials. Single-seed builds keep the original search.

| Resources | Seed 1 | Seed 2 | Seed 3 | Seed 4 |
| --- | --- | --- | --- | --- |
| Logic without carry chains or block RAM | 0.0005 / 4 | 0.0002 / 4 | 0.0005 / 4 | 0.0001 / 4 |
| Block RAM, with or without carry chains | 0.0008 / 2 | 0.0008 / 2 | 0.0009 / 4 | 0.0001 / 4 |

On a Windows Core i7-14700 machine, each pair used two forced release CLI
builds with the same toolchain and verification. The main examples were
`crc8_ecp5` and `uart_ecp5`. The table sums elapsed times across designs,
alternating which executable ran first. Normal includes a second pair in
reverse order for each example. The edited designs vary the CRC polynomial,
lane selection, scrambler taps or UART clock divider. Some examples informed
the settings, so the results describe this workload.

| Search | Pairs | Previous total | Updated total | Reduction |
| --- | ---: | ---: | ---: | ---: |
| Fast | 2 | 7.91 s | 7.04 s | 11.0% |
| Normal | 4 | 16.66 s | 15.07 s | 9.5% |
| High | 2 | 9.53 s | 9.08 s | 4.8% |
| Normal, edited designs | 6 | 25.24 s | 23.14 s | 8.3% |

Normal increased the reported maximum clock from 230.52 to 237.98 MHz
on `crc8_ecp5` and from 112.42 to 113.21 MHz on `uart_ecp5`. Five of
the six edits improved and one matched. The four accumulator cases and
`fir_ecp5` served as controls. All five reproduced their previous routes
and clocks.

All 19 pairs passed timing, simulation and formal checks. Four-state replay
matched across 608,000 output bits. Each unchanged repeat reproduced its fresh
result. Separate Fast to Normal and Normal to High tests on `acc8_ecp5`,
`crc8_ecp5` and `uart_ecp5` reused two and four seeds respectively and
matched independently forced routes and verification outputs.

### Memory-aware parallel placement and the fourth Nexus trial

The native CLI and Studio schedule up to 16 concurrent iCE40 placements
or 8 on other families. They cap concurrency at the available CPU count
and the number of trials still needed. The first 8 iCE40 jobs or 4 other
jobs follow the previous limits. Larger batches need a memory estimate
from Windows or Linux with cgroup v2. Otherwise the previous limits apply.
The estimate reserves half of available memory, then budgets 192 MiB
per iCE40 job or 512 MiB per other job plus 128 times the synthesis JSON
size per job. This heuristic cannot guarantee peak memory use.

For Nexus, trial three keeps four critical reroutes. Trial four uses two
and starts at 0.0001 for logic or 0.0009 for designs containing MULT18X18.
Fast and single-seed builds keep their existing profiles. Normal and High
still agree on shared trials.

On one 28-logical-CPU Windows machine, each row sums one pair of forced
release CLI runs per design, alternating run order. The builds used the
same bundled tools. These measurements include synthesis and verification.

| Search | Designs | Previous total | Updated total | Reduction | Largest sampled sum of router working sets |
| --- | ---: | ---: | ---: | ---: | ---: |
| Normal, Nexus | 9 | 43.40 s | 40.02 s | 7.8% | 1,004 to 1,021 MiB |
| High, all four families | 11 | 78.54 s | 64.72 s | 17.6% | 1,039 to 1,990 MiB |

All eleven High builds finished sooner. Three of the nine Normal builds
took longer, with the largest increase at 0.35 s. Worker processes may share
memory, so the working-set sums can double-count shared pages. Timing
varies with background load. These examples informed the routing settings
and do not establish an expected speedup for other designs.

Both versions passed timing, post-route simulation and formal equivalence
in every pair. Winning clocks held steady except for two improvements
at each effort. Normal rose from 220.31 to 227.58 MHz on `fir_lfd2nx`
and from 214.45 to 226.30 MHz on `fir_lifcl`. The previous High results
were 222.77 and 222.37 MHz respectively. The updated High builds matched
the new Normal results. The seven logic examples retained identical
fourth-trial configurations. Increasing Normal to High on both FIRs
and `crc8_lfd2nx` reused all four initial trials and verification.
The expanded builds matched forced High builds.

The Normal set used acc8, crc8, fir and uart on LFD2NX and LIFCL plus
`uart_lifcl17`. High used `acc8_hx1k`, `acc8_lifcl`, `acc8_xo2`,
`crc8_lfd2nx`, `crc8_xo2`, `fir_ecp5`, `fir_lfd2nx`, `fir_lifcl`,
`fir_up5k`, `hip_mac_up5k` and `uart_ecp5`.

### Nexus placement refinement on Windows

[Common patch 0023](../../patches/nextpnr-common/0023-nexus-placement-refinement.patch)
refreshes placement costs more often on selected timing-driven Nexus
trials with 512 to 2,047 packed cells and two critical rerouting rounds.
It uses shorter runs of moves between timing updates and spends more
sweeps at lower temperatures. For ordinary logic and carry chains the
placer puts more weight on timing. A chain move can relocate many cells,
so it uses fewer sweeps than ordinary logic. Designs with MULT18_CORE use
a shorter initial search. The settings apply above 0.0001 and up to
0.0004 initial temperature, extending to 0.0008 for carry chains without
multipliers. Designs containing OXIDE_EBR, LRAM_CORE or RAMW retain
the previous search.

The current Studio and CLI presets change the first two trials for the
accumulators and only the first trial for the CRC and FIR examples.
Trials three and four, all extra High trials and single-seed runs retain
their earlier settings. No seed or verification step is removed.

The first candidate also changed trial three on logic designs and
trial two on the FIR and CRC designs. It lowered the best estimates on
four of six modified examples. The revised version keeps the original
settings on those trials. These examples informed the final tuning.

The Windows comparison used a Core i7-14700, the same release CLI, chip
data and staged toolchain path, and switched only the Nexus executable.
We alternated which version ran first, reversing order for the second
Normal round. Refinement times sum the parallel workers’ annealing logs.
The place-and-route interval measures elapsed time between `synth.log`
and `post_route.json`, including preparation for verification. The final
two columns use end-to-end CLI time for forced builds.

| Effort | Pairs | Seeds per version | Refinement before / after (s) | Place and route before / after (s) | Fresh builds before / after (s) | Faster pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Normal | 18 | 72 | 45.90 / 39.85 | 38.017 / 36.449 | 77.430 / 76.308 | 9 |
| Fast | 7 | 14 | 8.59 / 5.81 | 13.777 / 12.649 | 29.245 / 28.028 | 4 |
| High | 3 | 24 | 25.40 / 23.49 | 11.134 / 10.878 | 17.751 / 17.598 | 2 |
| Normal edits | 12 | 48 | 32.29 / 27.02 | 31.090 / 30.655 | 57.961 / 57.881 | 8 |
| Total | 40 | 158 | 112.18 / 96.17 | 94.017 / 90.632 | 182.387 / 179.815 | 23 |

Refinement took 14.3% less time in aggregate. Full builds took
1.4% less time. The largest single increase was 0.419 s on
the modified `acc8_lifcl`. System load affects the measurements, especially on
short builds. The summed times include repeated measurements of
the same examples.

| Design | Fast estimate (MHz) | Normal estimate (MHz) |
| --- | ---: | ---: |
| `acc8_lfd2nx` | 305.06 → 320.31 | 316.86 → 320.31 |
| `acc8_lifcl` | 317.97 → 322.79 | 317.97 → 322.79 |
| `crc8_lfd2nx` | 460.19 → 472.14 | 466.85 → 472.14 |
| `crc8_lifcl` | 467.73 → 474.83 | 467.73 → 474.83 |
| `fir_lfd2nx` | 220.31 → 220.31 | 227.58 → 227.58 |
| `fir_lifcl` | 214.45 → 214.45 | 226.30 → 226.30 |

Normal also covered `uart_lfd2nx`, `uart_lifcl` and `uart_lifcl17`.
Fast included the last of those three. Their trials were unchanged.
High included `acc8_lifcl`, `crc8_lfd2nx` and `fir_lfd2nx`. The best
High clocks matched the Normal clocks for both versions.

The edited examples were temporary copies on both LIFCL and LFD2NX.
They used a 20-bit accumulator with the top eight bits as the threshold
input, CRC polynomial `82f63b78`, or the odd FIR taps and output slice
`acc1[24:9]`. On the revised build, the edited LIFCL accumulator
improved from 310.75 to 315.66 MHz. The other five kept their best clocks.

Across the 40 pairs, 44 of 158 FASM files and 16 winning bitstreams
changed. Each pair used the same synthesis inputs, pin constraints,
trial count, simulation stimulus and comparison counts. All builds
met timing and passed post-route simulation and formal verification.
All 80 unchanged repeats restored the verified result. Fast, Normal
and High agreed on all shared trials on each version. Some individual
seeds were slower. No best clock fell in the final comparison. These
are static timing estimates on the tested inputs. Results can differ
on other projects and physical devices.

After installation we compared four Fast-to-Normal expansions
(`acc8_lfd2nx`, `crc8_lifcl`, `fir_lfd2nx`, `uart_lifcl17`) and three
Normal-to-High expansions (`acc8_lifcl`, `crc8_lfd2nx`, `fir_lfd2nx`) with
forced runs of the wider search. Each kept every existing trial and
matched the forced result. The Fast-to-Normal FIR run verified a new
winner. The other six retained their proofs. The expansions took 18.264 s
in total after the initial searches. The forced wider builds took
35.720 s. Three unchanged repeats per case all restored the same result.
Their per-case median times summed to 0.563 s, a 63.4× ratio for unchanged
inputs in this sample. This measures reuse on the installed version.
The last two cases also overlapped a separate test run.

To compare a previous installation with the new binaries, run

```powershell
python tests/nextpnr/compare_routes.py gui/target/release/fpgaflow.exe path/to/baseline/toolchain path/to/updated/bin acc8_lfd2nx acc8_lifcl crc8_lfd2nx crc8_lifcl fir_lfd2nx fir_lifcl uart_lfd2nx uart_lifcl uart_lifcl17 --compare-clocks --heap-times --repeats 1
```

### Nexus routing and multiplier verification on Windows

[Router1 patch 0020](../../patches/nextpnr-common/0020-reuse-nexus-endpoints.patch)
reuses the location and driver of each reached Nexus wire. It still checks
the current owner, preserves the zero-delay local VCC case and charges
conflicts in the same order. It allocates the three wire lookup tables
in pages of 256 entries as the search reaches them. In an instrumented
run the router also checked each cached delay, driver, lock, conflict
and distance estimate against device data during the search.

The following Windows comparison used the installed router through
patch 0019 and the updated router on the same saved synthesis results.
Four Normal seeds ran concurrently for each design. Which binary ran
first alternated by project. Router1 seconds are summed over workers.
Memory is the maximum peak working set of any one worker, sampled
through Windows process statistics and rounded to the nearest MiB.

| Project | Router1 before / after (s) | Peak before / after (MiB) |
| --- | ---: | ---: |
| `acc8_lifcl` | 2.64 / 2.17 | 302 / 291 |
| `acc8_lfd2nx` | 2.68 / 2.44 | 295 / 286 |
| `crc8_lifcl` | 2.93 / 2.03 | 274 / 260 |
| `crc8_lfd2nx` | 4.67 / 4.79 | 279 / 259 |
| `uart_lifcl` | 1.92 / 1.59 | 254 / 235 |
| `uart_lfd2nx` | 1.89 / 1.58 | 255 / 238 |
| `uart_lifcl17` | 2.76 / 2.58 | 185 / 186 |
| `fir_lifcl` | 10.98 / 6.63 | 279 / 270 |
| `fir_lfd2nx` | 17.27 / 9.39 | 274 / 264 |
| **Total worker time** | **47.74 / 33.20** | |

Routing took 30.5% less worker time. The two FIR projects accounted for
12.23 of the 14.54 seconds saved. All 36 FASM configurations matched
byte for byte, including the instrumented runs. One project used more
memory and a different project took longer to route.

**Verification coverage.** The native engine now recognizes the default
unused low-power input on LIFCL-17 digital pads. This lets
`uart_lifcl17` pass the post-route simulation and transition proof.
When the RTL produces unknown outputs, the simulator reports those
counts and also runs with configuration inputs held at zero.

For a Nexus `MULT18X18`, the engine checks the seven routed components
and their connections before using the Yosys multiplier model. It checks
the two nine-bit slices of each operand, register modes, clock enables,
resets, sign controls and dedicated connections. Unsupported settings,
unexpected connections and externally used internal links prevent
conversion. Only the verification copy changes. For each FIR design,
simulation compares 2,000 cycles and the SAT proof checks 255 registers
and the inputs to eight matching multipliers. The proof assumes identical
behavior of the matched hard blocks. It does not establish correctness of
the device's physical multiplier implementation.

The previous release could not elaborate `uart_lifcl17` or simulate the
packed FIR multipliers. Its two FIR induction attempts were stopped after
the missing model was confirmed. No full-build speed ratio uses those
interrupted runs. To run the fault checks from `gui`, point
`FPGAFLOW_TOOLCHAIN` at a bundle with Nexus device data and run
`cargo test --lib nexus_dsp:: -- --include-ignored`.

A separate end-to-end comparison used the corrected verifier in both
runs and swapped only the router at one toolchain path. Forced Normal
builds across all nine designs took 50.694 seconds in total with the
previous router and 44.187 seconds with the updated one, a 12.8% reduction.
Eight projects finished sooner. The 8 ms increase on `uart_lifcl17`
is within ordinary timing variation. `fir_lifcl` went from 7.819 to 6.268
seconds and `fir_lfd2nx` from 10.783 to 7.544 seconds. With one pair per
project these times characterize this run on this machine.

All 18 builds passed simulation, formal verification and timing. The
comparisons checked the synthesis results, each routed netlist, both
Verilog exports, simulation counts and timing results. The 36 pairs of
FASM files and nine winning bitstreams also matched those saved with the
original tools before the verification changes.

After installation, the three newly verified projects were built fresh
and then repeated three times each in the same output directory. All
nine repeats restored the verified results. Total fresh time was 17.649
seconds and the sum of median repeat times was 0.278 seconds (63.5×).
The individual ratios were 47.3× for `uart_lifcl17`, 57.9× for
`fir_lifcl` and 84.4× for `fir_lfd2nx`. These ratios compare a restore
with a fresh build on the same version. They do not measure router speed.

### Nexus memory verification and placement on Windows

The native engine checks inferred PDPSC16K and PDP16K memories in the verification
copies of the netlists. It maps the two write buses and the reversed read buses,
recovers constant inputs, and decodes each 320-bit initialization record into
32 nine-bit words. The simulator accepts these words inline. The bitstream
decoder continues to load initialization files. The SAT check requires matching
parameters and initial contents, then compares every input, including both clocks,
with shared arbitrary memory outputs. This assumes the same memory behavior on
both sides. It does not prove the memory model or validate physical hardware.

Coverage is limited to the supported pseudo-dual-port configuration with bypassed
output registers, disabled ECC and GSR, and the standard chip-select decode.
Unsupported packed memories or failed memory comparisons cannot earn a formal
pass through the generic induction fallback. The native UART regression changes
one initialization bit and then the read clock in separate copies. Both changes
prevent a proof. Run it with the native toolchain installed using
`cargo test --locked --manifest-path gui/Cargo.toml --lib engine::nexus_ram -- --include-ignored`.

In the earlier sweep below, the first two multi-seed Nexus trials used refinement
temperatures of 0.0002 and 0.0008. The next two used 0.0003 and 0.0001 with four
critical reroute rounds. The later fourth-trial adjustment is described above.
The first four automatic ECP5 multiplier trials use colder second and fourth placements.
Single-seed settings and the number of route attempts are unchanged.

A sweep covered 560 combinations of designs, seeds and placement settings.
The comparison used two Windows release builds with the same installed tools. Each column
uses one forced Normal build per design, alternating which version ran first.
These are tuning examples. Results on other circuits and machines may differ.

| Design | Earlier CLI (s) | Updated CLI (s) | Earlier estimate (MHz) | Updated estimate (MHz) |
| --- | ---: | ---: | ---: | ---: |
| `acc8_lifcl` | 5.392 | 5.125 | 315.16 | 317.97 |
| `acc8_lfd2nx` | 5.667 | 5.010 | 313.97 | 316.86 |
| `crc8_lifcl` | 5.102 | 5.033 | 459.56 | 467.73 |
| `crc8_lfd2nx` | 8.028 | 7.851 | 466.85 | 466.85 |
| `uart_lifcl` | 19.037 | 3.972 | 293.08 | 293.51 |
| `uart_lfd2nx` | 19.147 | 3.886 | 297.89 | 301.02 |
| `fir_ecp5` | 6.440 | 5.602 | 135.94 | 136.33 |

Total elapsed time fell from 68.81 to 36.48 seconds. The two earlier UART builds
could not compile the post-route simulation. Both updated builds passed the
2,000-cycle randomized check and the supplemental check with configuration inputs
held at zero. Unknown samples fell from 57% in the first run to zero in the second.
The Build pane shows both percentages. Hover over a completed simulation or formal
step for details, or select it to open the report. Each UART proof matched 392
registers and four memories. Repeating either unchanged project took about 81 ms
with verified file reuse. These repeat times exclude a new placement and proof.

All seven Fast builds passed. Six improved the best clock estimate from the
previous first two trials and one tied it. Fifteen more Normal builds across ECP5
and MachXO passed with their previous bitstream hashes.

A separate installed-build check used the regular 16 projects. For each project
the CLI ran one forced build and three unchanged repeats in an isolated directory.
The fresh times totaled 62.036 seconds and the per-project median repeat times
totaled 1.247 seconds, a 49.73× ratio using unrounded values. Nine projects reached
50× individually. Engine time alone totaled 61.366 and 0.701 seconds respectively
(87.53×). Every repeat preserved the selected route, timing, verification results
and artifact hashes. These ratios describe restoring an identical build. Source
edits still require compilation.

## Linux and WSL

The Python CLI checks the decoded bitstream and has a separate benchmark. Run
`python3 scripts/benchmark_linux.py` in the source checkout with the Linux toolchain installed.
Use `--output /var/tmp/flow-report` to select a new results directory. Each design starts with an
empty output directory and a private synthesis cache. The benchmark requires simulation and formal
verification to pass and timing to be met. It hashes the bitstream and every RTL and gate trace
after the fresh build and each of three repeats. On MachXO this includes the reset-pulse traces.
Add `--compare-icarus` to require compiled replay and rerun each complete gate testbench in
Icarus after timing the builds. This option fails if any sample differs.

### WSL measurements

These runs used Ubuntu 24.04 on the same i7-14700 machine, sources on the Windows drive and
build directories on the Linux filesystem. Each fresh time is a single invocation with an empty
cache. The previous CLI used Icarus. The updated CLI used automatic simulator selection and
the Trellis routing changes in patch 0011. Background load varied, including other test runs.
Ratios use the previous build time.

| Design | Previous (s) | Fresh (s) | Repeat (s) | Fresh speedup | Repeat speedup | Fmax (MHz) |
|---|---:|---:|---:|---:|---:|---:|
| `crc8_hx1k` | 37.58 | 6.535 | 0.231 | 5.75× | 163× | 183.21 |
| `acc8_hx1k` | 40.32 | 8.019 | 0.236 | 5.03× | 171× | 158.91 |
| `acc8_xo2` | 30.61¹ | 14.050 | 0.591 | — | — | 134.08 |
| `acc8_lifcl` | 22.68 | 13.279 | 0.195 | 1.71× | 116× | 297.97 |
| `acc8_ecp5` | 57.51 | 19.060 | 0.237 | 3.02× | 243× | 179.50 |

¹ The previous MachXO build lacked a timing verdict because the timer could not locate
`pytrellis`. The CLI now forwards the installation path from the toolchain environment.
The new run includes timing and meets the 100 MHz target.

All five bitstreams matched the earlier SHA-256 values. The RTL and gate traces for every
design matched the earlier files byte for byte, including all 20,001 cycles and the additional
MachXO reset test. A separate benchmark run with `--compare-icarus` confirmed that all six
gate traces also matched the complete Icarus simulations. All formal results matched. All 15
repeats preserved the complete reports and traces. Regression tests are in
`tests/fpgaflow/test_verified.py`.

### Routing and repeatability

The Trellis changes apply when building the dependencies from the pinned sources with
`scripts/install_deps.sh`. An existing unpatched installation can still run the checks.
With compiled replay and the earlier Trellis library, the MachXO accumulator took 15.727 s
and ECP5 took 24.635 s. In separate runs of the independent timer on identical bitstreams,
MachXO went from 7.03 to 3.10 s and ECP5 went from 12.24 to 7.27 s. The full timing reports
matched on both designs, including all 667 endpoints per report.

Each non-iCE40 placement run records its automatic nextpnr options in
`v<variant>/seeds/pnr.defaults`. Formal reruns and the detailed ECP5 and MachXO timing tests
use those choices when regenerating the winning seed. Both accumulator configurations
reproduced exactly. Each independent timer agreed with nextpnr on all 408 comparable endpoints.

### Build reuse in the Python CLI

The CLI can reuse a successful build in place when the project and tool settings match and all
seeds succeeded. It checks source and constraint contents, the configuration, invocation, environment,
installed file metadata and saved artifacts, including the automatic routing settings, recorded
stimulus and replay log when present. A receipt in `.fpgaflow-verified` contains only a digest.
The original report and its build time stay unchanged. The command prints **Restored verified build**
on a hit. Switching output directories starts a separate build.

Projects with external includes, file reads, custom testbenches, complex shell settings or
disabled checks are excluded from full reuse. Use `--rebuild` to force all requested stages or
`FPGAFLOW_NO_CACHE=1` to disable both verified reuse and synthesis caching in the CLI. The synthesis
cache also checks its netlist checksum. It hashes inputs relative to the project, including sources
in paths such as `build/design`.

### Simulation and formal verification

With `--sim auto`, generated testbenches on iCE40, ECP5, MachXO and Nexus can record the
actual stimulus from the RTL run. For the three Lattice families using slice models, Yosys
flattens the decoded simulation circuit with the existing logic and flip-flop models.
For fully initialized, single-clock binary logic, a small compiled program replays every input
sample on the circuit decoded from the bitstream. The check compares the first 64 gate samples with
Icarus and compares the entire replay with the RTL trace. MachXO repeats these comparisons with
periodic reset pulses. The two gate runs share the compiled model. Active RAM, asynchronous reset,
gated clocks, bidirectional pins and custom testbenches are excluded from replay. Missing tools
or a difference in either comparison trigger a full Icarus run. Use `--sim iverilog` to select
Icarus directly. See `check/gate/replay.log` for the result of a replay attempt.

The timer and functional check can run together. Once a complete decoded circuit and its checksums
are available, formal verification can start while simulation continues. The CLI waits for both
verdicts. Single-job builds, memory-gated runs and machines without enough free memory use the
sequential path. Set `FPGAFLOW_SERIAL_CHECKS=1` to select it explicitly.
