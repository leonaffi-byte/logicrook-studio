# 7-series delay tables for a fresh project

[Setup](../../../docs/guide/setup.md#artix-7-with-openxc7) covers building the
tables locally. The [generator](../../../scripts/build_series7_delays.py)
runs nextpnr on an empty design and stops after placement. It obtains
the 49 by 49 table of measured and interpolated offsets that the same
router would compute at the start of a normal job. This is placement
and routing guidance. Static timing analysis still runs on every newly
routed circuit.

The [catalog](catalog.csv) contains 441 order codes on 20 routing graphs.
The original full sweep took 125 seconds with four concurrent jobs
and produced 4,529,071 bytes. This cost is paid once per installation and
is excluded from the per-design times. For occasional builds, use
`--part` to prepare just the codes you need. The source repository
contains hashes of the measured tables. The user generates the actual
tables with their own installed OpenXC7 graphs.

## Preparing the full catalog

On Windows with three workers, a full sweep through router patch 0022
took **120.85 seconds**. Generating the same set with the checked
[router and graph fingerprints](verified.json) took **7.77 seconds**
and used 20 local measurements. All 441 files matched the independent
sweep byte for byte, including their order codes and checksums. These
two runs measured setup time once each. The shorter run overlapped
with other tests. This result has no effect on the per-design speed
ratios below.

The [generator](../../../scripts/build_series7_delays.py) checks the
installed executable against its manifest. The fast path requires
the same nextpnr and allocator revisions, complete patch list and
patch hashes, catalog checksum and routing database checksum as the
verified sweep. Within one graph the generator groups only order
codes with identical measured matrix hashes. It runs the local
router on one of those codes and checks the resulting bytes against
the group hash. A mismatch triggers separate measurements for the
remaining codes. An unknown graph, a different router source or
missing reference data also falls back to individual measurements.

Each file still names its own full part, router executable hash and
graph hash. This optimization only applies to the 49 by 49 matrix
used for placement and routing. The selected part and speed grade
continue to control each actual build and timing report.

To compare both generators locally, choose two new output directories.

```powershell
python scripts/build_series7_delays.py --jobs 3 --measure-each --output $independent
python scripts/build_series7_delays.py --jobs 3 --output $grouped
$left = Get-ChildItem -LiteralPath $independent -Filter *.delay | Get-FileHash
$right = Get-ChildItem -LiteralPath $grouped -Filter *.delay | Get-FileHash
Compare-Object $left $right -Property Hash
```

With a complete installation, both directories should have 441 files
and the comparison should print no differences. To refresh the reference
after a router change, add `--record $newEvidence` to the first command
with a new filename. This forces a complete sweep and checks every
payload against [catalog.csv](catalog.csv) before writing the new
fingerprints. If any payload changes, review the new measurements
before revising the reference. The generator never overwrites a
previous output folder or evidence file.

## Comparison

The [16 cases](summary.csv) compare the same optimized router and CLI in
fresh temporary directories. Each case uses Fast build, one seed and
`--rebuild`. The only intended difference is whether the router gets a
matching installed delay table. Each figure below is the geometric mean
of four speed ratios on the counter, parallel CRC, accumulator and FIR.
Each ratio divides the median of three unprepared times by the median
of three prepared times.

| Target | Full implementation speedup | Placement and routing speedup |
|---|---:|---:|
| XC7S50 CSGA324 | 1.211x | 1.439x |
| XC7K70T FBG484 | 1.124x | 1.302x |
| XC7Z020 CLG400 programmable logic | 1.219x | 1.345x |
| XC7A35T CPG236 | 1.184x | 1.394x |
| All 16 cases | 1.184x | 1.369x |

Fifteen cases got faster. Across all 16, elapsed time fell by **15.52%**.
The Zynq CRC and accumulator had the most variable timings. Removing the
largest improvement gives 1.154x across 15 cases. Removing the largest
gain and the only regression gives 1.176x across 14. On the accumulator,
both routing time and time outside placement and routing varied across
samples. The initial medians rose from 2.59 to 2.91 seconds.

An [isolated repeat](repeat_summary.csv) with five timed samples per mode
gave 2.245 to 1.919 seconds for CRC (1.170x) and 2.265 to 1.894 seconds
for the accumulator (1.196x). Those [26 runs](repeat_trials.csv) support a
real improvement on both cases, although the initial speed ratios are
noisy. The main aggregate retains every original case.

The [144 trials](trials.csv) contain a warmup pair, three measured pairs
in alternating order, and one additional verified build per case.
The measured builds include process startup, synthesis, place and route,
assembly and image readback. They skip logic checks with `--no-check`.
The additional run requires simulation, formal equivalence and a separate
reference assembly. All nine runs per case agree on the pins, synthesized
and mapped designs, delay table, post-route netlist, timing and resource
report, FASM and bitstream payload excluding the timestamp. The mechanism
does not improve Fmax or change utilization. These timing ratios compare
two LogicRook configurations. They cannot be combined with separate stock
tool comparisons.

## What happens if a table is stale?

[The loader](../../../gui/src/engine/artix7/delay.rs) checks the exact part,
SHA-256 of the router and chip database, table checksum and dimensions.
A bad or unavailable file falls back to measuring the graph. A valid
temporary table from a previous job still takes priority. Parallel seeds
share the installed-file check and each receives a private copy. The
reference router never consumes the installed tables.

On XC7A35T we truncated a table, swapped in the file for grade 2 on a
grade 1 build, and disabled the cache. Each case measured a fresh table
and reproduced the original FASM and timing report. We also checked
repeated builds without installed files, including a normal warm-cache
hit. Six more verified trials covered XC7A12T grade 2L with two seeds,
XC7S6, XC7K355T, XC7K420T, XC7Z012S and XC7Z035.

## Reproduce

The Windows run used CLI
`9ea53808c13ea8220c0cd85f14820299bfe525212839d46c64781253f38dc9a0` and router
`9973ce5da573c566aaab3567fe6436c0a185a6a7d7c5a31ef14f677855018ce1`.
Use a full copy of the same native toolchain without `xc7-delays` for
`$previous`. The second copy needs tables generated with the exact
router and graph files used in the comparison. Set `$kit` to the OpenXC7
installation and `$cli` to the native executable. Use an empty work path.

```powershell
$previous = ".\unprepared-toolchain"
$current = ".\gui\target\release\toolchain"
$opts = @("--cli", $cli, "--previous-toolchain", $previous, "--toolchain", $current, "--openxc7", $kit, "--group", "installed")
python -B scripts/compare_series7_router.py @opts --work fresh-delay-tests
python -B scripts/compare_series7_router.py @opts --work fresh-delay-tests --audit
python -B scripts/compare_series7_router.py @opts --part xc7z020clg400-1 --top crc8 --top acc8 --repetitions 5 --work repeat-delay-tests
```
