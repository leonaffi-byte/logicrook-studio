# 7-series build comparison

The FIR measurements here predate [registered DSP timing and product pairing](../products/README.md). Earlier clock estimates omit paths through multipliers. Use the new matched results to compare FIR clock rates.

These measurements cover our counter, parallel CRC, accumulator and FIR examples on four devices. Select **Files → Build settings → Objective** in Studio or use [the CLI examples](../../../docs/guide/build.md#choose-an-artix-7-objective). Performance remains the default. Fast build runs a shorter ABC9 mapping, tries dual-output packing and changes placement and routing weights. Each uses one mapping per design and one route per requested seed.

## Results against stock

Each cell below is a geometric mean of 16 matched ratios. Speedup divides stock elapsed time by LogicRook elapsed time. The clock estimate and physical site count use LogicRook divided by stock.

| Profile | Build speedup | Estimated Fmax change | LUT site change | Raw samples |
|---|---:|---:|---:|---|
| [Previous Performance](previous_summary.csv) | 4.64× | +9.49% | −12.13% | [Previous trials](previous_trials.csv) |
| [Performance](summary.csv) | 4.63× | +9.12% | −14.02% | [Performance trials](trials.csv) |
| [Fast build](fast_summary.csv) | 5.06× | +8.88% | −20.93% | [Fast build trials](fast_trials.csv) |

Relative to the previous executable, Fast build took **8.30% less time**, used **10.02% fewer LUT sites** and lost **0.56%** estimated frequency. Default Performance took 0.16% more time, used 2.15% fewer sites and lost 0.33% estimated frequency. The small runtime difference between Performance versions is within the variation observed in these runs.

### Fast build by family

| Target | Stock divided by Fast build | Estimated Fmax change | LUT site change |
|---|---:|---:|---:|
| Spartan-7 XC7S50 CSGA324 | 5.03× | +4.31% | −21.04% |
| Kintex-7 XC7K70T FBG484 | 5.09× | +11.47% | −20.31% |
| Zynq-7000 XC7Z020 CLG400 PL | 5.22× | +13.14% | −21.56% |
| Artix-7 XC7A35T CPG236 | 4.89× | +6.83% | −20.81% |

All 16 Fast builds occupied fewer physical sites than stock. The sum across the designs fell from 5,200 to 4,257 sites (18.13%). Each design retained its FF and DSP counts. A physical LUT site can implement two logical outputs. These counts do not measure total chip area or power. Clock estimates improved in eleven cases. Across the four FIR cases they fell by 2.00% on average. Three cases gained at least 20% in estimated frequency. No design met the 10× build goal or halved the physical LUT sites. No board was programmed.

## What changed

* [XOR mapping](../../../gui/src/engine/parity.rs) indexes input occurrences. The standard search keeps the first six common pins in wire order and scores candidates in the same order as before. With Fast build the mapper first tries a compact basis and expands the equations to check the result.
* The [increment mapper](../../../gui/src/engine/artix7/remap/arithmetic.rs) computes two adjacent group enables in one dual-output LUT whenever both fit. Both functions use the same group signals directly. The 32-bit example used 32 sites with stock, 24 with the previous executable and 22 with both current modes. Each retained 34 flip-flops, including the reset synchronizer.
* [Fast synthesis](../../../gui/src/engine/artix7.rs) retains the ABC9 cost arguments and the signed product workaround. It skips the dc2, choice generation and mfs passes. LogicRook pairs compatible LUTs before the only placement. The clock result can vary by package, seed and circuit. Use the same XDC, target and seed count to compare objectives on a new design.

The separate [42 counter builds](widths.csv) exercise partial groups and rollover on XC7A35T. All passed simulation, formal checks and reference assembly. Across nine widths of 28 to 64 bits, Performance used 30.47% fewer sites and gained 8.91% estimated frequency compared with routing the original synthesized carry chains. The 32-bit rollover test dropped from 349.53 to 324.68 MHz. The 64-bit test rose from 241.14 to 317.97 MHz. At 16 bits Minimum area used 11 sites at a 100 MHz target and retained the 16-site carry chain when asked for 450 MHz.

## Catalog checks

The updated Performance mapper passed 441 clean builds of the same 32-bit counter. The [Spartan-7, Kintex-7 and Zynq-7000 PL results](counter.csv) cover 301 codes. The [Artix-7 results](artix7.csv) cover 140. Each run used seed 1, a 100 MHz target and automatic trial pins. All passed simulation, formal equivalence, frame comparison, bitstream comparison outside timestamps and image readback. Every result contained 43 logical LUT entries, 22 physical sites and 34 flip-flops.

The [earlier 301-code run](../counter.csv) used 24 physical sites for every part. The [earlier Artix-7 run](../../artix7/series7_router.csv) recorded logical LUTs only. We [recounted its archived placements](previous_artix7.csv) and checked the saved image hashes. Of its 140 builds, 128 used 24 physical sites and 12 used 23. Across all four families the new counter saved two sites on 429 targets and one on 12. Comparing estimated frequencies by order code with the two earlier tables gives the following results.

| Family | Improved | Fell | Geometric mean change |
|---|---:|---:|---:|
| Spartan-7 | 25 | 39 | +0.14% |
| Kintex-7 | 31 | 113 | −5.03% |
| Zynq-7000 PL | 64 | 29 | +3.46% |
| Artix-7 | 60 | 80 | −3.19% |
| All | 180 | 261 | −1.96% |

Many parts share a die or timing data. These are repeated coverage checks of a single circuit. They are excluded from the 16 paired measurements.

## PicoRV32

The separate [three CPU checks](picorv32.csv) used the [PicoRV32 fixture](../../artix7/README.md#picorv32) and [fixed pins](../../artix7/multi_rv.xdc) on XC7A35T CPG236 at 50 MHz. Performance matched the previous image outside timestamps at 1,122 physical sites and 170.765 MHz. Fast build used 1,147 sites at 169.434 MHz. Both retained 471 flip-flops and 66 carry blocks. All three passed both image comparisons and readback. Simulation excluded 12% of samples with unknown reference values. Formal verification matched 471 registers and 44 hard blocks, assuming the same primitive behavior. These are functional checks outside the timed benchmark. For this circuit, Performance was the better choice for both site count and timing.

## Measurement and checks

The Windows run used one SSD, OSS CAD Suite Yosys 0.71+243 (f67048a5f), OpenXC7 2026-12-13 and the LogicRook toolchain. All builds used identical RTL and fixed XDC within each case, seed 1 and speed grade 1. Targets were 100 MHz for the counter and 50 MHz for the other designs. Both flows applied the [FIR signed product correction](../../artix7/README.md#why-the-fir-baseline-needs-a-correction). The earlier CLI used the same installed tools. The later Gowin routing changes are outside this comparison.

| Windows executable | SHA-256 |
|---|---|
| Previous CLI | `016ed42c55bb0628ba132399383efc3f7161737a6be79a14e7fb216178128260` |
| Measured CLI and catalog checks | `75521dee3f04791b4bc68193a20518bba3256740a274b4c7255d97a5d85af35e` |
| CPU checks with current modes | `36d3b1efd40b3e086eaeb619877f318bd1ec40e7bd890e69e3ad8313135ce871` |

The final Windows CLI (`fedf448173fa0f2ac0545fec386f3a1de3edf5ba855d5dd395ef54e52d97c9f4`) includes a fix for launching the stock Gowin packer from paths with spaces. We repeated all 32 current 7-series profile checks with it. Timing estimates, physical site counts and bitstreams outside timestamps matched the measured executable.

The run reversed execution order on alternating samples. Sample zero warmed each tool. The median of three fresh builds includes process startup, synthesis, placement, routing and bitstream creation. LogicRook also includes readback and export. The tools may reuse their device delay tables. All design reuse was disabled. The three CSV pairs share the same stock samples. Some filesystem inspection and separate Gowin test work overlapped this run, so small timing differences need a repeat on an idle machine.

The [verification table](verification.csv) records a separate checked build of each native variant. These 48 builds passed 2,000-cycle simulation and formal equivalence, independent frame and bitstream comparisons, and decoded image readback. The audit checks that timed native payloads match their verified counterparts outside timestamp fields. It also checks the input permutation, site, tie-high input and all 64 programmed truth table bits of 1,320 explicit LUT pairs. A simulation or a matching file does not validate hardware timing or a board pinout.

## Reproduction

Set the toolchain paths as in [setup](../../../docs/guide/setup.md#artix-7-with-openxc7). Keep the previous executable under the project or installation tree where it can find the device tables. Give each run a fresh work folder. Omit `--previous-cli` if the older executable is unavailable. The commands below assume a PowerShell session at the repository root.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
$kit = $env:FPGAFLOW_OPENXC7
$work = "series7-profiles"
python scripts/benchmark_series7.py --cli $cli --openxc7 $kit --yosys "$env:OSS_CAD_SUITE/bin/yosys.exe" --work $work --previous-cli $env:PREVIOUS_CLI --fast-build --compare-frames --family spartan7 --family kintex7 --family zynq7 --family artix7
python tests/nextpnr/check_series7_profiles.py --work $work --openxc7 $kit
python tests/nextpnr/check_series7_profiles.py --work $work --openxc7 $kit --audit
python scripts/check_fpga_benchmarks.py $work --prefix fast_
python tests/nextpnr/check_artix7_arithmetic.py --cli $cli --openxc7 $kit --compare-frames --work counter-widths --jobs 3
python tests/nextpnr/check_series7.py --cli $cli --openxc7 $kit --extended-pins --work counter-codes --jobs 5
python tests/nextpnr/check_series7.py --cli $cli --openxc7 $kit --extended-pins --work counter-codes --audit
python scripts/benchmark_artix7.py --cli $cli --openxc7 $kit --matrix --all-grades --compare-frames --work artix-codes --jobs 5
```

Use the benchmark constraints only for offline experiments. Never program a trial image.
