# Wide register banks in 7-series Fast build

On the [secworks SHA-512 core](https://github.com/secworks/sha512/tree/24b048915205a86a1900084c277a87c4eaa7290d),
Fast build used **15.25% fewer physical LUT sites** than the preceding
LogicRook release and **23.43% fewer** than stock Yosys and OpenXC7.
Estimated frequency increased **0.64%** and **9.82%** respectively.
These figures are geometric means of four per-device ratios. The
Spartan-7 clock gain outweighed small losses on the other three parts
relative to the preceding release.

| Family | Stock sites | Previous sites | Updated sites | Stock MHz | Previous MHz | Updated MHz |
|---|---:|---:|---:|---:|---:|---:|
| Spartan-7 | 5,181 | 4,674 | 3,960 | 60.111 | 55.757 | 62.590 |
| Kintex-7 | 5,128 | 4,677 | 3,961 | 71.388 | 77.113 | 76.470 |
| Zynq-7000 PL | 5,145 | 4,669 | 3,962 | 54.493 | 63.452 | 61.350 |
| Artix-7 | 5,231 | 4,668 | 3,956 | 52.154 | 63.379 | 60.408 |

We used trial pins, seed 1 and a 50 MHz target throughout. All twelve
routes met that target. The clocks are OpenXC7 estimates. We had no
board measurements. See the [paired runs](trials.csv), [changes by
device](summary.csv) and [stock references](stock.csv).

## Full build time

The four fresh seed 1 builds took **138.00 seconds** together, down
from **208.03 seconds**. That is **33.7% less elapsed time**.
Placement and routing took **37.2% less time** across the four builds.
The build totals include synthesis, routing, assembly and verification.
The routing columns include placement.

| Family | Previous build (s) | Updated build (s) | Speedup | Previous route (s) | Updated route (s) |
|---|---:|---:|---:|---:|---:|
| Spartan-7 | 40.67 | 32.75 | 1.24x | 25.28 | 18.45 |
| Kintex-7 | 43.17 | 37.76 | 1.14x | 29.74 | 23.55 |
| Zynq-7000 PL | 60.57 | 34.49 | 1.76x | 21.54 | 18.98 |
| Artix-7 | 63.62 | 33.00 | 1.93x | 50.36 | 18.67 |
| **Total** | **208.03** | **138.00** | **1.51x** | **126.91** | **79.65** |

We timed one build at a time with installed delay matrices, with
implementation and verification reuse disabled. We repeated all four
updated runs after changing the assembler. The earlier comparison
provided the control times. Some runs overlapped with compilation of
the desktop application. The measurements are single runs on this
Windows machine and vary with system load and placement seed. Stock
is a reference for area and clock estimates only.

## Why the area changed

Each register in an eligible group has a five-input lookup table (LUT)
that selects between holding the previous value and loading new data.
LogicRook checks all 32 input combinations before moving the hold
condition to the flip-flop enable. The resulting three-input functions
can often share one physical LUT. This preserves the clock, reset,
initial state and latency.

Fast build takes this path for groups of at least 128 compatible
registers. It limits each enable to 128 loads and leaves the new
enable LUTs available for independent placement. The placer gives
the denser banks extra space. There is one mapping and one route per
requested seed. [Minimum area](../README.md) can try a separate
mapping even for a group of eight registers.

On SHA-512, 1,469 registers shared 12 enables. The logical LUT count
rose from 5,860 to 5,872 as the mapper added the enable LUTs. The
number of explicit dual-output pairs rose from 345 to 1,076. Of
these, 620 drove both local registers directly. Each LogicRook build
used 3,674 flip-flops, 208 carry cells and no DSPs or block RAM.
The site savings apply to LUTs alone.

## Zynq-7000 assembly

On the XC7Z020, a single ground connection in routing column 62 used
to send the whole design to the reference assembler. That assembler
also looks for an optional configuration feature ten rows above one of
the connections. The pinned database has no extra bits for that feature.
The [native converter](../../../../gui/src/engine/artix7/frames.rs) now
checks every possible destination and writes the original routing bits
itself when the extra feature has no effect. When a destination needs
extra bits, the automatic mode still uses the reference converter.

After the register optimization alone, a full Zynq build took 54.354 s,
including 32.637 s in the reference FASM converter. With the same
placement and a native conversion it took 34.492 s, including 0.245 s
in conversion. Packing overlaps with other checks, so the difference
in total build time is smaller than the conversion time saved.

A separate run with `FPGAFLOW_OPENXC7_ASSEMBLER=compare` ran both
converters on the same input. It measured 0.300 s for native conversion
and 36.498 s for reference conversion. The log confirmed identical
frames and matching bitstreams outside timestamps. Readback checked
332,194 configuration bits. Reproduce this check in PowerShell with
the pinned source checkout and a fresh output path.

```powershell
$rtl = Join-Path $sha512Checkout "src/rtl"
$originalMode = $env:FPGAFLOW_OPENXC7_ASSEMBLER
try {
    $env:FPGAFLOW_OPENXC7_ASSEMBLER = "compare"
    & $updatedCli build "$rtl/sha512.v" "$rtl/sha512_core.v" `
      "$rtl/sha512_h_constants.v" "$rtl/sha512_k_constants.v" "$rtl/sha512_w_mem.v" `
      --top sha512 --device xc7z020clg400-1 --freq 50 --seeds 1 --objective fast-build `
      --rebuild --auto-pins -o $comparisonOutput
} finally {
    $env:FPGAFLOW_OPENXC7_ASSEMBLER = $originalMode
}
```

Two saved reference builds contained 9 and 29 of these connections.
For both, the native converter reproduced all frame words and matched
every image byte outside the timestamp. To replay the test, set
`FPGAFLOW_OPENXC7` to the kit and `FPGAFLOW_XC7_GROUND_TIE_RUN` to
the directory containing the reference `design.fasm`, `design.frames`
and `design.bit`. From the repository root, run

```powershell
cargo test --manifest-path gui/Cargo.toml --lib zynq_ground_ties_match_reference -- --ignored
```

## Sensitivity to the placement seed

The runs below used the earlier router. A [later placement change](../spread/README.md)
let seed 4 finish in 45.1 seconds with the same Artix-7 mapping.

We also routed the same updated netlist directly with seed 2. The
separate seed 1 router runs produced the same configuration features
as the verified builds. Only seed 1 went through the full checks.

| Family | Seed 2 sites | Seed 2 MHz |
|---|---:|---:|
| Spartan-7 | 3,959 | 59.834 |
| Kintex-7 | 3,953 | 76.220 |
| Zynq-7000 PL | 3,959 | 61.128 |
| Artix-7 | 3,959 | 61.862 |

On Artix-7, seed 3 used 3,960 sites at 60.288 MHz. **Seed 4 regressed.**
After an initial 75-second limit, we repeated the two mappings with a
180-second limit each. The previous mapping routed in 42.8 seconds
and reached 58.435 MHz. We stopped the updated mapping after 180
seconds while it was still resolving congestion. These two diagnostic
runs overlapped. The limit applied to the experiment only. A build
that requests multiple seeds can take longer even when seed 1 is fast.

## Reproduce the comparison

Use the [same pinned sources and tool setup](../README.md) with a
new work directory. The [comparison script](../../../../scripts/compare_series7_enables.py)
runs the two LogicRook executables one at a time, alternates their order
by family and checks identical synthesis, pin and delay files.

```powershell
python scripts/compare_series7_enables.py --fast-build --openxc7 $kit --yosys $yosys `
  --rtl $sha512Checkout --previous $previousCli --updated $updatedCli `
  --work $work --results $results

python scripts/compare_series7_enables.py --fast-build --audit --openxc7 $kit `
  --work $work --results $reports
```

Each LogicRook build used fresh synthesis and placement, passed 2,000
simulation cycles with 65,142 comparisons and zero unknowns, passed the
SAT check of outputs, clocks and next state, and matched configuration
readback. The audit also checks the programmed truth tables and local
register connections for every explicit dual-output pair. Both releases
used the same LogicRook router, SHA-256
`8acc9a1a7fc7769f7e2f4ee4f259764fdfda17d958b5dc1cfdbed82582f2a32a`. The
[stock runs](../stock.csv) were reused from the earlier SHA-512 study
after rechecking the RTL, devices, pin constraints and reports.

To investigate the slow seed, copy `s1.delay`, `pins.xdc` and
`route_input.json` from the updated Artix-7 run into an empty
directory and run the following from that directory. Set `$router` to
the optimized LogicRook router. The delay matrix can be reused across
seeds. This command writes separate output files and runs until
completion or manual cancellation.

```powershell
& $router --chipdb "$kit/share/nextpnr/himbaechel/xilinx/chipdb-xc7a50t.bin" `
  --device xc7a35tcpg236-1 --json route_input.json -o delay-matrix=s1.delay `
  -o xdc=pins.xdc --freq 50 --seed 4 --timing-allow-fail --write seed4_post.json `
  --placer-heap-alpha 0.8 --placer-heap-critexp 3 --router2-alt-weights `
  --detailed-timing-report -o fast-build=1 -o fasm=seed4.fasm `
  --report seed4.report.json --placer-heap-beta 0.38 --placer-heap-timingweight 5
```

For the control use the previous mapping files and omit
`--placer-heap-beta 0.38 --placer-heap-timingweight 5`.
