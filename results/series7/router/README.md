# 7-series router comparison

The FIR measurements here predate [registered DSP timing and product pairing](../products/README.md). Earlier clock estimates omit paths through multipliers. Use the new matched results to compare FIR clock rates.

LogicRook now measures the delay table faster on a first build. Builds that already have a matching delay table see a smaller change. The [setup guide](../../../docs/guide/setup.md#artix-7-with-openxc7) explains how to install the router and how to check which one ran.

## Results

The comparison changes only the LogicRook router. Both sides use the same LogicRook CLI and synthesizer. The [stock OSS comparison](../profiles/README.md) is a separate measurement. Each speedup below is the geometric mean of the previous time divided by the new time for each design and part. Each time is the median of three builds.

| Workload | Comparisons | Complete build | Placement and routing |
|---|---:|---:|---:|
| First build, Performance counter | 20 | 1.509× | 1.916× |
| Repeat build, four designs on four families, Fast build | 16 | 1.014× | 1.027× |
| Repeat build, PicoRV32, Performance | 1 | 1.046× | 1.083× |
| Repeat build, PicoRV32, Fast build | 1 | 1.066× | 1.102× |
| All repeat builds | 18 | 1.018× | 1.034× |

All 20 first builds finished faster. Elapsed time fell by 33.74% on average, with individual speedups from 1.376× to 1.614×. Delay measurement alone was 3.548× faster. Across those 20 jobs, the sum of the median build times fell from 42.11 to 28.30 seconds. A first build here means that the router had to measure the device delay table. We did not flush the Windows file cache.

Repeat builds took 1.80% less time on average. The four smaller designs gained 1.35%. Fourteen of those cases improved. The Artix-7 and Zynq-7000 counter builds took 0.8% and 2.4% longer, respectively. Small differences may reflect run-to-run variation. For PicoRV32 on XC7A35T, Performance went from 5.500 to 5.258 seconds and Fast build went from 6.020 to 5.647 seconds. Performance was the quicker choice for this design with either router.

[Per-case medians](summary.csv) and [all samples](trials.csv) include the time spent in placement and routing, the measurement step and Router2. The router prints some step times to the nearest 0.01 seconds, which limits the precision of ratios for short steps. The clock estimates, LUTs, registers, DSPs, BRAMs and configuration data matched across the two routers. This change saves software time. It makes no improvement to circuit clock rates or resource counts.

## What changed

* [Delay measurement](../../../patches/nextpnr-artix7/0012-measure-delay-sources.patch) tracks distances by tile and visits one BEL per tile to select source locations. Up to three independent searches run concurrently. Each keeps its own distances. The final averaging uses the original source order. A single-thread build or `--threads 1` keeps the serial path.
* [Clock routing](../../../patches/nextpnr-artix7/0013-index-routing-names.patch) checks immutable wire names once per tile type. Resource occupancy, active clock cells, ownership and site variants remain design-specific.
* [Delay evaluation](../../../patches/nextpnr-artix7/0014-skip-zero-load-lookup.patch) skips a source lookup when the fast model uses zero input capacitance. The full load-dependent model still computes its resistance and capacitance terms.

The [builder](../../../scripts/build_artix7_router.py) uses pinned OpenXC7 nextpnr `7077312a` and the same mimalloc revision on Windows. Keep both license notices with the executable as described in [third-party licenses](../../../THIRD_PARTY_LICENSES.md). The previous router used the common JSON writer and the 7-series patches through 0011. The new router adds 0012 through 0014. The Windows x64 run used an Intel Core i7-14700, a local SSD and OpenXC7 2026-12-13. The CLI SHA-256 was `fedf448173fa0f2ac0545fec386f3a1de3edf5ba855d5dd395ef54e52d97c9f4`. The router hashes are in each trial. The part lookup changes in the later Studio and CLI build are outside these timings.

## What the checks cover

Every timed build uses seed 1, fresh synthesis and placement, full configuration output and image readback. The counter target is 100 MHz. The other designs target 50 MHz. Automatic pin assignments must match within a case. PicoRV32 uses [fixed pins](../../artix7/multi_rv.xdc) and the same firmware on both sides. Trial images and automatic pins are for offline comparisons only.

The [benchmark](../../../scripts/compare_series7_router.py) alternates the order of the two tools. Sample 0 warms up each tool and is excluded from the medians. First-build jobs use separate temporary directories per invocation. Repeat jobs reuse only the measured device delays for each router. Samples 1 through 3 include startup, synthesis, placement, routing and image generation. Simulation, formal checks and comparison with the reference assemblers run separately in the new router's `proof` build. Its placement, estimated timing, FASM and configuration must agree with every measured build.

The test compares hashes for HDL, pins, synthesis, mapping, delay table, routed netlist, timing report, FASM and the bitstream outside its timestamp. The two Yosys libraries must match file for file before the test substitutes a common library path in source locations and identifiers. It retains line numbers, logic and placement.

* The [catalog rerun](catalog.csv) covers 140 Artix-7, 64 Spartan-7, 144 Kintex-7 and 93 Zynq-7000 PL combinations. Each counter build passed simulation, formal checks, reference assembly and image readback. Each matches the previous [Artix-7](../profiles/artix7.csv) or [other 7-series](../profiles/counter.csv) result, including FASM and configuration bytes outside the timestamp.
* [Four additional router replays](workers.csv) use seeds 2 through 5 and one or two threads. The delay table, routed netlist and FASM matched in each pair.
* [33 memory builds](memory.csv) cover five RAMB18E1 and six RAMB36E1 widths in READ_FIRST, WRITE_FIRST and NO_CHANGE modes. All passed, with 615,888 comparisons in total.
* The PicoRV32 tests checked 471 matching registers and 44 matching hard blocks using SAT. Simulation ran for 2,000 cycles and skipped 12% of the output samples because the RTL value was unknown. No compared samples differed. Both builds retained the [earlier CPU results](../profiles/picorv32.csv).

These are software checks. None validates board wiring, grade-specific hardware timing or successful configuration of a physical FPGA. The Zynq targets cover programmable logic only.

## Reproduction

Use a separate installation of the previous LogicRook toolchain with its original router and its `build.json`. Keep the other tools and chip databases the same. Install the new router in the current toolchain. Set the paths below and use fresh work directories for each run. The two groups were measured separately.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
$kit = $env:FPGAFLOW_OPENXC7
$current = ".\gui\target\release\toolchain"
$previous = $env:PREVIOUS_TOOLCHAIN
foreach ($group in "warm", "cold") {
    $work = "router-$group"
    python scripts/compare_series7_router.py --cli $cli --openxc7 $kit --previous-toolchain $previous --toolchain $current --group $group --work $work
    python scripts/compare_series7_router.py --cli $cli --openxc7 $kit --previous-toolchain $previous --toolchain $current --group $group --work $work --audit
}
python tests/nextpnr/test_series7_router.py
python tests/nextpnr/check_catalog_pins.py --cli $cli
```

Run the audit before deleting the temporary build outputs. It reads the saved netlists and checks the summaries against the trial times. The [offline tests](../../../tests/nextpnr/test_series7_router.py) use only the published tables. For a fresh device sweep, follow the [catalog reproduction commands](../profiles/README.md#reproduction). For the memory checks run [check_artix7_ram.py](../../../tests/nextpnr/check_artix7_ram.py) separately with `--size 18` and `--size 36`.
