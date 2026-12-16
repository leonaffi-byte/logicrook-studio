# Shared clock enables on 7-series FPGAs

We built the [secworks SHA-512 core](https://github.com/secworks/sha512/tree/24b048915205a86a1900084c277a87c4eaa7290d)
at 50 MHz with one placement seed on each part. [Minimum area](../../../docs/guide/build.md#choose-an-artix-7-objective)
can now test an extra placement for groups of registers that hold their
value under the same condition. Studio and the CLI list this candidate
as **+ shared enables + dual LUTs**.

For the single mapping used during an edit and test cycle, see the
[separate Fast build comparison](fast/README.md). The results below
measure the extra Minimum area trial.

## Physical LUT sites and estimated clocks

| Family | Stock sites | Previous sites | Updated sites | Stock MHz | Previous MHz | Updated MHz |
|---|---:|---:|---:|---:|---:|---:|
| Artix-7 | 5,231 | 4,856 | 4,125 | 52.154 | 57.790 | 63.251 |
| Spartan-7 | 5,181 | 4,932 | 4,207 | 60.111 | 56.957 | 58.099 |
| Kintex-7 | 5,128 | 4,871 | 4,146 | 71.388 | 78.358 | 78.394 |
| Zynq-7000 PL | 5,145 | 4,912 | 4,203 | 54.493 | 54.077 | 61.039 |

Using geometric means of the four per-device ratios, LogicRook used
**14.77% fewer sites** and delivered a **5.96% higher estimated clock**
than the preceding release. Relative to stock Yosys and OpenXC7 it
used **19.36% fewer sites** and the estimated clock rose **9.58%**.
[The individual changes](summary.csv) show a nearly unchanged
Kintex-7 clock. On Spartan-7, stock had a higher estimated clock than
either LogicRook build. All twelve placements met the requested clock.

For each part, the previous five trials gave identical site counts
and reported frequencies in the two releases. The sixth trial won
on all four devices. It shared two enables across 1,469 registers.
In a separate Fast build check on PicoRV32, AES, JPEG IDCT and SHA-512,
the synthesis, placement input, routed timing reports, FASM and
bitstreams (excluding timestamps) matched the previous release.

Every LogicRook row is a fresh build. The added trial takes extra time.
Builds overlapped on this machine, so this study makes no wall-clock
speed claim. The clocks are OpenXC7 estimates on trial pins. We have
no board measurements. A result on one core and one seed does not
predict a different design or establish a family-wide improvement.

## Why the count changed

A five-input LUT can choose between two data signals and the previous
value of a register. When at least eight registers have the same
control signals and hold condition, LogicRook can use one two-input LUT
to drive their clock enables. This leaves three inputs per data LUT.
Two data functions that share a select signal can then occupy one
physical LUT site. Registers keep their clocks, resets and latency.

The [mapper](../../../gui/src/engine/artix7/remap/arithmetic/enable.rs)
checks all 32 input combinations of each truth table, including both values of
the original register. It rejects an observable intermediate data
signal, a protected cell or a register with an existing enable.
Minimum area still tests the previous placements. Among candidates
that meet timing it chooses the smallest number of physical sites,
breaking ties by frequency. If all miss it keeps the fastest measured
result and reports the miss.

On Artix-7 the two new control LUTs increased the logical LUT count from
6,127 to 6,129. The number of physical sites fell by 731. This is why
using the logical LUT count as the area measure would give the wrong
conclusion. The flip-flop count stayed at 3,674.

## How to reproduce

The [source manifest](../large/sources.json) records all five RTL file
hashes. Obtain a checkout of the core at the linked commit. No external
RTL or synthesis executables are redistributed here. The [comparison
script](../../../scripts/compare_series7_enables.py) uses one previous
and one updated LogicRook executable with the same toolchain. The
[trials](trials.csv) include their SHA-256 digests. The [stock
builds](stock.csv) use Yosys 0.71+243 (`f67048a5f`) with
`synth_xilinx -family xc7` and the 2026-12-13 OpenXC7 kit
(`nextpnr-xilinx` revision `7077312a`). Both flows read the same
files in the same order with the same XDC, device, seed and frequency.

```powershell
python scripts/compare_series7_enables.py --openxc7 $kit --yosys $yosys `
  --rtl $sha512Checkout --previous $previousCli --updated $updatedCli `
  --work $newWorkDirectory --results $reports

python scripts/compare_series7_enables.py --audit --openxc7 $kit `
  --work $newWorkDirectory --results $reports
```

Use a fresh work directory with short paths. For both LogicRook
executables, configure the [optimized OpenXC7 router](../../../docs/guide/setup.md#artix-7-with-openxc7).
Use the repository's Windows Python environment with the OpenXC7
assembler dependencies available. The stock builds use the kit's
standard placement, routing and bitstream tools. Their columns report
placed sites and routed clock estimates, with no LogicRook simulation
or equivalence claim.

The audit checks the previous placement results, pins and synthesis
hashes against the updated builds. The selected LogicRook routes
passed 2,000 simulation cycles with 65,142 comparisons, a SAT proof
of output and next-state equivalence, and configuration readback.
The [paired-LUT audit](../../../tests/nextpnr/check_artix7_pairs.py)
checks the two outputs at each paired site, their pin assignments,
all 64 programmed truth-table bits and local register multiplexers.
Only the selected route goes through those checks.
