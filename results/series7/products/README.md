# Registered products on four 7-series devices

The [filter](../../../designs/fir_ecp5/fir.v) has eight signed multipliers and two 36-bit accumulators. The tests below use the same HDL, 50 MHz constraint and trial pins on both sides of each comparison. The four targets are XC7S50 CSGA324, XC7K70T FBG484, XC7Z020 CLG400 programmable logic and XC7A35T CPG236, all grade −1. See [the user guide](../../../docs/guide/build.md#compare-registered-products) for the two-build example.

## What pairing changes

[Fast build with pairing enabled and disabled](routes.csv) uses the same LogicRook release and router throughout. Each case ran three seeds. Pairing saved 27.04% of physical LUT sites and improved estimated Fmax by 8.28% across all 12 matched seeds. These percentages are geometric means of paired ratios. Every case used eight DSPs, 17 carry blocks and no block RAM. The flip-flop count increased from 243 to 267. These are separate resources.

| Device | Best of three MHz, off → auto | Physical sites at those seeds, off → auto |
|---|---:|---:|
| Spartan-7 | 146.092 → 163.106 | 291 → 213 |
| Kintex-7 | 165.481 → 188.644 | 293 → 213 |
| Zynq-7000 PL | 143.082 → 156.031 | 291 → 211 |
| Artix-7 | 150.830 → 154.703 | 290 → 213 |

LogicRook selected the fastest route for each of these eight builds. Each selected result passed 2,000 cycles of RTL versus post-route simulation, SAT equivalence between synthesis and routing, independent frame and bitstream comparisons and decoded configuration readback. The other seeds have placement and timing checks only. The installed tools repeated all 24 routes, including the eight selected payload hashes. Each selected FASM file was checked for the expected multiplier and output register enables and operation modes.

## Build time and resources against stock tools

Fast build took 1.79–2.02 seconds versus 8.02–8.82 seconds for stock. Across these four parts the geometric mean speedup was **4.37×** and physical LUT sites fell **31.17%**. Performance, which retains the separate products, measured 3.84× and 2.01% fewer sites. The 10× speed and 50% LUT reduction goals remain open.

| Device | Stock seconds | Fast seconds | Speedup | Physical sites, stock → Fast |
|---|---:|---:|---:|---:|
| Spartan-7 | 8.017 | 2.011 | 3.99× | 305 → 212 |
| Kintex-7 | 8.508 | 1.824 | 4.67× | 303 → 213 |
| Zynq-7000 PL | 8.823 | 2.021 | 4.37× | 314 → 215 |
| Artix-7 | 8.037 | 1.787 | 4.50× | 316 → 212 |

The [Fast build samples](fast_trials.csv) and [Performance samples](trials.csv) share a stock control. See the [Fast build summary](fast_summary.csv), [Performance summary](summary.csv) and [separate checked images](verification.csv). Stock used OSS CAD Suite Yosys 0.71+243 (`f67048a5f`) and OpenXC7 2026-12-13. Both flows disabled the unrestricted signed post-add fold for this filter. The new LogicRook pass only combines pairs it can represent exactly.

Each tool ran a warmup and three measured fresh builds with seed 1, alternating order. The medians include synthesis, placement, routing and image generation. They exclude simulation and formal verification. Timed LogicRook image payloads matched their separately checked builds. Timing results vary with machine load. The raw stock router omits DSP arcs, so the clock columns in these tables use different models. The summary marks those rows with `timing_comparable=False`. Use the following comparison for estimated clocks.

## One router and timing model

On the same router, LogicRook Fast netlists improved estimated Fmax by **4.41%** and used **30.76% fewer physical LUT sites** across 12 matched routes. Eleven routes improved the clock estimate. Spartan-7 seed 3 fell from 141.985 to 136.054 MHz. All 12 used fewer physical sites. No route reached the 20% clock target. These results apply to one filter design.

The [common-router measurements](common_router.csv) use the actual stock synthesis JSON and LogicRook Fast build placement input. Each pair uses the same optimized router, default placement and routing options, delay matrix, constraints, device and seed. This isolates the netlists from changes in router settings. These are placement and timing experiments only. For the paired netlists the detailed timing report must contain 192 synchronous PCOUT-to-PCIN endpoints, one for each bit of four 48-bit buses.

## Arithmetic and verification limits

The [Yosys pass](../../../patches/yosys/0018-xc7-registered-product-pairs.patch) moves two matching product registers to one registered sum. It requires the same positive clock edge, synchronous zero reset and enable. The operands must fit, and the registered products must feed only the matched sum. The accumulator stays outside the cascade. On this filter the register bit patterns are widened as unsigned values. For a signed product that fits in W bits, its unsigned representation equals the product plus 2^W if negative. The first DSP adds the correction for both products on its C port, counting zero as nonnegative. The correction logic accounts for some of the area cost.

The [13 gate simulation cases](cases.csv) cover 9, 12, 16 and 18-bit inputs, extreme values, random data, reset, stalls and a chained sum. The eight fallback cases include dissimilar controls, a tapped product, initialization, protection, signed extension, intermediate wrap and truncation. Each compares 2,048 cycles with RTL. All [13 Kintex-7 implementations](fixtures.csv) also passed 2,000 cycles of post-route simulation per case, formal checks, independent assembly comparisons and configuration readback. Five used the dedicated cascade. Eight retained separate products. The formal check treats each matching DSP as a shared function and proves all inputs, including every cascade bit, across the two netlists. A negative SAT test swaps bits 0 and 47. The proof checks routing against synthesis. The independent simulations exercise the synthesis rewrite.

The [router patch](../../../patches/nextpnr-artix7/0015-time-registered-products.patch) uses [Yosys setup and maximum delay estimates](https://github.com/YosysHQ/yosys/blob/28ba3cb926fe376fa05ebfc1b921747d011d4557/techlibs/xilinx/cells_sim.v#L3291-L3523) for recognized DSP48E1 multiply paths. These estimates have limited mode coverage and do not validate hold times or a particular speed grade. No board was used. Trial pins are for offline builds only.

## Reproduce

Use the [native toolchain](../../../docs/guide/setup.md#artix-7-with-openxc7) with both patches and set the paths to the installed toolkits. Use fresh output directories for each run. The [tool hashes](tools.json) identify the Windows benchmark build. A later report change warns about missing DSP coverage. The CLI with this change reproduced the 24 placement results and eight selected image hashes.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
$tc = ".\gui\target\release\toolchain"
$kit = $env:FPGAFLOW_OPENXC7
$stock = "$env:OSS_CAD_SUITE/bin/yosys.exe"
python tests/yosys/check_xc7_products.py --toolchain $tc --work product-cases
python tests/nextpnr/check_series7_products.py --cli $cli --openxc7 $kit --toolchain $tc --work product-routes
python tests/nextpnr/check_series7_products.py --cli $cli --openxc7 $kit --toolchain $tc --work product-fixtures --fixtures
python scripts/benchmark_series7.py --cli $cli --openxc7 $kit --yosys $stock --top fir --fast-build --compare-frames --family spartan7 --family kintex7 --family zynq7 --family artix7 --work product-profiles
python tests/nextpnr/check_series7_profiles.py --openxc7 $kit --work product-profiles
python tests/nextpnr/check_series7_profiles.py --openxc7 $kit --work product-profiles --audit
python scripts/check_fpga_benchmarks.py product-profiles --prefix fast_
python tests/nextpnr/check_series7_product_timing.py --profiles product-profiles --openxc7 $kit --toolchain $tc --work product-timing
```
