# Gowin implementation and checks

See the [setup tutorial](../../docs/guide/setup.md#gowin-with-oss-cad-suite) for tool discovery, a first build, CST syntax and the optional accelerated packer. LogicRook Studio and the native CLI use the bundled Yosys `synth_gowin` pass, external nextpnr-himbaechel and Project Apicula. The tested OSS CAD Suite contains nextpnr 43d068fb and Apicula 924a00aff. Check [the license inventory](../../THIRD_PARTY_LICENSES.md) before redistributing components.

## Local tools for all 460 revision-specific order codes

The CLI and Studio can run without a suite installation at build time. During setup, use the pinned open OSS CAD Suite as the source of the Apicula files. Keep Python available for packing. Use the same `--toolchain` directory for all three installation scripts. Run the database command once per needed die, using the die from the table, not an order code.

    python scripts/build_gowin_router.py
    python scripts/build_gowin_packer.py --suite PATH_TO_OSS_CAD_SUITE
    python scripts/build_gowin_databases.py --die GW1N-1

Available graphs are GW1N-1, GW1NZ-1, GW1N-2, GW1N-4, GW1N-9, GW1N-9C, GW1NS-4, GW2A-18, GW2A-18C, GW5A-25A, GW5AT-60B and GW5AST-138C. The exact local graph, router and accelerated packer are preferred when no suite or reference packer is requested. Set `FPGAFLOW_GOWIN_NATIVE=1` to require these local components and fail if one is missing. Unset it before using the reference packer. The optional suite fallback also searches `%LOCALAPPDATA%\LogicRook\OSS-2026-12-13\oss-cad-suite` on Windows.

    python tests/nextpnr/check_gowin.py --native --cli gui/target/release/fpgaflow.exe --work local-timed
    python tests/nextpnr/check_gowin.py --native --cli gui/target/release/fpgaflow.exe --work local-untimed --untimed

The original local sweep built 309 timed and nine untimed images. All passed the 2,000-cycle simulation and formal checks. Of 318 SHA-256 hashes, 309 match the historical tables below. The [nine changed rows](native_changes.csv) are timed GW1N-9 and GW1N-9C routes with different frequency estimates. The existing timing limits still apply. No hardware was programmed.

## Archived Gowin packages and grades

The native build path accepts [142 additional targets](legacy.csv) identified by model revision and order code. These correspond to 103 additional printed codes, for a total of 363 unique printed codes. The catalog contains 451 timed entries and nine untimed entries. The additions include nine GW1NS-4 codes across QFN48, MBGA64 and WLCSP49, nine GW2A-18, GW2A-18C or GW2AR-18C codes in LQFP144 and LQFP176, and 124 more grades on existing package graphs. The numbers count revision-specific entries. Some printed part numbers occur on more than one die. Supply the model prefix when needed.

The [legacy table](../../lib/gowin_legacy.tsv) comes from the MIT-licensed [Apicula 0.18 wheel](https://pypi.org/project/Apycula/0.18/#files). Each additional grade must exist in the pinned newer timing database. Every bond must match the die site, bank and required pad functions. Two disputed maps, GW1NR-9C MBGA100PA and GW2AR-18C PBGA256S, were excluded from the import. The earlier GW1NS-2 device also lacks a current graph.

The GW1NS-4 graph is shared with GW1NSR-4C. QFN48 and MBGA64 have identical site and ball assignments to their P-suffix graph packages. WLCSP49 uses [42 bonded sites](../../lib/gowin_wlcsp49.tsv) from the 56-site MBGA64P graph. For this package the CLI writes physical ball labels to `pins.cst`, translates by site for the internal router file and reports 42 available pads. The older GW2A and GW2AR LQFP layouts match their eLQFP graph equivalents. The route check validates the selected graph, the inherited grade and each physical I/O location before packing an archived target. These checks cover the FPGA fabric. They do not validate hard processors, in-package memory, electrical characteristics, silicon revisions or board wiring on hardware.

The [counter sweep](legacy.csv) used one seed at 100 MHz on the native stack. All 142 entries produced a packed image, passed 2,000 simulated cycles against the routed design and passed the formal check. Use a new work directory to repeat the builds.

    python tests/nextpnr/check_gowin.py --native --cli gui/target/release/fpgaflow.exe --work local-legacy --legacy
    python scripts/gowin_legacy.py --wheel Apycula-0.18-py3-none-any.whl --apycula TOOLCHAIN/gowin-pack/apycula --check
    python scripts/gowin_catalog.py --apycula TOOLCHAIN/gowin-pack/apycula --check

The wheel is needed only to reproduce the import. The generator verifies its SHA-256 before reading data and never installs its code. Regular builds use the embedded catalogs, current router, current timing database and current packer. No vendor tools are needed.

### Electrical settings in CST

GW1 and GW2 LVCMOS33 ports accept `PULL_MODE=UP`, `DOWN` or `NONE`. Outputs also accept `DRIVE=4` or `8` and `SLEW_RATE=FAST` or `SLOW`. Multiple properties can share a directive or be split across lines. The build checks that these settings reached the routed I/O buffers. The existing reserved pin and bank checks still apply.

    IO_PORT "rst" IO_TYPE=LVCMOS33 PULL_MODE=DOWN;
    IO_PORT "led[0]" IO_TYPE=LVCMOS33 DRIVE=4 SLEW_RATE=SLOW;

The [electrical regression](../../tests/nextpnr/check_gowin_io.py) builds WLCSP49 and LQFP144 examples, compares each changed property with a default image, and exercises conflicting assignments, unknown ports, input drive and unbonded balls.

    python tests/nextpnr/check_gowin_io.py --cli gui/target/release/fpgaflow.exe

## What the historical tables mean

**GW5A timing update.** The [current multiplier checks](#gw5a-25a-multiplier-paths)
and [register trials](#gw5a-output-registers) include the output ALU on
unregistered GW5A-25A products. Earlier FIR, arithmetic and Fast build
comparisons below retain the original measurements. Their GW5A multiplier
clock estimates omit that delay. Use the current checks for timing.

The original matrix covers 318 listed order codes across 15 models. Of these,
309 have timing estimates and [nine build without timing](#untimed-order-codes).
The timed set includes [298 codes](counter.csv) supported by the stock packer
and [eleven](gw1n2.csv) that require the GW1N-1P5C extension described below.
For each of the 298 stock-supported entries, the resulting .fs file matches the SHA-256 in the
[stock Apicula comparison](reference.csv). The reference includes 244
fresh builds and 54 direct repacks of the routed JSON. The latter check
the packer alone. Both paths use the same Apicula revision.

The clock pin trial initially reported a dedicated routing fallback in 50
order codes. The [trial pin selector](../../gui/src/engine/gowin/cst.rs)
now favors inputs that reached a global clock network on the same model
and package. We rebuilt 52 affected or related codes in both modes. In a
second pass we rebuilt all eight GW5AT-60B codes in both modes and checked
their Performance images against fresh stock builds. For the three UBGA225
codes the trial input moved from F10 to K3. The new routes reach a global
clock spine through a short stretch of local wiring. The router stopped
issuing a fallback warning, but LogicRook now flags the mixed path in the
build notes. An explicit CST still takes precedence.

### Clock route checks

We repeated all 309 timed codes in both modes with the Windows CLI
(`fedf448173fa0f2ac0545fec386f3a1de3edf5ba855d5dd395ef54e52d97c9f4`).
All 618 builds passed simulation and formal checks, met the 100 MHz
trial target in the router and matched the published rows including the
image hashes. The [audit](../../tests/nextpnr/check_gowin.py) compares
the routed clock with the warnings in the build report and router log.

| Observed clock path | Performance | Minimum area | Affected models |
|---|---:|---:|---|
| Global spine with no detected local wire | 284 | 284 | Other tested models |
| Global spine and local wires | 14 | 14 | Eight GW5AT-60B and six GW5AST-138C |
| Fabric clock fallback | 11 | 11 | GW1N-1P5C |

No counter had a reported hold violation. The local wire check recognizes
directional wires such as `E830` and local wires such as `X01` on the selected
clock net. It cannot establish dedicated routing for every wire type.
Inspect clock paths before using the estimates.

On Windows, the stock launcher could exit successfully without producing an
image if its installation folder contained a space. LogicRook now runs the
suite's own script with its bundled Python in that case. All eight GW5AT-60B
Performance images matched a separate stock installation byte for byte.

The [model list](../../lib/gowin.tsv) has 16 models. The [order-code table](../../lib/gowin_parts.tsv) contains 460 revision-specific entries across 129 device and package pairs. The [pin index](../../lib/gowin_io.tsv) contains 16,131 records, including configuration functions and alternate pads. The planner excludes reserved configuration pads and alternate names for the same ball. The complete pin list is available offline with `fpgaflow devices --device GW1NR-9C --pins QFN88P`.

* All 16 models have build and check results. The supported set spans 129 device and package pairs. The router database name can differ from the printed model. For example, GW1NR-9C uses GW1N-9C. A revision prefix disambiguates identical printed codes.
* The [stock speed parser](https://github.com/YosysHQ/nextpnr/blob/43d068fb/himbaechel/uarch/gowin/gowin.cc#L205-L223) reads standalone A or I grades as engineering samples. The [LogicRook router](../../scripts/build_gowin_router.py) selects A0, A4 and A6 from the matching database. Nine automotive grades require it. The test checks the selected grade in the routed JSON.
* The nine entries marked `build=untimed` require the updated LogicRook router. The router refuses to use a substitute grade. Packages with a timed option default to that option.
* Use `fpgaflow devices --device GW1NZ-ZV1FN32I2 --pins` or **Target device → Copy pin list** to look up a package by exact code. The [catalog check](../../tests/nextpnr/check_catalog_pins.py) checks the Gowin and Xilinx 7-series entries against the installed CLI. It checks the grade, package, build status and pin tables, including Gowin site, functions and reserved pads.
* A passing trial checks a single-clock counter. It does not validate every package pad or establish board timing, voltage compatibility, startup behavior or hard IP coverage. Never program a trial assignment.

## Untimed order codes

We ran all 318 codes in Performance and Minimum area with Windows CLI
(`1a74040fb956aeb8b336ab3751846b25726dd0fde70cff0ada2c7f0bdbc91f01`).
All 618 timed rows still matched the published CSV files, including the
image hashes, utilization and Fmax. The 18 new trials are recorded separately.

The eight GW1NZ-1 ZV codes ending in I2 or I3 and the GW2A-18 code
`GW2A-LV18PG256EES` have package and routing data. The
[Apicula timing parser](https://github.com/YosysHQ/apicula/blob/924a00aff/apycula/tm_parser.py#L975-L1015)
leaves four GW1N tables numbered and has no GW2A ES entry.
[Gowin DS841E](https://cdn.gowinsemi.com.cn/DS841E.pdf#page=58) gives PLL limits
for I2 and I3. These do not establish logic or routing delays. To enable
timing, we need a traceable mapping to delay tables for the exact parts
and comparison with independent timing results.

The [router patch](../../patches/nextpnr-gowin/0005-untimed-parts.patch)
accepts `--vopt untimed` only on the nine reviewed codes. LogicRook sends
that option with `--no-tmdriv` and omits the target frequency. The router
selects the requested package, leaves its speed table unset and records the
printed grade in `packer.speed` alongside `packer.untimed`. The catalog and
engine check the full model and order code so other ES grades keep timing.
An older router cannot run these builds.

All nine [Performance](untimed.csv) and [Minimum area](untimed_area.csv)
counter builds produced `design.fs`, passed 2,000 simulation cycles and
formal equivalence, and matched fresh builds using the suite packer
byte for byte. The tests check the package pins, clock route, physical
resources, empty critical paths and Fmax, and CLI exit 3. The empty
`mhz` column means no estimate is available. These are software checks
on trial assignments. No board was programmed.

Follow the [walkthrough](../../docs/guide/setup.md#gowin-builds-without-timing).
To reproduce the results with both updated routers, set `$cli` and
`$env:FPGAFLOW_GOWIN` as in the walkthrough, then run from the repository root.

```powershell
python tests/nextpnr/check_gowin.py --untimed --cli $cli --suite $env:FPGAFLOW_GOWIN --work untimed-performance
python tests/nextpnr/check_gowin.py --untimed --cli $cli --suite $env:FPGAFLOW_GOWIN --objective minimum-area --work untimed-area
```

Repeat with `--audit` to inspect saved outputs. To compare with the suite
packer, repeat in new directories with `FPGAFLOW_GOWIN_PACKER=reference`
and compare the two sets of `results.csv` files. Each pair should match.

With the [GW5A output register option](#gw5a-output-registers) enabled
in the environment, all nine codes passed the counter audit again in
Performance, Minimum area and Fast build. All 27 decoded configurations and
device IDs matched the routes. Performance reproduced `untimed.csv`. The
other two modes reproduced `untimed_area.csv`. Only the separate GW5A-25A
experiment uses the new option. It supplies no delays for these nine grades.

### What would enable timing on the nine remaining grades?

A route already contains the logic cells and connections. Calculating its
delay also requires a model of the selected silicon, voltage and speed
grade. The [current parser](https://github.com/YosysHQ/apicula/blob/924a00aff/apycula/tm_parser.py#L975-L1015)
calls four GW1NZ-1 tables 8, 9, 10 and 11. We found no reliable assignment
to the I2 and I3 order codes. For GW2A-18 the database contains other
grades but no ES model for `GW2A-LV18PG256EES`.

The [offline timing study](../../scripts/study_gowin_timing.py) tests
how much that choice matters. Its [temporary router patch](../../patches/nextpnr-gowin/study-post-route-timing.patch)
selects a test model only after the untimed route is complete. The script
compares every cell, placement and net with the saved counter build. It
rejects any change. Six known-grade controls have to reproduce the
original critical paths and estimated frequencies. No timing model is
assigned to the actual order code. The experiment discards the router's
default clock target and produces no new bitstreams.

**Do not use the [model comparisons](timing_study.csv) as clock limits.**
For example, the counter on `GW1NZ-ZV1FN32I2` produced 24.33, 34.70,
30.01 and 42.78 MHz with models 8 through 11 respectively. Each number
describes a hypothetical choice for the same route. Even the lowest
number has no guarantee of being conservative. For the GW2A-18 ES part
we tested other named grades only to illustrate sensitivity.

We can investigate the mapping without a board. A useful independent
check is a set of exact-part reports from the manufacturer's timing
analyzer. [Gowin's timing guide](https://cdn.gowinsemi.com.cn/SUG940E.pdf#page=53)
describes the setup report and path details. Compare register clock-to-Q,
LUT, carry, routing and setup delays on several paths at the same operating
corner. Different tools may place the same RTL differently, so a match in
whole-design Fmax alone cannot identify a table. For ES, establish the
actual model or a documented alias first. A grade can be enabled after
the mapping and delays are verified and their license permits their use.
Board tests would provide further validation.

To reproduce the study, use the [router build environment](../../docs/guide/setup.md#gowin-with-oss-cad-suite).
The following commands assume an installed Minimum area router and the
complete set of Gowin databases. Set `$cli` and `$env:FPGAFLOW_GOWIN`
as in setup. Use fresh work directories and an unused output filename.

```powershell
python -B tests/nextpnr/check_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work study-timed --objective minimum-area
python -B tests/nextpnr/check_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work study-untimed --objective minimum-area --untimed
python -B scripts/study_gowin_timing.py --suite $env:FPGAFLOW_GOWIN --timed study-timed --untimed study-untimed --output study.csv --jobs 4
```

The diagnostic executable and intermediate reports live in a temporary
directory. For an offline build, provide `--nextpnr` and, on Windows,
`--mimalloc` as for the ordinary router builder.

### Compare an exact-part timing report

The [integrated router comparison](../../patches/nextpnr-gowin/0007-compare-models.patch)
runs after saving the untimed route and its normal report. It reuses the
physical design, clears per-cell timing indices for each model, and keeps
the resulting analyses separate. The [Studio and CLI guide](../../docs/guide/setup.md#compare-timing-models-on-an-untimed-route)
explains the columns. Only the selected seed's results appear in
`flow.json` under `unverified_gowin_models`.

We checked Performance and Minimum area on Windows for nine counter
targets, 18 explicit-pin CRC builds and four alternate-pin builds. All
40 produced four rows each, passed simulation, formal equivalence and
configuration readback, and kept the main frequency unset. Both counter
sweeps reproduced the earlier bitstream hashes. With the comparison
enabled and disabled, the router produced identical design and report
bytes on all 18 counter routes. The 36 Minimum area model frequencies
matched the [isolated runs](timing_study.csv) to 0.001 MHz.

**What the record names tell us.** The
[Apicula record analysis](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/doc/agent/timing.md#L215-L242)
links the numeric speed and operating corner to a table index.
Its GW1N-class description lists slow record 8 and typical record 11
for speed 3. It lists only typical record 10 for speed 2. An
[older device list](https://github.com/abhra0897/gowin-easy-linux/blob/72de58af3239d3e71e7ab9a46d4942e4ec29cd8d/IDE/data/device/device_info.csv#L461-L464)
shows 2 and 3 for some GW1NZ ZV parts. The same list gives
[the GW2A engineering sample](https://github.com/abhra0897/gowin-easy-linux/blob/72de58af3239d3e71e7ab9a46d4942e4ec29cd8d/IDE/data/device/device_info.csv#L350-L351)
the value 7, which suggests checking the C7/I6 table. These are leads.
A shared number alone cannot show that a particular revision uses the
same delays or scaling. A typical corner cannot establish worst-case timing.

The **Hypothesis** column in Studio and the CLI identifies candidates
for that comparison. On GW1NZ ZV, we show table 10 for I2 typical and
tables 8 and 11 for I3 slow and typical. For FN32F and QN48 the speed
number is inferred from the printed grade. The older device list covers
FN32 and CS16. For the engineering sample the label **ES alias** asks
whether the C7/I6 table applies. No label changes the order code or
assigns a delay table to it. To automate the comparison, read the
optional `hypothesis` field inside each `unverified_gowin_models` entry.
A missing field means the label is unavailable or the row only serves
as a comparison.

**How to test a report.** Use a Gowin `*_tr_content.html` with detailed
setup and hold paths for the exact order code. The reader needs Python
with `msgpack` and the pinned Apicula databases. It works offline.

```powershell
$ap = "$env:FPGAFLOW_GOWIN/lib/python3.11/site-packages/apycula"
python scripts/compare_gowin_report.py --apycula $ap --part GW1NZ-ZV1FN32I2 design_tr_content.html
```

The [reader](../../scripts/compare_gowin_report.py) checks the part, die
and database hash. It compares the distinct register, LUT and carry delays
it recognizes. Repetition of an identical delay on one arc type and edge
adds no weight. Because inputs can be permuted, a LUT delay can match
any physical LUT input for the output edge. The cell ranking excludes net
delays, I/O sites and unsupported cells. For each available table it tests
two fixed multipliers, 1.00 and 1.10. These are empirical hypotheses.
Neither is applied to the router. A unique cell match requires setup
clock-to-Q and LUT observations, hold clock-to-Q, and exactly one
table and multiplier matching every sampled delay within 1 ps.

The [six control reports](timing_controls.csv) cover 150 setup and 150 hold
paths on two known grades. The expected grade ranked first in all six.
Five matched every sampled value. One older GW1NZ report differed by
2.5 ps on clock-enable hold and remained inconclusive. The CSV contains
aggregate results, report hashes and pinned source links. To reproduce a
row, download its source as raw HTML and run the command with that row's
part. No vendor reports are bundled. The controls provide no direct
measurements of the nine parts. Even a unique cell match needs separate
routing and corner checks before enabling a grade.

### Check short data routes

Each candidate in `comparisons` has a separate `short_routes` result.
It counts distinct observations compatible with a simple route and those
left unexplained. The first candidate also shows the observed and
predicted picoseconds, the source and destination sites of one example,
and any compatible wire classes. These checks never change the cell
ranking or the timing status of a part.

The comparison uses [Apicula's routing delay description](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/doc/agent/timing.md)
and the pinned delay database. It looks for a register, LUT or arithmetic
output with one sink, driving a LUT input in the same row or column.
It tests a direct connection or X0 within a tile, X1 one tile away and
X2 two tiles away. The calculation includes the driver load, wire delay,
wire load and sink delay for the reported transition and timing analysis.
The report identifies endpoints but omits intermediate wires. A matching
delay cannot prove which route was used. A detour can explain why a
simple prediction misses.

Of 24 distinct observations across the [six control reports](timing_controls.csv),
18 were compatible within 1 ps under the best cell hypothesis and six
were unexplained. The counts include each combination of analysis,
driver class, distance, transition and reported delay once per report.
For example, one falling setup connection within a GW1NZ tile measured
370 ps in the report. The X0 calculation gave 369.92 ps with C6/I5 and
the 1.10 multiplier. None of these control reports covers an unknown grade.

### Prepare a timing probe without hardware

The [four-pin probe](../../tests/nextpnr/timing_probe.v) keeps register,
carry and LUT paths observable. The [generator](../../tests/nextpnr/check_gowin_timing_probe.py)
creates separate inputs for each of the nine parts and two known grades.
It reuses the [serial CRC pin assignments](untimed_serial.csv) for the same
packages. These pins are for software tests. Do not program a board.

```powershell
python tests/nextpnr/check_gowin_timing_probe.py --work timing-inputs
```

1. Start with one of the two control directories. Read the exact device
   and order code from `target.json`. Directory names replace the slash
   in a speed grade with an underscore.
2. In an independent timing tool that supports the exact part, use
   `timing_probe.v` with top module `timing_probe`, `pins.cst` and
   `clock.sdc`. The 20 ns clock is a test constraint. Keep the same
   software version and operating conditions for the comparison. Record
   the silicon revision, corner, supply and temperature with each result.
3. Save detailed setup and hold paths. For a Gowin HTML report use
   [the report reader](#compare-an-exact-part-timing-report) with the
   exact printed part. Check the controls before trying an unknown grade.
   If the tool lacks that grade, leave the result open. Substitution
   would invalidate the comparison.
4. Inspect the individual logic delays and short connections. Repeat with
   other designs and routes. Matching a single frequency, a typical
   corner or one cell type is insufficient to assign a speed grade.

To repeat the [LogicRook checks](timing_probe.csv) with the native CLI and
the accelerated packer, use a fresh directory. Omit `--readback` if the
packer is unavailable. The script passes the same 50 MHz target to the
CLI. The nine untimed builds ignore it.

```powershell
python tests/nextpnr/check_gowin_timing_probe.py --work timing-checks --cli $cli --readback gui/target/release/toolchain/gowin-pack
```

All eleven designs passed 2,000 simulation cycles and formal equivalence
with 48 registers. Both controls met the test clock. The nine untimed
builds each produced four hypotheses, no Fmax and exit code 3. A second
run reproduced all eleven images and compared each decoded configuration
and device ID with the routed design. These results cover the LogicRook
builds only. We have no independent timing reports for the nine parts.

The [probe model results](timing_probe_models.csv) contain the 36
comparisons from Fast build. The 13 labels identify leads to investigate.
All rows remain unverified. The `image_sha256` value links each row to the
[probe build](timing_probe.csv). To recreate `models.csv`, add
`--objective fast-build` to the preceding command and use a new directory.
The separate `checks.csv` keeps the actual timing result empty for the nine
parts. The four models per route do not define a safe frequency range.

### Compare setup and hold at a proposed clock

The [margin diagnostics](../../patches/nextpnr-gowin/0012-model-margins.patch)
record the longest full-cycle and half-cycle delays separately, plus the
worst same-edge hold slack and its register input. They run only after
the original route and report have been saved. The [Studio walkthrough](../../docs/guide/setup.md#compare-timing-models-on-an-untimed-route)
explains how to vary the clock. An assumed 50% duty cycle applies to
opposite edges. Same-edge hold checks exclude inputs from asynchronous
domains and do not depend on the proposed clock.

The [36 margin rows](timing_probe_margins.csv) use the same order codes,
models and image hashes as the path summaries. For this rising-edge
probe the test checks the full-cycle delay against the model frequency
and path sum, looks up the hold endpoint in the routed netlist, and
recalculates both CLI columns from the raw report. All nine untimed
parts and both timed controls passed simulation, formal equivalence
and configuration readback in all three build modes. The eleven images
matched the earlier probe hashes in each mode. These are software
consistency checks. Independent delay data for the exact grades is
still needed.

### Trace a critical path under each model

The [path summaries](timing_probe_paths.csv) identify the longest step for
each of the 36 [Fast build comparisons](timing_probe_models.csv). Match
rows by part and model, then compare the image hashes. A new run with
`--require-paths` requires every comparison to include a clock and an ordered
path. It checks each endpoint against the placed netlist and each routed net
against both connected pins. It recomputes the cell, routing and total delays,
allowing for rounding at six decimal places. It saves the longest steps in
`paths.csv`. Each build's `flow.json` keeps the complete paths.

```powershell
python tests/nextpnr/check_gowin_timing_probe.py --cli $cli --work timing-paths --objective fast-build --require-paths --require-margins --readback gui/target/release/toolchain/gowin-pack
```

We ran all eleven probes in Performance, Minimum area and Fast build.
The nine untimed codes produced 108 complete paths across the three modes.
Simulation, formal checks and configuration readback passed on all 33
builds. The two controls in each mode kept their normal timing verdicts.
All 36 Fast build model estimates and the eleven image hashes matched
the earlier records. With either the previous CLI or previous router,
the same probe builds still gave the four-row summaries without paths.

For example, the first table for `GW1NZ-ZV1CS16I2` models a 70.041 ns
path. Of that, 47.698 ns is the route from `mix_DFFR_Q_4.Q` to
`state_DFFR_Q_6_D_LUT3_F_I2_LUT4_F.I1` on `mix[9]`. All four tables flag
that connection. The model comparison can guide the next design change
without resolving the operating corner. See the
[Studio and CLI instructions](../../docs/guide/setup.md#compare-timing-models-on-an-untimed-route).

### Collect independent reports for the eleven probes

The [probe generator](../../tests/nextpnr/check_gowin_timing_probe.py) also
writes a `reference.tcl` per part. The file selects the exact part, adds
the three inputs and runs synthesis and place and route. The commands
follow [Gowin's Tcl manual](https://www.gowinsemi.com/upload/database_doc/3262/document/68b8a001a6a92.pdf).
No board connection or programming step is involved. The open-source
LogicRook build requires no Gowin software.

Choose one of the two commands below. Both use Python with `msgpack`
and a directory containing the pinned Apicula data files. Use a new
work directory for every run. Keep reports local and observe the
reference tool's license.

* To collect reports with a separately installed Gowin tool, set
  `$gwSh` to the full path of its `gw_sh` executable. Each part runs
  in its own directory with a ten-minute limit and a `reference.log`.
* For offline inspection, set `$saved` to a directory containing one
  folder per order code, as generated by the probe script. Keep the
  underscore in place of the slash. Each folder should contain exactly
  one `*_tr_content.html` anywhere below it. HTML alone cannot confirm
  the original inputs or operating conditions. Check those separately.

```powershell
$ap = "gui/target/release/toolchain/gowin-pack/apycula"
python tests/nextpnr/check_gowin_timing_probe.py --work live-comparison --gw-sh $gwSh --apycula $ap
```

```powershell
$ap = "gui/target/release/toolchain/gowin-pack/apycula"
python tests/nextpnr/check_gowin_timing_probe.py --work offline-comparison --reports $saved --apycula $ap
```

Read `reference.csv` and each available `comparison.json`. The controls
must match their named tables. An unknown part needs a unique cell
match and a matching control on the same die and tool version before
the script flags a hypothesis for review. Even then, inspect unexplained
short routes, verify operating corners and repeat with other designs.
The model column identifies the best candidate even on an inconclusive
row. Exit 3 indicates incomplete evidence. Exit 0 means all rows are
available for review. Neither changes the catalog or issues a timing verdict.

We checked all eleven command sequences using a Tcl interpreter with
stand-in commands. Offline inspection matched 24 distinct cell samples on
the published GW1NZ C6/I5 control and rejected a GW2A PG256 report for
the PG256E control. The live vendor run and exact-grade reports for the
nine remain outstanding.

### Check the bitstream during a build

[LogicRook's native checker](../../gui/src/engine/gowin/bitstream.rs)
validates the uncompressed image before marking an untimed build
successful. It checks the die ID, frame count, frame width, CRC-16/ARC
for every frame, padding, configuration checksum and footer.
Initialized block RAM adds 256 frames per RAM row. The checksum covers
the main configuration array. The check also runs with `--no-check`.
Look for **frame CRCs** in the build notes. A failure stops the build.

We tested the native check with Windows CLI
`bd2db6c27a4c77a5625ea9b5d22ab66bb22d01899f812e779a32487eced9de71`.
All 36 fresh counter builds (nine codes, two objectives, two packers)
passed the file check, simulation, formal equivalence and the separate
decode audit. The accelerated and stock packers produced identical files
for each case.

The device ID identifies the die. It cannot distinguish packages or
speed grades on the same die. The checks below compare the actual
configuration bits against the intended route separately. They do not
measure silicon timing.

### Decode the saved configurations

Install the [accelerated packer](../../docs/guide/setup.md#gowin-with-oss-cad-suite).
Run these audits with the same Python interpreter used to install it.
The reader checks each frame CRC, the device ID and the dimensions of the
image. It compares the decoded bits with a fresh reconstruction of the
expected fuses from `post_pnr.json` using the same Apicula revision.

```powershell
$pack = ".\gui\target\release\toolchain\gowin-pack"
python -B tests/nextpnr/check_gowin.py --untimed --cli $cli --suite $env:FPGAFLOW_GOWIN --work untimed-performance --audit --readback $pack
python -B tests/nextpnr/check_gowin.py --untimed --cli $cli --suite $env:FPGAFLOW_GOWIN --objective minimum-area --work untimed-area --audit --readback $pack
```

All 18 trial images matched. Each GW1NZ-1 image had 333,184 configuration
bits and each GW2A-18 image had 4,530,592. Flipping one data bit in a copy
of a GW1NZ-1 image caused a CRC failure. This checks the saved file against
the software model. It cannot detect an error shared by the packer and its
database, or establish hardware behavior.

### Repeat the serial CRC test with explicit pins

The [serial CRC-32 design](../../tests/nextpnr/serial_crc.v) fits even the
16-ball package. It consumes one data bit per clock and exposes the low
bit of the CRC register. The [18 recorded runs](untimed_serial.csv)
use an explicit four-pin CST, two placement seeds and each objective
on every untimed code. All 36 seeds routed. Simulation and formal checks
passed on the selected implementations, each with 32 LUT4s and 32
flip-flops. Each decoded file matched the expected fuses. No clock
frequency was reported.

Run from the repository root after installing both routers. These are
trial pin assignments with no board or voltage validation. Do not program
the images. The example below uses the first row. For a different trial,
select its row from the table and use a new output directory.

```powershell
$row = Import-Csv results/gowin/untimed_serial.csv | Select-Object -First 1
$lines = foreach ($port in 'clk', 'rst', 'din', 'dout') {
    'IO_LOC "{0}" {1};' -f $port, $row.$port
    'IO_PORT "{0}" IO_TYPE=LVCMOS33;' -f $port
}
$lines | Set-Content -Encoding ascii serial-trial.cst
$device = "$($row.device):$($row.part)"
& $cli build tests/nextpnr/serial_crc.v serial-trial.cst --top serial_crc --device $device --freq 101 --objective $row.objective --seeds 2 --rebuild -o serial-trial
if ($LASTEXITCODE -ne 3) { throw "Expected an untimed build" }
$flow = Get-Content serial-trial/flow.json -Raw | ConvertFrom-Json
$flow.seeds
$flow.check.state
$flow.formal.state
(Get-FileHash serial-trial/design.fs -Algorithm SHA256).Hash -eq $row.image_sha256
```

Expect two successful seeds with blank MHz, two `pass` results and a
matching hash on the tested toolchain. The 101 MHz argument exercises
the warning about ignoring the target on an untimed part.

On WLCSP16 the example assigns `din` to D2. Trying D3 instead produced
a dedicated routing warning on the data net `din_IBUF_I_O[2]` in Performance
and `din_IBUF_I_O[1]` in Minimum area. The clock still used a global spine. LogicRook now checks the routed connections to clock inputs
before labeling a warning as a clock fallback. Check the named net in
`best.log` and review its pin assignment.

Run the [serial CRC regression](../../tests/nextpnr/check_gowin_serial.py)
to repeat all 18 builds and the four alternate pin checks. Set `$pack`
as in the decode audit above. Use a fresh work directory. The Windows CLI
(`f931feae32c391bd288c7262e69e8c94b83431887e49bfd23529ece63a5776ca`)
passed all 22 builds and configuration comparisons.

```powershell
python -B tests/nextpnr/check_gowin_serial.py --cli $cli --work serial-checks --readback $pack
```

## GW1N-1P5C

The [Performance results](gw1n2.csv) and [Minimum area results](gw1n2_area.csv)
cover all eleven additional order codes in LQFP100, LQFP100X, QFN48X
and QFN48XF. Both modes use the LogicRook router. See the
[install and build example](../../docs/guide/setup.md#gw1n-1p5c-digital-logic).

**Rebuild earlier GW1N-1P5C images from HDL with the updated CLI and
regenerated graph.** [Apicula issue 607](https://github.com/YosysHQ/apicula/issues/607)
describes unreliable constant connections on this die. All 22 previous
counter routes used at least one suspect switch. The updated graph excludes
the affected VCC aliases and the adapter rejects any route that still uses
one. The tables above contain the 22 rebuilt images. The guards detect the
known pattern and cannot certify unrelated connections.

The [builder](../../scripts/build_gowin_databases.py) generates a graph from the
pinned Apicula GW1N-2 database. The generator leaves PLL sites without
a port map unavailable. The [packing adapter](../../gui/src/engine/gowin/gw1n2_pack.py)
selects Apicula's GW1N implementation with the GW1N-2 tables, which name
GW1N-1P5C as the model. The adapter checks the part, grade and primitive
set, writes uncompressed output and decodes it with Apicula. It requires
IDCODE `0120681B` and a 466 by 1,216 bitmap identical to the encoder's
input. This is a round trip through the same library. The stock
`gowin_pack` launcher does not register this die, so the 298-part
stock comparison excludes it.

All 22 builds used fabric clock routing. No tested input demonstrated
dedicated routing on this graph. Do not rely on the reported clock speed
for board planning. These trials cover ordinary I/O, arithmetic and
flip-flops. They do not establish a working board configuration.

After the optional tool installations, repeat the two checks with fresh
work directories. Add `--audit` to check each saved run.

```powershell
python tests/nextpnr/check_gowin.py --gw1n2 --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw1n2-check
python tests/nextpnr/check_gowin.py --gw1n2 --cli $cli --suite $env:FPGAFLOW_GOWIN --objective minimum-area --work gw1n2-area
```

## Minimum area on Gowin

Use [the objective tutorial](../../docs/guide/build.md#choose-a-gowin-objective)
to compare **Performance** (the default) and **Minimum area**. The latter
uses an [optional placement patch](../../patches/nextpnr-gowin/0002-alu-registers.patch)
to pack registers with arithmetic outputs when the local path and control
signals are compatible. It skips shared sums, pinned registers and conflicting
control sets. Check the number of paired registers in `best.log`.

All 298 [Minimum area counter builds](area_counter.csv) passed with the
same assigned clock pins and register counts as the [default run](counter.csv).
Comparing each part with its default placement, the geometric mean changes
were −68.94% in LUT4 count and +20.28% in estimated Fmax. LUT4 use fell in
292 cases and stayed the same in six. Fmax rose in 286 cases, stayed
the same in nine and fell in the three UBGA225 cases. DFF and ALU counts
were unchanged. This sample
repeats a small counter across order codes, many sharing a die and timing
data. It measures package coverage and gives limited evidence about other
designs. These figures do not measure total silicon area or build speed.

### Comparing the two objectives

The [12 paired builds](registered_area.csv) use the same RTL, CST, target
frequency and seed 1 in both modes. The script records both synthesis
hashes. Performance uses standard Gowin mapping. Minimum area uses
four-input LUTs, two area-flow passes and four exact area recovery
passes in ABC9. It also [packs compatible multiplier registers](#gw1n-and-gw2a-multiplier-paths).
All 24 builds passed simulation and formal verification. Stock Apicula
reproduced all 12 Minimum area images from the selected routes.

| Design | Pairs | Performance LUT4 | Minimum area LUT4 | Estimated Fmax change |
|---|---:|---:|---:|---:|
| Counter | 3 | 40 | 9 | +21.57% |
| CRC | 3 | 2,694 | 2,022 | +18.75% |
| Accumulator | 3 | 2,159 | 1,592 | +32.78% |
| FIR | 3 | 2,955 | 2,032 | +8.99% |
| All | 12 | 7,848 | 5,655 | +20.22% |

Minimum area used fewer LUT4s in all 12 builds. The total fell **27.94%**.
The geometric mean reduction was **45.98%**. Small counters account
for much of the difference. The fabric DFF count fell from 3,732 to
3,220. The checker traces all 512 removed flip-flops to their product
bits and compares clock and reset connections. ALU and DSP counts
stayed unchanged. The GW5A accumulator went from 196.16 to 275.41 MHz
while saving 208 LUT4s. These results compare Minimum area with Performance.

The [previous runs](area.csv) predate the GW1N and GW2A timing
correction. Only those two filter images changed in Minimum area.
The other ten Minimum area images matched the previous SHA-256 values.

The [routing policy](../../gui/src/engine/gowin/logic.rs) tries Router2
when the Minimum area netlist has at least 128 LUTs and consists only of
LUTs, flip-flops, arithmetic cells, ordinary input/output buffers and
constants. Other designs use the standard router. On a routing failure,
missing output file, missing or insufficient clock estimate, reported hold
violation or clock routing fallback, LogicRook retries that seed with Router1.
The rejected log is `s<seed>.router2.log` in the build directory. An
explicit cancellation stops the build. The final timing verdict comes
from the selected route. A GW5A CRC test at 900 MHz exercised the retry
and correctly reported a missed target.

The [earlier comparison](before_lut4/area.csv) held synthesis constant.
It measured only the register placement change on 11 pairs. Its GW5A
accumulator used a different clock pin.

## Gowin Fast build

[Fast build](../../docs/guide/build.md#choose-a-gowin-objective) is an
optional objective. It starts with Minimum area's four-input LUT mapping
and arithmetic register placement. It omits the final ABC9 `&mfs` pass.
The two objectives produced identical synthesis files on these twelve
cases. Other designs can have different LUT counts.

[Routing policy](../../gui/src/engine/gowin/logic.rs) still requires at
least 128 LUTs to try Router2. Fast build extends the eligible cell set to
supported multipliers when the matching timing database and router are
installed. It selects alternate weights for those networks. Other special
blocks, missing delay models and untimed grades exclude this optimization.
A failed route, missing output, missed clock, hold warning or clock routing
fallback triggers a Router1 retry with the same inputs and seed.

The [subsequent parity pass](#gowin-parity-mapping) changes Fast build
on the parallel CRC. Use those results for the latest comparison.

### Comparison with the previous release

The [summary](fast_summary.csv) and [raw trials](fast_trials.csv) compare
the previous local CLI with Minimum area against the updated local CLI
with Fast build. Both used the same toolchain, source, pins, seed 1 and
clock target. Each time covers one fresh CLI invocation from HDL through
export of the bitstream. Sample 0 includes simulation and formal verification
and is excluded from the speed calculation. The next three runs alternated
which mode ran first and used `--no-check`. Each had to reproduce the
verified image, synthesized netlist hash, timing and resource counts for
that mode. The stock Apicula packer reproduced all twelve Fast build
images. The times below are medians in seconds.

| Family | Design | Minimum area | Fast build | Speedup | Minimum area MHz | Fast build MHz |
|---|---|---:|---:|---:|---:|---:|
| GW1N | Counter | 0.7227 | 0.7203 | 1.003× | 216.920 | 216.920 |
| GW1N | CRC | 1.9269 | 1.8057 | 1.067× | 112.486 | 112.486 |
| GW1N | Accumulator | 2.4321 | 2.4002 | 1.013× | 113.430 | 113.430 |
| GW1N | FIR | 2.7286 | 1.9954 | 1.367× | 85.412 | 84.509 |
| GW2A | Counter | 0.9318 | 0.9436 | 0.987× | 393.701 | 393.701 |
| GW2A | CRC | 1.9007 | 1.8927 | 1.004× | 241.313 | 241.313 |
| GW2A | Accumulator | 2.9688 | 2.9666 | 1.001× | 228.676 | 228.676 |
| GW2A | FIR | 3.0644 | 2.4146 | 1.269× | 159.566 | 160.798 |
| GW5A | Counter | 1.1536 | 1.1915 | 0.968× | 434.028 | 434.028 |
| GW5A | CRC | 2.0314 | 2.0362 | 0.998× | 289.771 | 289.771 |
| GW5A | Accumulator | 2.2767 | 2.2553 | 1.009× | 275.406 | 275.406 |
| GW5A | FIR | 3.1764 | 2.4333 | 1.305× | 180.832 | 178.476 |

Across twelve paired medians the geometric mean speedup was **1.075×**.
Nine cases ran faster. The frequencies changed on three filters and the
geometric mean across all twelve fell **0.13%**. The filters sped up by
**1.313×**, with a **0.53%** lower geometric mean clock estimate.
Pooled median times fell from 25.314 to 23.055 seconds. The two counters
that slowed down and the GW5A CRC each took less than 40 ms longer.
Short measurements are sensitive to host load.

All twelve pairs retained the same resource counts. The totals across
cases were 5,655 LUT4s, 3,220 fabric flip-flops, 1,432 ALUs and 24
multipliers for each objective. Nine images matched byte for byte. The
three filters changed routing. We also tried the GW2A filter with a 900 MHz
target. Router2 missed and the same seed retried with Router1. The build
correctly reported a timing failure at 159.57 MHz even though simulation
and the next-state proof passed.

These speed ratios compare two local builds. The [stock comparison](#overall-results-against-stock)
uses different runs and cannot be multiplied by these ratios. The stock
GW1N and GW2A filter databases omit multiplier paths, so we still lack a
comparable stock clock for two designs. No board was programmed.

### Why the multiplier routes use alternate weights

The [routing experiment](fast_routes.csv) used five seeds per family.
For each seed the three routing choices used the same placement. We checked every cell name and
site for each seed. The recorded placement hash covers sorted pairs of
cell name and `NEXTPNR_BEL`. All 45 routes met the 50 MHz test target.
Compared with Router1, default Router2 sped up place and route by 1.55×
and lowered the geometric mean frequency by 2.30%. With alternate weights
the speedup was 1.44× and the decrease was 1.10%. This comparison ran each
configuration once, with alternate weights last. The full build comparison
above tests the selected settings with alternating run order.

To repeat it, use the Minimum area filter builds from the command below.
Start from `out/route_input.json` where present and `out/synth.json`
otherwise. Use the same `pins.cst`, `gowin-area` router and [multiplier
graphs](../../docs/guide/setup.md#gw1n-and-gw2a-multiplier-timing).
For each seed from 1 to 5, run with `--router router1`,
`--router router2` and `--router router2 --router2-alt-weights`.
Use `--report` and `--write` to record timing and placement.

### Full catalog checks

With the new Fast build CLI, 309 timed counter builds reproduced
[the 298 main rows](area_counter.csv) and
[the 11 GW1N-1P5C rows](gw1n2_area.csv) from Minimum area. All
[nine untimed counter rows](untimed_area.csv) also matched. We compared
every field by device and exact order code, including the selected clock
pin, estimated frequency where available, utilization, simulation and
formal results, and bitstream hash. These small designs exercise the
synthesis and placement settings. They fall below the Router2 threshold.

The [four-pin probe](#prepare-a-timing-probe-without-hardware) reproduced
the [eleven earlier results](timing_probe.csv) byte for byte as a CSV.
All eleven configuration and device ID checks passed. The nine unknown
grades still had four hypotheses per route and no Fmax. These tests
provide no additional evidence for assigning speed grades.

We also reran the [16 Fast builds on 7-series parts](../series7/delays/summary.csv)
with the new CLI. All retained their clock estimates and configuration
image hashes outside timestamps, and passed simulation, formal
equivalence and configuration readback.

### Repeat the build checks

Use the [setup instructions](../../docs/guide/setup.md#gowin-with-oss-cad-suite).
Install the area router, optimized packer and product graphs for GW1N-9C,
GW2A-18C and GW5A-25A. Set `$previous` and `$cli` to the two CLI executables
in the installation. The trial CSV records both executable hashes. Use
the same CLI for both arguments to compare objectives within a release.

```powershell
python scripts/compare_gowin_fast.py --baseline $previous --cli $cli --suite $env:FPGAFLOW_GOWIN --work fast-results
python tests/nextpnr/check_gowin.py --objective fast-build --cli $cli --suite $env:FPGAFLOW_GOWIN --work fast-counters --jobs 6
python tests/nextpnr/check_gowin.py --objective fast-build --cli $cli --suite $env:FPGAFLOW_GOWIN --work fast-untimed --untimed
python tests/nextpnr/check_gowin_timing_probe.py --objective fast-build --cli $cli --work fast-probes --readback gui/target/release/toolchain/gowin-pack
```

Repeat the counter commands with `--audit --match-area`. For the untimed audit, add
`--readback gui/target/release/toolchain/gowin-pack` to compare the
decoded configurations with the routes. These checks use trial pins.
Do not program their images.

## Speed and utilization versus OSS CAD Suite

The [paired results](summary.csv) and [raw timings](trials.csv) cover a
counter and CRC on GW1N-9C, GW2A-18C and GW5A-25A with the default Performance objective. The columns show geometric
means of ratios for matched builds. Speedup divides the stock time by the
LogicRook time. The other columns show changes relative to stock.

| Design | Build speedup | Estimated Fmax | LUT4 | DFF |
|---|---:|---:|---:|---:|
| Counter | 5.02× | -2.86% | +44.22% | 0.00% |
| CRC | 2.17× | +1.09% | +0.93% | 0.00% |
| All six builds | 3.30× | -0.91% | +20.65% | 0.00% |

The counter has so few LUTs that a small absolute increase changes the ratio
considerably. On GW1N, the stock route has six pass-through LUTs and the
LogicRook route has fourteen. Each also has one logic LUT. Absolute counts
are in the paired results. Resource columns use the final routing report.
These measurements fall short of the 10× speed, +20% Fmax and −50% area goals.

The reference uses stock Yosys, nextpnr-himbaechel and gowin_pack.
LogicRook uses its bundled synthesis, the same suite router and the accelerated
Apicula installation. Both builds use the same pin file, top, clock target
and seed 1. Both toolchains run on a local SSD. Every case starts with one
verified LogicRook build. Sample zero warms up each toolchain, followed by
three measured builds with alternating execution order. Each median includes
synthesis through packing. Stock time sums the three tool invocations.
Simulation and formal checks are outside both timings. Each timed LogicRook
image matches its verified build. Different placements between toolchains
can produce different images. This is separate from the packer comparison
for identical routes. Each trial CSV records the clock constraint and
pin file hash. All resource figures come from the final routing reports.
The [previous Performance comparison](before_lut4/summary.csv) and
[raw samples](before_lut4/trials.csv) measured 2.41× speed. The new run
kept every bitstream, resource count and timing estimate unchanged while
extending packer preloading to the other Gowin dies.

To reproduce, use a fresh work directory and [the benchmark script](../../scripts/benchmark_gowin.py)
after setting up the tools below.

```powershell
python scripts/benchmark_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gowin-bench --top counter --top crc8
```

### Minimum area versus stock

The [Minimum area results](area_summary.csv) and [raw timings](area_trials.csv)
come from a separate run with the same six pairs. The clock targets, pin
file hashes and stock bitstream hashes match the Performance comparison.
Each build uses the area mapping and the LogicRook area router.

| Design | Build speedup | Estimated Fmax | LUT4 | DFF |
|---|---:|---:|---:|---:|
| Counter | 4.95× | +18.09% | −67.27% | 0.00% |
| CRC | 3.57× | +20.05% | −24.24% | 0.00% |
| All six builds | 4.20× | +19.06% | −50.20% | 0.00% |

Each counter used three LUT4s, down from seven on GW1N, ten on GW2A and
eleven on GW5A. The small counts have a large effect on the geometric
mean. Across all six builds, LogicRook used **2,031 LUT4s** and stock used
**2,697**, a **24.69%** reduction in total count. The CRC circuits used
669 LUT4s on both GW1N and GW2A and 684 on GW5A. DFF and ALU totals were
unchanged. None of the six pairs met all three targets individually.

The [earlier Minimum area results](before_lut4/area_summary.csv) and
[raw samples](before_lut4/area_trials.csv) measured 2.48× build speed,
+9.26% estimated Fmax and −42.52% LUT4 usage by geometric mean. Earlier
counter images are unchanged. All three CRC images changed with the new
mapping. The tests require matching stock constraints and images.

To repeat this comparison, install the area router and accelerated packer
as described below. Run the following commands from the project root.
The last two commands audit the published results without invoking FPGA tools.

```powershell
python scripts/benchmark_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gowin-bench-area --top counter --top crc8 --objective minimum-area
python scripts/check_fpga_benchmarks.py results/gowin
python scripts/check_fpga_benchmarks.py results/gowin --prefix area_
```

## Gowin parity mapping

Fast build can share XOR terms before routing. We compared two Windows
releases on the same [parallel CRC design](../../designs/crc8_hx1k/crc8.v)
with fixed pins, seed 1, a 50 MHz target and the same accelerated packer.
Both releases used identical Yosys output and the same Router2 executable.

| Die | Previous MHz | Updated MHz | Previous LUT4 | Updated LUT4 | Previous checked time | Updated checked time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| GW1N-9C | 112.49 | 133.64 | 669 | 656 | 2.624 s | 2.569 s |
| GW2A-18C | 241.31 | 264.83 | 669 | 656 | 2.648 s | 2.653 s |
| GW5A-25A | 289.77 | 336.13 | 684 | 656 | 2.645 s | 2.714 s |

The geometric mean estimated frequency increased **14.79%** and physical
LUT4 use fell **2.67%**. All designs used 400 registers and no DSPs.
[Checked build times](parity_checked_summary.csv) were essentially flat
at 0.21% longer overall. The GW5A case took 2.60% longer.
[Builds without verification](parity_summary.csv) took 0.58% longer overall.
These results apply to this design and these three grades. All clock
frequencies are post-route estimates. No board was programmed.

### What the mapper checks

The [shared XOR search](../../gui/src/engine/parity/basis.rs) groups
input signals that occur together across many outputs. It searches for
a small set of intermediate XORs. For Gowin each term can use up to four
inputs. A balanced tree handles wide reductions. The [independent
expansion](../../gui/src/engine/parity.rs) compares each output's inputs
and inversion against the original, cancelling repeated variables in
both expressions. The plan must remove logic LUTs. Constraints, unknown
cells or exhausted search limits can cause a design to retain its
original mapping.

The [Gowin adapter](../../gui/src/engine/gowin/lut.rs) puts signals
with more preceding logic on the faster LUT inputs. It recalculates
each truth table for the new pin order. Spare inputs have identical
results at 0 and 1. In these CRCs the mapper reduced 613 or 628 logical
LUTs to 600. The router added 56 pass-through LUTs for registers.

The [transition proof](../../gui/src/engine/transition.rs) uses the original
synthesis result. ABC first checks for equivalent logic in the two
representations. The final SAT comparison covers clocks, outputs and
next states. Tests with deliberate data, clock, reset and output errors
must fail. The normal timeout and fallback apply.

### Repeat the comparison

Use the previous CLI in `$prev` and the updated CLI in `$cli` with the
same toolchain. Each command uses a new work directory.

```powershell
python scripts/compare_gowin_fast.py --parity --checked --baseline $prev --cli $cli --suite $env:FPGAFLOW_GOWIN --work compare-parity-checked
python scripts/compare_gowin_fast.py --parity --baseline $prev --cli $cli --suite $env:FPGAFLOW_GOWIN --work compare-parity
```

Both the [checked trials](parity_checked_trials.csv) and the
[build-only trials](parity_trials.csv) use one verified warmup per
release and target, followed by three fresh trials in alternating
order. The times in the table are medians of those three trials. All
verified runs compared 31,584 output bits over 2,000 cycles with no
unknowns or mismatches and passed the 400-register proof. Each measured
image matched the corresponding verified warmup. Stock Apicula also
reproduced the three updated warmup images in each run.

### Two CRC polynomials across three seeds

We repeated the comparison on the same circuit with two feedback
polynomials, CRC-32 (`edb88320`) and CRC-32C (`82f63b78`). Only the
constant changed. The updated mapper can now combine five to seven terms
with two four-input LUTs when one LUT is insufficient. This enabled
sharing on CRC-32C. The CRC-32 routes retained the previous optimization.

The [route results](parity_routes.csv) include the CLI hashes and all
36 estimated frequencies. Each pair used identical RTL, Yosys output,
pins, a 50 MHz target and the same Router2 seed. All 18 matched pairs
improved. The geometric mean gain across seeds was **14.23% for CRC-32**
and **35.90% for CRC-32C**, or **24.59%** across these two versions of
one workload. Physical LUT4 counts fell 2.67% and 5.54% respectively.
All builds still used 400 registers and no DSPs.

The table shows the route selected out of three seeds for each build.
We ran simulation and formal equivalence on all 12 selected routes.
Stock Apicula reproduced the six selected updated images byte for byte.
This experiment measures post-route estimates. The single-seed elapsed
times above were collected before adding support for five to seven terms.

| Die | Polynomial | Previous MHz | Updated MHz | Previous LUT4 | Updated LUT4 |
| --- | --- | ---: | ---: | ---: | ---: |
| GW1N-9C | CRC-32 | 112.486 | 141.985 | 669 | 656 |
| GW1N-9C | CRC-32C | 88.261 | 138.313 | 726 | 688 |
| GW2A-18C | CRC-32 | 251.446 | 290.360 | 669 | 656 |
| GW2A-18C | CRC-32C | 194.250 | 273.898 | 726 | 688 |
| GW5A-25A | CRC-32 | 291.800 | 336.134 | 684 | 656 |
| GW5A-25A | CRC-32C | 231.107 | 295.946 | 733 | 688 |

To repeat the three-seed comparison, use the same previous CLI and a
new work directory.

```powershell
python scripts/compare_gowin_fast.py --baseline $prev --cli $cli --suite $env:FPGAFLOW_GOWIN --parity-routes --work parity-routes
```

## Gowin packing speed

The updated accelerated packer loads precompiled Apicula modules and writes
uncompressed frames in batches. We compared **Fast build** with its previous
release on Windows. Across 12 cases, the geometric mean of median elapsed
times fell from 1.752 s to 1.582 s, a **9.68% reduction** (1.107× speedup).
These times include synthesis, routing, packing and process startup.
The comparison uses a different baseline from the stock suite measurements.

| Design | Previous time | Updated time | Time saved |
| --- | ---: | ---: | ---: |
| Counter | 0.901 s | 0.660 s | 26.78% |
| Parallel CRC | 1.915 s | 1.820 s | 4.97% |
| Accumulator | 2.439 s | 2.358 s | 3.33% |
| FIR filter | 2.237 s | 2.213 s | 1.06% |

Each row gives equal weight to GW1N-9C, GW2A-18 and GW5A-25A.
Ten cases got faster. The GW2A filter rose from 2.271 to 2.490 s
and the GW5A CRC from 1.948 to 1.967 s. Three timed repetitions per
case limit how precisely we can interpret small differences.

The [96 builds](packing_trials.csv) used seed 1, fixed pins, fresh outputs
and alternating order. For each release we verified one warmup per case
with simulation and formal equivalence. The three timed builds skipped
those checks and had to match the verified run. We also repacked each
updated warmup with the suite packer. All 12 [image hashes](packing_summary.csv),
resource counts and frequency estimates matched across releases.

The raw synthesis hashes differ because Yosys writes absolute library
locations. The second hash replaces only the installation prefix in
`src` attributes. All eight referenced library files matched byte for byte.
The counter sweep across all 318 parts reproduced the earlier results for
[298 timed parts](area_counter.csv), [11 GW1N-1P5C parts](gw1n2_area.csv)
and [nine untimed parts](untimed_area.csv).
The nine untimed configurations and all [eleven timing probes](timing_probe.csv)
also passed independent file decoding. No board was used.

To reproduce, keep the previous Fast build CLI and toolchain with its
original accelerated packer. Use a separate copy for the updated
[packer installation](../../docs/guide/setup.md#gowin-with-oss-cad-suite).
Keep the suite, synthesis libraries, device graphs and routers identical.
Pass the two toolchain roots as `$beforeKit` and `$afterKit` and their
corresponding CLI paths as `$prev` and `$cli`.

```powershell
python scripts/compare_gowin_fast.py --baseline $prev --cli $cli --packers --baseline-toolchain $beforeKit --toolchain $afterKit --suite $env:FPGAFLOW_GOWIN --work compare-packing
```

## Gowin router comparison

The [Gowin router patch](../../patches/nextpnr-gowin/0006-index-global-routes.patch)
indexes wires by tile. Global clock searches reuse their queue and track
the first legal path to each wire. Router2 also looks up wire indices by
tile while retaining its original wire order. The change applies only to
LogicRook's Gowin builds of nextpnr.

On the [12 Minimum area pairs](router_summary.csv), the geometric mean
speedup over the preceding LogicRook router was **1.117x** for a full
implementation and **1.196x** for placement and routing. The full run
includes CLI startup, synthesis, one seed, routing and bitstream generation.
It excludes simulation and formal checks. The largest gain was the GW2A
accumulator. All three counter results were within 2% of the previous time.
Treat small differences as noise.

| Target | Design | Previous seconds | Updated seconds | Speedup |
|---|---|---:|---:|---:|
| GW1N-9C | acc8 | 3.347 | 2.358 | 1.42x |
| GW2A-18C | acc8 | 4.377 | 2.868 | 1.53x |
| GW5A-25A | acc8 | 2.357 | 2.137 | 1.10x |
| GW2A-18C | counter | 0.878 | 0.881 | 1.00x |

The [96 trials](router_trials.csv) use the same Windows CLI
(`4634fa733a1ed1a812f7ee92b5a17e977fe182d63fba89acf7e5ad0a360d1c5b`),
RTL, package, trial CST, frequency, synthesis tools, chip databases and
accelerated packer. Sample zero runs each router with simulation and
formal checks enabled. Both passed on all 12 pairs. Each median uses
three more fresh `--rebuild --no-check` runs per router, alternating the
order. Every configuration image matched byte for byte. The synthesized
designs, routes and timing reports also matched after normalizing the
absolute Yosys library path and removing the run-specific CST filename.
The comparison checks CST contents separately. Clock speeds and resource
counts were unchanged. The [comparison with stock tools](#overall-results-against-stock)
was a separate experiment. Its ratios use a different baseline.

The previous area executable had SHA-256
`b94d315b7deb762d178543419feb53ec377dda2b60a4b37535a8dafe45156fdd`.
The updated one had SHA-256
`eb5103624f3f356baab35e3914be977c7617b025c967ed1d4a53d1aaad1a7fad`.
With both new router builds installed in a test toolchain we also ran
the 309 timed counter cases in Performance and Minimum area. All 618 results matched
the published rows. Performance continues to use the suite router on
standard grades that do not need a LogicRook extension.

To repeat the comparison, keep a copy of the previous toolchain before
upgrading. The two toolchains should differ only in their routers. Install
the GW5A-25A graph and accelerated packer in both. The
[comparison script](../../scripts/compare_gowin_router.py) checks the
build manifests and supporting files. Supply an unused work directory.

```powershell
python -B scripts/compare_gowin_router.py --cli $cli --suite $env:FPGAFLOW_GOWIN --previous .\saved-toolchain --candidate .\gui\target\release\toolchain --work .\router-comparison
```

### Reusing placement and routing costs

The [placement patch](../../patches/nextpnr-gowin/0010-placement-and-routing-costs.patch)
recomputes criticality weights after each timing pass. It still evaluates
the delay of moved connections and preserves the order of cluster moves
and rollback. The router avoids a source resistance lookup when the load
is zero. Router2 reuses wire costs and computes a distance estimate only
when a wire can enter the search queue.

Across [12 Fast build comparisons](placement_summary.csv), the geometric
mean speedup over the previous LogicRook router was **1.053x** for placement
and routing and **1.030x** for the implementation through bitstream generation.
Placement and routing took 8.6% less time across the six accumulator and
filter cases. Full implementation improved in ten cases. The GW1N counter
and GW2A accumulator took 2.5% and 5.7% longer respectively. Two measured
pairs per case give a short comparison and small changes may be noise.

The [72 Windows builds](placement_trials.csv) used the same CLI
(`7e3a62a083b03ab029433679116897cc8d4fbd36f139019fe667733324282b46`).
Each router ran one verified warmup per design. Simulation and formal checks
passed on all 24 warmups. Two more runs per router used fixed pins, one
seed, `--rebuild` and `--no-check`, reversing order between pairs.
Each time in the summary is the median of those two measurements.
All configurations matched byte for byte. Normalized synthesis, route and
report hashes, resource counts and clock estimates also matched. These
measurements use the previous LogicRook build as the baseline.

A separate Fast build counter run covered all 318 order codes. All 309
timed results and nine untimed results matched the published Minimum
area rows including the image hashes. The nine untimed builds also
passed configuration readback. These are software checks with trial pins.

Keep a copy of the toolchain before updating both Gowin routers. The
previous area router had SHA-256
`da22da94dab22462408e2fce4a8e320aa0da55cdaf712e3e3825b77c83bc59df`.
The tested area router had SHA-256
`a092d52115f0a1ffdeb1c88cadc8846d592960356338357ceb9fe544c0dc699e`.
The only patch changes were the placement patch and the
[model path diagnostics](../../patches/nextpnr-gowin/0011-model-paths.patch).
The latter run only on explicitly untimed parts. To repeat the experiment
with the same multiplier databases and packer, run

```powershell
python -B scripts/compare_gowin_router.py --cli $cli --suite $env:FPGAFLOW_GOWIN --previous .\saved-toolchain --candidate .\gui\target\release\toolchain --work .\placement-comparison --change placement --objective fast-build --repetitions 2
```

### Routing high-fanout signals

In the [source search patch](../../patches/nextpnr-gowin/0013-share-source-search.patch)
the router explores the first three connections from a segment driver
once. It does the same for four connections on clocks with at least
128 sinks. Each sink still searches backwards. At the first shared wire,
the router follows the first legal incoming connection that reduces
the remaining distance by one. This preserves the uphill search's tie
order. Each search keeps the original filters and binding checks. The
cache lasts for one net. If the forward search would exceed 32,768
wires, the router discards it and uses the ordinary backwards search.

The [96 fresh builds](fanout_trials.csv) used the Windows release CLI
`74128b90d061e673b747c74181fb01198ac81f8567a4226dc31d02e59f6b0736`.
Both sides ran Fast build, seed 1, with simulation and formal equivalence
enabled for all 96 builds. The first pair established trial pins and warmed the tools. Each
of the next three pairs used the same explicit pins, with the order
reversed between pairs. The [summary](fanout_summary.csv) uses the median
of the three measurements per router and design. Complete build time
includes verification and export. The routing column includes placement,
routing and the router's timing analysis. All measured builds used
`--rebuild`. Each pair had matching bitstreams, timing reports, routed
netlists, synthesized designs and pins. The comparison normalizes
directory names in JSON and compares configuration bytes directly.

Across the 12 cases, the geometric mean speedup over the previous
LogicRook router was **1.115× for placement and routing** and **1.055× for
the complete checked build**. These correspond to 10.35% and 5.23% less
time respectively. Seven complete builds got faster. The largest
reductions were on the GW2A accumulator (23.6%), GW2A filter (19.0%)
and GW1N accumulator (16.3%). The GW2A and GW5A counters took 3.4% and
3.9% longer, and the GW5A filter took 1.7% longer. Two other cases
changed by less than 0.1%. Changes this small can be run-to-run noise.

| Family | Checked build time | Placement and routing time |
| --- | ---: | ---: |
| GW1N-9C | −5.5% | −9.3% |
| GW2A-18C | −10.5% | −19.8% |
| GW5A-25A | +0.7% | −1.0% |

Each row weights the counter, CRC, accumulator and filter equally.
The comparison uses the previous LogicRook release as its baseline.
Clock estimates and resource counts were unchanged.

All 318 counter builds with Fast build matched the published Minimum
area rows. This includes 309 estimated clock rates and all 318 image
hashes. The nine untimed cases also passed configuration readback. These
tests used trial pins. They do not establish hardware operation or verify
new timing grades.

The old router ran from the release folder and the candidate from a
staging folder. In a separate Windows startup check, the old binary
took 15 ms for `--version` in the release folder and 26 ms from a test
folder. The new binary took 25 ms from a sibling folder. Ten alternating
counter runs per router and family in those sibling folders gave median
elapsed times within 2 ms of one another. The checked results above use
the original unadjusted times.

The [separate PicoRV32 replay](fanout_pico.csv) uses a single RV32IM tile
from the [two-core design](../../designs/multi_rv2_ecp5/multi_rv2.v) with
the repository firmware and the GW2A-18C package. It prepares one mapped
netlist and one CST. Each router reads those exact files in its own
process. Seed 1 runs the previous router first. Seed 2 reverses the order.
Times include placement, routing and writing the design and timing report.
They exclude synthesis, bitstream generation and verification. We checked
the two routers' output bytes at both seeds and checked seed 1's timing
report against the preparation build. The replay uses trial pins and
does not run simulation or formal equivalence.

| Seed | Previous | Updated | Estimated MHz | LUT4 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 14.169 s | 10.750 s | 105.697 | 2,375 |
| 2 | 14.775 s | 11.025 s | 101.204 | 2,375 |

Both routed designs and timing reports were byte-identical within each
seed. This is a two-seed result on a single device.

To reproduce the comparison, keep a copy of the previous toolchain at
`.\saved-toolchain`. Its area router has SHA-256
`170985b92ec9cbfdd49ba608d225927df51085067985a783f2b58f07f9709462`.
Build both new routers using the [installation instructions](../../docs/guide/setup.md#gowin-with-oss-cad-suite).
The script checks the manifests, router hashes and common tool inputs.
Use fresh output directories.

```powershell
$routers = @("--cli", $cli, "--suite", $env:FPGAFLOW_GOWIN, "--previous", ".\saved-toolchain", "--candidate", ".\gui\target\release\toolchain", "--change", "fanout", "--objective", "fast-build")
python -B scripts/compare_gowin_router.py @routers --work fanout-check --checked --repetitions 3
python -B scripts/compare_gowin_router.py @routers --work fanout-pico --pico
python -B tests/nextpnr/check_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work fanout-timed --objective fast-build --match-area
python -B tests/nextpnr/check_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work fanout-nine --objective fast-build --match-area --untimed
```

## GW1N and GW2A multiplier paths

The stock device graphs omit timing through MULT9X9 and MULT18X18. For
the FIR design, the stock graph gave 255 entries in nextpnr's detailed
net timing report. Adding the combinational paths raised this to 511,
covering the 256 extra register inputs. Earlier GW1N and GW2A FIR clock
comparisons used incomplete paths. **Exclude those ratios from Fmax
claims.** The LUT and flip-flop counts remain physical counts.

[Install the graph and router](../../docs/guide/setup.md#gw1n-and-gw2a-multiplier-timing)
for the appropriate die. The [graph generator](../../patches/nextpnr-gowin/0008-multiplier-delays.patch)
adds both operands for the static controls inferred by Yosys. The
[router](../../patches/nextpnr-gowin/0009-output-register.patch) selects
a separate clocked variant for MULT18X18 with OUT_REG. With
[patch 0015](../../patches/nextpnr-gowin/0015-small-output-registers.patch),
MULT9X9 uses the subset of the same timing arcs for its nine inputs
per operand and eighteen output pins. See the
[Apicula MULT field analysis](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/doc/agent/timing.md)
for the register selectors and hold adjustment.

**Model assumption.** For the internal output register, input setup
uses element 2 of `clk_mdias_0` or `clk_mdibs_0`. We add the larger of
the operand's bypass delay and `clk_mout_0` to account for the multiply.
This extra allowance is a LogicRook planning estimate. Using just the
setup field gave an apparent 727.27 MHz in a small GW2A-18C test. With
the allowance the B input has 3.875 ns of setup and the estimate becomes
210.88 MHz. Clock-to-output uses `clk_mout_1`. Setup for CE and RESET
uses their own fields. Hold subtracts 89 ps on GW1N and 344 ps on GW2A.
There is no hardware validation or guaranteed operating frequency.

### Matched filter routes

For each row, both routes use the same Minimum area `synth.json`, CST,
seed 1, 50 MHz target, router and updated device database. The baseline
routes the synthesis file directly. For the optimized run the
[register mapper](../../gui/src/engine/gowin/dsp/registers.rs) creates
`route_input.json`. The verifier decodes the actual routed signals
and compares with the original synthesis result. The number of cycles
through the filter stays the same.

| Die and grade | Estimated MHz before | Estimated MHz after | LUT4 before and after | Fabric DFF before and after |
|---|---:|---:|---:|---:|
| GW1N-9C C6/I5 | 90.835 | 85.412 | 848 to 592 | 523 to 267 |
| GW2A-18C C8/I7 | 156.250 | 159.566 | 848 to 592 | 523 to 267 |

Each route still uses eight multipliers and 72 ALUs. The change saves
30.19% of LUT4s and 48.95% of fabric flip-flops. Both optimized builds
matched the RTL for 2,000 cycles and passed the next-state proof with
523 logical registers. Stock Apicula independently reproduced both images
byte for byte. The two final estimates changed by −5.97% and +2.12%.

The [stock comparison](registered_fir_summary.csv) and
[raw runs](registered_fir_trials.csv) use the standard benchmark script
with the two families and Minimum area. The paired geometric means
were 2.52× build speed and 38.46% fewer LUT4s. The CSV keeps raw stock
clock readings for diagnosis and marks both pairs ineligible for a
frequency comparison.

With all six databases and both routers installed, run the following
check. It exercises two multiply widths and the registered variant on
each die. It checks the actual critical-path arcs. On the GW2A-18 ES
order code it checks for four diagnostic models and no primary Fmax.

```powershell
python tests/nextpnr/check_gowin_products.py --cli $cli --work product-checks
```

All 28 builds passed simulation and formal equivalence across both widths
and both objectives. In the earlier 21-build test, two further runs
with the graph omitted, GW1N-9C and GW2A-18 ES, withheld the main estimate
and comparison rows. Performance and Minimum area also passed counter verification
and configuration readback on the nine untimed order codes. Each of
the 18 runs recorded four diagnostic rows.

### Smaller multipliers and outputs without reset

The [32 paired builds](output_registers.csv) compare LogicRook before
and after adding registered MULT9X9 support and allowing banks without
reset on both widths. All runs used the same synthesis input, pin
assignments, 30 MHz request and seed 1 within each pair. Each design
used one multiplier. The route used its existing output registers and
preserved the number of logical registers and pipeline stages.

| Changed design | Pairs | LUT4 before and after | Fabric DFF before and after | Estimated clock change |
|---|---:|---:|---:|---:|
| 8-bit signed with reset | 6 | 28 to 20 | 24 to 16 | +14.78% |
| 8-bit signed without reset | 6 | 28 to 20 | 24 to 16 | +17.49% |
| 16-bit signed without reset | 6 | 44 to 36 | 40 to 32 | +13.11% |
| [Unsigned product](../../designs/cov_mulcomb_lifcl/cov.v) | 2 | 28 to 12 | 28 to 12 | +18.66% |
| [Pipelined product](../../designs/cov_mulinreg_lifcl/cov.v) | 2 | 44 to 28 | 44 to 28 | +16.79% |

The first three rows used Minimum area on the six timed dies. Only
eight product bits have consumers in each design. The last two used
Fast build on GW1N-9C and GW2A-18C. For the unsigned example synthesis
produced no VCC cell. The mapper supplies a constant one for the new
clock enable, which the verifier checks on the routed multiplier.

Across the 22 changed pairs, geometric means give 29.98% fewer LUT4s,
32.98% fewer fabric flip-flops and a 15.58% higher estimated clock.
The ten unchanged pairs comprise six already optimized 16-bit products
with reset and four engineering-sample controls without timing. Their
images matched byte for byte. Including controls, LUT4 use fell 21.73%
and fabric flip-flops fell 24.05% over all 32 pairs. Estimated clocks
rose 12.05% over the 28 timed pairs. These small designs exercise one
optimization. They do not measure total chip area or board frequency.

Every build passed 2,000 cycles of simulation and a formal check of
register transitions and outputs. Stock Apicula reproduced all 22
changed images. Clearing only the register parameters in each saved
route changed its image. These modified images serve only as test
controls. Never load them or the automatic pin assignments on hardware.

To repeat the [comparison](../../tests/nextpnr/check_gowin_outputs.py),
use the same Yosys installation and device graphs for both versions.
Run the first command before upgrading the CLI and area router, then
install the updated CLI and router with patch 0015 for the other commands.

```powershell
$test = "tests/nextpnr/check_gowin_outputs.py"
python $test --suite $env:FPGAFLOW_GOWIN --work product-before --cli $cli
python $test --suite $env:FPGAFLOW_GOWIN --work product-after --cli $cli
python $test --suite $env:FPGAFLOW_GOWIN --work product-after --compare product-before
python $test --suite $env:FPGAFLOW_GOWIN --work product-after --compare product-before --audit
```

## GW5A-25A multiplier paths

The [C2/I1 results](products.csv) and [C1/I0 results](products_c1.csv)
cover ten portable designs in Performance and Minimum area on the
GW5A-EV25PG256C package. Both objectives used identical CST files,
a 50 MHz target and seed 1. All 40 builds passed simulation and formal
equivalence. The dot products used four MULTALU27X18 blocks each. The
other designs used one each. No hold violation or dedicated clock
routing failure was reported.

The stock graph omits the hard product path. The
[graph patch](../../patches/nextpnr-gowin/0004-product-delays.patch)
now includes the output ALU. Following the [Apicula timing analysis](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/doc/agent/timing.md#gw5a-dsp)
and [SDF checks](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/tools/timing/dsp_sdf.py#L21-L48),
the builder adds matching transition and corner values before selecting
the minimum and maximum and rounding to picoseconds. For input A it adds
`mult.mdia_mout` and `alu54.md0_dout`. For B it adds `mult.mdib_mout` and
`alu54.md0_cout`. This covers the standalone, unregistered product.
The [test runner](../../tests/nextpnr/check_gw5a_products.py) checks the
reported maximum block delay on each critical path.

| Grade | A to DOUT | B to DOUT | Builds with a timed product | Geometric mean estimated Fmax |
|---|---:|---:|---:|---:|
| C2/I1 | 3.337 ns | 3.347 ns | 18 | 163.93 MHz |
| C1/I0 | 3.871 ns | 3.883 ns | 18 | 141.80 MHz |

The four `mulout` runs have blank delay and frequency columns. Their inputs
feed the multiplier directly from pads, so a register-to-register clock
estimate cannot describe that path. The means exclude these rows.

The [previous C2/I1 run](products_before_alu.csv) used 3.129 and 3.137 ns.
After the correction the geometric mean of the 18 estimates fell 4.33%
from 171.35 MHz. Every pin file matched, and 16 of the 20 images changed.
The model affects placement as well as the reported delays. This is a
comparison of estimates without a board speed measurement.

Install the [GW5A-25A timing database](../../docs/guide/setup.md#gw5a-25a-multiplier-timing)
and both LogicRook routers. Rebuild older graphs. The release CLI SHA-256
was `bf83e5d463a21e0ec578b3a59d66da9f18cfe3526027bd1d0d6f4cf56cbb0c1e`.
The previous CLI SHA-256 was
`d93efb1b3ad86f84d2b62c6e9faec454cb5de375ea5cba58eb8560f8a55dda1f`.

```powershell
python tests/nextpnr/check_gw5a_products.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-products
python tests/nextpnr/check_gw5a_products.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-products-c1 --grade C1/I0
```

Repeat each command with `--audit` to check the saved builds.

### GW5A output registers

The [paired trials](gw5a_registers.csv) used the same synthesis JSON,
pins, part, 50 MHz request and seed in each pair. With
`FPGAFLOW_GW5A_OUTPUT_REGISTERS=untimed`, Minimum area can use the
synchronous output registers inside a MULTALU27X18. Fabric DFFs and their
associated LUTs become available for other logic. The number of logical
registers, DSPs and arithmetic cells stays the same.

| Design | LUT4 before and after | Fabric DFF before and after | Moved | DSPs | Default estimate |
|---|---:|---:|---:|---:|---:|
| FIR | 848 to 592 | 523 to 267 | 256 | 8 | 168.38 MHz |
| Signed multiply | 67 to 35 | 67 to 35 | 32 | 1 | 198.02 MHz |
| Product from input pads | 32 to 16 | 32 to 16 | 16 | 1 | Unmeasured input path |

All three changed designs have **no timing result**. The router leaves
the grade table unset for these routes and writes no critical paths or
frequencies. The CLI returns 3. Performance, Fast build and the ineligible
`mulshared` control retained the original images and clock estimates.

All 12 builds passed RTL simulation and formal equivalence. The verifier
decodes the selected clock, synchronous reset and constant enable from the
routed product and checks against the original synthesis netlist. The FIR
proof matched 523 registers. For each changed route, stock Apicula reproduced
the entire image byte for byte. Setting only the output register parameters
back to bypass in a separate control changed the image in all three cases.
These software checks cannot validate physical operation or registered
setup, hold and clock-to-output timing. Keep trial images off hardware.

See the [filter instructions](../../docs/guide/build.md#try-gw5a-output-registers-without-timing)
and [test script](../../tests/nextpnr/check_gw5a_registers.py). Use a fresh work directory.

```powershell
python tests/nextpnr/check_gw5a_registers.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-oreg
python tests/nextpnr/check_gw5a_registers.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-oreg --audit
```

## Logic and arithmetic checks

The [additional builds](designs.csv) use the same 50 MHz target and seed 1
on GW1N-9C, GW2A-18C and GW5A-25A. The CRC and accumulator passed on all
three. On GW1N and GW2A the FIR routed eight MULT18X18 blocks. Simulation
and formal checks passed with 523 matched registers on each part. The
[verification adapter](../../gui/src/engine/gowin/dsp.rs) handles the
unregistered MULT9X9 and MULT18X18 configurations inferred by
[Yosys](https://github.com/YosysHQ/yosys/blob/main/techlibs/gowin/dsp_map.v).
It reconstructs the buses from individual routed pins, checks sign controls
and rejects unsupported control pins or parameters. Both operands remain
in the formal comparison.

The GW5A FIR row in `designs.csv` records the earlier Performance trial on
clock pin B1, before the pin preference changed. It used 13,488 LUT4s.
Two runs agreed on the packed image and simulation matched for 2,000
cycles. The proof timed out after 55 seconds. The router also reported hold
violations. This row remains unverified and is excluded from the timings.

### Accumulators and filters versus stock

The [accumulator comparison](acc_summary.csv) and [all trials](acc_trials.csv)
cover the same three parts. The [two smaller filter comparisons](gw12_fir_summary.csv)
and [raw timings](gw12_fir_trials.csv) use GW1N-9C and GW2A-18C.
The two older FIR rows use incomplete timing graphs. See the [updated comparison](#matched-filter-routes) for clock and resource results. Both sides use eight hardware multipliers for these two filters. The
GW5A-25A filter has its own table below because the stock synthesis
result uses logic for the products.

| Design | Family | Build speedup | Estimated Fmax in MHz, stock to LogicRook | LUT4, stock to LogicRook |
|---|---|---:|---:|---:|
| Accumulator | GW1N | 3.38× | 80.96 to 113.43 | 704 to 529 |
| Accumulator | GW2A | 4.06× | 153.59 to 228.68 | 705 to 529 |
| Accumulator | GW5A | 4.33× | 201.17 to 275.41 | 748 to 534 |
| FIR | GW1N | 2.68× | 80.90 to 91.51 | 970 to 848 |
| FIR | GW2A | 2.48× | 153.73 to 173.28 | 954 to 848 |

Across the three accumulators, the geometric means were **3.90×** build
speed, **+41.88%** estimated Fmax and **−26.16%** LUT4s. The older two-filter results are retained for reproducibility.

```powershell
python scripts/benchmark_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-acc --top acc8 --objective minimum-area
python scripts/benchmark_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-filters --family gw1n --family gw2a --top fir --objective minimum-area
python scripts/check_fpga_benchmarks.py results/gowin --prefix acc_
python scripts/check_fpga_benchmarks.py results/gowin --prefix gw12_fir_
```

### GW5A-25A arithmetic benchmarks

The [three matched pairs](product_summary.csv) and [raw samples](product_trials.csv)
compare stock OSS CAD Suite with LogicRook Minimum area on the same
GW5A-EV25PG256CC2/I1. All use L2, a 50 MHz clock, seed 1 and identical
constraints within each pair. Each LogicRook image matched its checked
build and an independent stock Apicula repack of the same route.
The speed column measures synthesis through bitstream export. The timed
runs skip proof and simulation on both sides. They disable build reuse.
The frequency column gives nextpnr estimates in MHz.

| Design | Stock to LogicRook | Speed | Fmax | LUT4 | DSP |
|---|---:|---:|---:|---:|---:|
| Shared multiplier | 14.79 to 1.00 s | 14.83× | 111.52 to 207.51 | 1,709 to 68 | 0 to 1 |
| Dot product | 16.41 to 1.35 s | 12.18× | 94.76 to 132.28 | 1,936 to 137 | 0 to 4 |
| Multiply-accumulate | 15.22 to 1.04 s | 14.63× | 112.39 to 153.14 | 1,707 to 33 | 0 to 1 |

The geometric mean was **13.83×** build speed, **+52.40%** estimated Fmax
and **−96.21%** LUT4s. The totals were 5,352 to 238 LUT4s, 78 to 54 ALUs,
226 flip-flops in both flows and six extra DSP blocks. Each pair met the
three targets on this machine. The dot product gained the most from the
new mapping, using 137 LUT4s instead of 202 with the same four DSPs.
These designs deliberately exercise the multiplier mapping. The counter and CRC results above show how the gains
change with the workload.

```powershell
python scripts/benchmark_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-product-bench --family gw5a --top mulshared --top dot --top mac --objective minimum-area
python scripts/check_fpga_benchmarks.py results/gowin --prefix product_
```

### GW5A-25A DSP comparison

The [matched FIR comparison](fir_summary.csv) and [all eight trials](fir_trials.csv)
use a 50 MHz target, pin L2 and seed 1. Both tools used the same Verilog
and CST. Sample zero warms up each toolchain. Medians use the remaining
three samples. Each LogicRook image matched the verified release build and
a stock Apicula repack of that placement. The LogicRook route passed the
2,000-cycle simulation and formal comparison of all 523 registers.

| Flow | Median build | Estimated Fmax | LUT4 | DFF | ALU | DSP |
|---|---:|---:|---:|---:|---:|---:|
| Stock OSS CAD Suite | 227.99 s | 89.42 MHz | 15,219 | 523 | 324 | 0 |
| LogicRook Minimum area | 3.18 s | 180.83 MHz | 848 | 523 | 68 | 8 |

This pair measured **71.65×** build speed, **+102.23%** estimated
Fmax and **−94.43%** LUT4 use relative to stock. The extra eight DSPs
account for much of the LUT reduction. A single multiplier-heavy filter
cannot establish a general speedup or a reduction in overall silicon area.

This historical run omitted the output ALU. The [updated FIR trial](#gw5a-output-registers)
estimates 168.38 MHz for Minimum area, with 848 LUT4s and 523 fabric DFFs.
The table above preserves the earlier build times and model. To run the
benchmark with the current graph, install the tools below and use a fresh
directory.

```powershell
python scripts/benchmark_gowin.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gw-filter-bench --family gw5a --top fir --objective minimum-area
python scripts/check_fpga_benchmarks.py results/gowin --prefix fir_
```

The [LogicRook mapping](../../gui/src/engine/gowin/mult27.v) uses signed
MULTALU27X18 blocks for selected products in all three objectives with the
matching timing database and router. See the
[filter tutorial](../../docs/guide/build.md#try-a-gw5a-25a-filter)
and [Apicula's MULTALU27X18 examples](https://github.com/YosysHQ/apicula/blob/master/examples/hil/dsp-multalu27x18.v).
A narrower operand is sign-extended or padded with zeroes as appropriate.
The [mapping tests](../../tests/nextpnr/test_gw5a.py) check both port
orders, signed and unsigned limits, truncated outputs and fallback cases.
The proof model decodes the synthesized and routed buses independently.
It rejects active control pins, nonzero addends, cascades and registered
configurations. It checks the logic model, leaving hardware behavior
and DSP delays unvalidated.

In an earlier test before the multiplier timing patch, we rebuilt the
filter with an explicit B1 clock.
Simulation and formal equivalence passed, and nextpnr estimated 165.02 MHz.
The router reported a hold violation, so the CLI returned failure.
The L2 trial routed the clock entirely on global resources with no reported
hold violation. Neither image is intended for a board.

### What the four arithmetic benchmarks show

The speed measurements above predate the output ALU timing
correction. Rechecking **all four** clock estimates against the same
stock references gives **+57.23%** for the four designs and **+48.05%**
for just the three smaller ones. The [three product checks](products.csv)
use Minimum area. The [FIR check](gw5a_registers.csv) uses Minimum area
with output register absorption off. Each checked build passed simulation
and formal verification. These runs did not remeasure build speed.

| Workload on GW5A-25A | Stock MHz | Earlier LogicRook MHz | With output ALU timing (MHz) | LogicRook LUT4s | LogicRook DSPs |
|---|---:|---:|---:|---:|---:|
| Shared multiplier | 111.520 | 207.512 | 199.005 | 68 | 1 |
| Dot product | 94.760 | 132.275 | 130.497 | 137 | 4 |
| Multiply-accumulate | 112.385 | 153.139 | 148.412 | 33 | 1 |
| FIR filter | 89.421 | 180.832 | 168.38 | 848 | 8 |

Both versions have the same resource counts on each design.
All clock gains are geometric means of the per-design ratios.

The historical implementation speedup was **13.83×** for the three
smaller designs. Including the much slower stock FIR build brought it
to **20.86×** for all four. The four-design LUT4 reduction was
**95.83%**. The earlier estimated clock gain was 63.56%.

The four designs together used 1,086 LUT4s versus 20,571 in the stock
builds. They used 14 additional DSP blocks, the same 749 flip-flops and
122 ALUs versus 402. The LUT savings depend on having available DSPs.
The broader six-design counter and CRC comparison above missed the
targets. These results do not establish a universal improvement.

### Overall results against stock

The main comparison covers the counter, CRC, accumulator and FIR on
three devices. For the two GW1N and GW2A filters, the new
[registered filter trials](registered_fir_trials.csv) replace the
earlier rows. The other ten pairs retain their previously published
measurements. Each LogicRook image matches a separate build verified
with simulation, formal equivalence and a stock Apicula repack.

| Set | Pairs | Build speedup | Estimated Fmax change | LUT4 change |
|---|---:|---:|---:|---:|
| Four designs on three devices | 12 | 4.80× | Incomplete stock timing | −52.57% |
| Same set with three additional GW5A products | 15 | 5.93× | Incomplete stock timing | −71.39% |
| Main set excluding the two incomparable filter clocks | 10 | 5.46× | +32.32% | −54.98% |

The main set meets the geometric mean LUT4 goal. Four pairs individually
saved at least 50% of LUT4s. Only the GW5A FIR reached 10× build speed.
Total LUT4 use fell from 21,997 to 5,655 across the 12 pairs, with the
large GW5A filter accounting for much of the difference. Fabric DFFs
fell from 3,732 to 3,220 and ALUs from 1,688 to 1,432. DSPs increased
from 16 to 24. These counts describe separate designs.

Use repeated `--prefix` arguments to audit each set. The checker
rejects overlapping summaries and withholds the overall clock ratio
if any pair has incomplete stock timing.

```powershell
python scripts/check_fpga_benchmarks.py results/gowin --prefix area_ --prefix acc_ --prefix registered_fir_ --prefix fir_
python scripts/check_fpga_benchmarks.py results/gowin --prefix area_ --prefix acc_ --prefix registered_fir_ --prefix fir_ --prefix product_
python scripts/check_fpga_benchmarks.py results/gowin --prefix area_ --prefix acc_ --prefix fir_
```

### Packer startup

The [Gowin launcher](../../gui/src/engine/gowin/preload.py) loads the
selected device data in a separate Python process during synthesis and
routing. It waits for LogicRook to save the winning placement before
reading the netlist. The device database stays in memory for one build.
Python skips cycle collection on the preloaded data while continuing to
track new objects. The reference packer uses the suite's normal launch
sequence.

Before this change the same three arithmetic designs took 1.64, 2.39
and 1.77 seconds in LogicRook. See the [earlier results](serial_product_summary.csv)
and [samples](serial_product_trials.csv). The earlier filter took 4.44 s
in LogicRook, with [separate medians](serial_fir_summary.csv) and
[trials](serial_fir_trials.csv). All runs include the multiplier delays.

The first release with preloading used the earlier LUT mapping. See the
[product comparison](before_lut4/product_summary.csv), [product trials](before_lut4/product_trials.csv),
[filter comparison](before_lut4/fir_summary.csv), [filter trials](before_lut4/fir_trials.csv)
and [verification record](before_lut4/products.csv).
The [regression test](../../tests/nextpnr/test_family_benchmarks.py) requires
identical timing, constraints, resources and images when only preloading
changes. Across different mappings it checks the stock baseline, register
and DSP counts, and the routed LUT count. The 42 GW5A-25A counter builds in each objective also
matched their archived results. Use `--die GW5A-25A` with
`tests/nextpnr/check_gowin.py` to repeat that subset.

## Reproduce

Set `FPGAFLOW_TOOLCHAIN` to the native toolchain and `FPGAFLOW_GOWIN` to the OSS CAD Suite root. For the catalog script, install Python's `msgpack` module and provide the directory containing the Apicula MessagePack files. The script verifies each source digest before decoding. Use a fresh work directory and several GB of free space.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
python scripts/gowin_catalog.py --apycula "$env:FPGAFLOW_GOWIN/lib/python3.11/site-packages/apycula" --check
# Install the optional components once in a new toolchain before this run.
python scripts/build_gowin_router.py --jobs 4
python scripts/build_gowin_router.py --area --jobs 4
python scripts/build_gowin_packer.py --suite $env:FPGAFLOW_GOWIN
python scripts/build_gowin_databases.py --die GW5A-25A
$env:FPGAFLOW_GOWIN_PACKER = "optimized"
python tests/nextpnr/check_gowin.py --stock-only --cli $cli --suite $env:FPGAFLOW_GOWIN --work gowin-check --jobs 2
python tests/nextpnr/check_gowin.py --stock-only --cli $cli --suite $env:FPGAFLOW_GOWIN --work gowin-check --audit --reference results/gowin/reference.csv
python scripts/compare_gowin_area.py --cli $cli --suite $env:FPGAFLOW_GOWIN --work gowin-pairs --jobs 2
python tests/nextpnr/check_gowin.py --stock-only --cli $cli --suite $env:FPGAFLOW_GOWIN --objective minimum-area --work gowin-area --jobs 2
python tests/nextpnr/check_gowin.py --stock-only --cli $cli --suite $env:FPGAFLOW_GOWIN --objective minimum-area --work gowin-area --audit
```

To repeat the 309-code timed sweep, first install the
[GW1N-1P5C graph](#gw1n-1p5c). Omit both `--stock-only` and `--reference`
and choose new work directories. Repeat the two audits in those directories.

Use the reference CSV with the pinned versions and unchanged counter.
New placement or bitstream versions can change the bytes. Inspect those
differences before updating the reference hashes.

The timed test reads each order code with delay data, runs a fresh build at 100 MHz and checks the selected part, unique package pins, a clock-capable pad, timing, physical resource report, simulation, formal status and exported image digest. The WLCSP16 trial retains the 32-bit counter and two reset synchronizer registers but exposes just one LED. That package offers seven pads after reserved pins are excluded. Other packages use eight LEDs.

The bitstream hash checks file integrity. It does not independently decode the configuration. Simulation and proof operate on a verification copy of the winning route. The original JSON remains the packer input. The verification adapter reconstructs folded arithmetic constants, carry adapters and physical buffers using the [upstream carry rules](https://github.com/YosysHQ/nextpnr/blob/43d068fb/himbaechel/uarch/gowin/pack_luts.cc). A model it cannot interpret prevents a verified verdict.
