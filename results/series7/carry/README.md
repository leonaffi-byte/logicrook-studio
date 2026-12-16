# Sharing carry logic on 7-series devices

The [accumulator](../../../designs/acc8_ecp5/acc8.v) and
[filter](../../../designs/fir_ecp5/fir.v) occupied fewer physical LUT sites
on each of the four devices. Flip-flop, logical LUT, carry, DSP and block
RAM counts stayed the same within each comparison.

| Objective | Matched cases | Seeds per mapping | Physical LUT site change | Estimated Fmax change |
|---|---:|---:|---:|---:|
| [Fast build](summary.csv) | 8 | 7 | −10.98% | −0.72% |
| [Minimum area](area_summary.csv) | 8 | 1 | −10.03% | +1.21% |

Changes are geometric means of updated divided by previous, using the
selected route of each build. Each row below compares the same objective
before and after the change. Clock estimates can fall when two functions
share a location. These are software estimates on Windows with a 50 MHz
target and automatic trial pins. No board was programmed.

| Device | Design | Fast build sites | Fast build MHz | Minimum area sites | Minimum area MHz |
|---|---|---:|---:|---:|---:|
| xc7s50csga324-1 | acc8 | 439 → 405 | 337.84 → 326.16 | 432 → 399 | 320.62 → 315.76 |
| xc7s50csga324-1 | fir | 213 → 181 | 163.11 → 158.63 | 196 → 170 | 140.06 → 158.60 |
| xc7k70tfbg484-1 | acc8 | 443 → 405 | 373.97 → 375.09 | 431 → 399 | 382.12 → 373.41 |
| xc7k70tfbg484-1 | fir | 213 → 184 | 188.64 → 186.67 | 197 → 172 | 182.45 → 176.80 |
| xc7z020clg400-1 | acc8 | 436 → 405 | 340.25 → 351.99 | 431 → 399 | 329.38 → 324.78 |
| xc7z020clg400-1 | fir | 213 → 183 | 160.54 → 159.62 | 193 → 172 | 146.07 → 151.13 |
| xc7a35tcpg236-1 | acc8 | 438 → 405 | 336.25 → 331.68 | 431 → 401 | 282.65 → 299.22 |
| xc7a35tcpg236-1 | fir | 212 → 183 | 160.36 → 160.10 | 198 → 171 | 154.75 → 149.39 |

## Why it works

A Xilinx carry stage uses its select signal S to choose the incoming carry
when S is high, or a local signal DI when S is low. Its sum output is the
XOR of S and the incoming carry. When S is the XOR of A and B and DI is A,
we can replace DI with B. The only time DI affects the carry is when A
and B agree. The select function must stay identical for every input.

The [mapper](../../../gui/src/engine/artix7/remap/arithmetic/shared.rs)
looks for two neighboring stages of one CARRY4 whose external terms use
the same three signals. It checks the full truth table, verifies that
the data signals have no other consumers, and excludes public taps,
constraints and protected nets. The two external functions then share
one LUT6_2. Each stage can implement its select and local data function
at its own carry site. This retains the original cycle boundaries and
leaves the synthesis reference untouched.

The accumulator formed 40 such pairs and the filter formed 31. The
previous packer already shared some sites, so counting new pairs alone
overstates the reduction. We count actual A, B, C and D site locations
in each slice after placement. In a separate exploratory test we allowed
pairs across carry blocks. The accumulator could then form 44 pairs,
but the best estimated clocks over the first three seeds fell 6.8% on
average. Restricting pairs to one carry block reduced this loss to 2.8%
over those seeds. The production rule keeps the original placement weights.

## Checks and reproduction

The [Fast build trials](trials.csv) cover 112 routes. The [Minimum area
trials](area_trials.csv) cover the 16 selected implementations from the
mapping searches. The router chose the fastest of seven seeds for Fast
build. The area search used one seed per mapping and compared candidates
that met the requested clock. We checked matching RTL, synthesis output,
pin constraints, clock target and seed sets across versions. The selected
versions of all 32 builds passed SAT equivalence, bitstream readback and
2,000 cycles of simulation with 31,584 known output comparisons per build.
The other Fast build seeds have placement and timing checks only.

The [physical LUT audit](../../../tests/nextpnr/check_artix7_pairs.py)
checked both outputs, the shared inputs and their permutation against all
64 configuration bits per paired site in each selected FASM file. This
includes existing LUT pairs. The `pairs` field counts only new carry pairs.
The `init_bits` field gives the number of configuration bits audited.
An empty image hash means that seed was not selected. Image hashes
exclude the generated date and time fields.

The CLI SHA-256 values are
`7e3a62a083b03ab029433679116897cc8d4fbd36f139019fe667733324282b46`
and
`be7dc7fbfd03b21f12d349fa79a1076a32f678ad6bc171e8c8b73dfaa6715bb5`
for the previous and updated releases. Keep both executables in the
release directory so they use the same installed tools. The
[comparison](../../../scripts/compare_series7_carry.py) uses a fresh
directory per build. Run from the repository root with
`FPGAFLOW_OPENXC7` pointing to the OpenXC7 installation.

```powershell
$old = "gui/target/release/fpgaflow.pre-area39.exe"
$new = "gui/target/release/fpgaflow.exe"
python -B scripts/compare_series7_carry.py --openxc7 $env:FPGAFLOW_OPENXC7 --previous $old --updated $new --work fast-carry --seeds 7
python -B scripts/compare_series7_carry.py --openxc7 $env:FPGAFLOW_OPENXC7 --previous $old --updated $new --work area-carry --objective minimum-area --seeds 1
```

Repeat either command with `--audit` to check saved outputs without
rebuilding. See the [Studio guide](../../../docs/guide/build.md#check-carry-logic-sharing)
for the equivalent user workflow. These comparisons measure area and
timing. They make no build speed claim.
