# Routing dense register banks in 7-series Fast build

All eight Artix-7 placements of the [secworks SHA-512 core](https://github.com/secworks/sha512/tree/24b048915205a86a1900084c277a87c4eaa7290d)
finished within 180 seconds each. The previous router finished five.
Both used the [same shared enables](../fast/README.md), trial pins,
9,911 packed cells, a 50 MHz request and the same delay matrix.

The [placement change](../../../../patches/nextpnr-artix7/0021-spread-dense-register-banks.patch)
lets the placer search up to four columns on each side for each row
when it needs more room. Some columns contain routing or specialized
blocks. Reaching adjacent logic columns sooner helps keep a wide bank
from stretching along the height of the chip. Expansion stops once the
requested density is met. The change applies to Xilinx Fast build with
at least 8,192 packed cells and a density setting below 0.5. LogicRook
requested 0.38 with timing weight 5 for this design.

## Artix-7 placement and routing

Each row uses the same seed on XC7A35T CPG236-1. The [recorded runs](seeds.csv)
include separate processes, loading and report output. We ran up to
three workers per version with other builds running concurrently.
System load varied. The deadline was an experimental limit per route.
We exclude incomplete runs from clock comparisons and make no claim
about their eventual runtime.

| Seed | Previous seconds | Updated seconds | Previous MHz | Updated MHz |
|---|---:|---:|---:|---:|
| 1 | 55.33 | 46.46 | 60.408 | 63.569 |
| 2 | 65.69 | 52.25 | 61.862 | 63.877 |
| 3 | 98.07 | 41.13 | 60.288 | 57.254 |
| 4 | Timeout | 45.12 | | 62.723 |
| 5 | Timeout | 36.36 | | 60.569 |
| 6 | 63.90 | 51.43 | 54.380 | 62.723 |
| 7 | 90.30 | 50.74 | 61.395 | 63.095 |
| 8 | Timeout | 42.97 | | 62.077 |

Seed 3 lost 3.034 MHz. All eight updated estimates cleared 50 MHz.
A separate run of the installed CLI with `--seeds 8` used four workers
and finished in 101.19 seconds including synthesis and verification.
All eight FASM files, clock estimates and site counts matched the
individual replays. The CLI selected seed 2 with 3,954 occupied LUT
sites. The selected result passed 2,000 simulation cycles, formal
equivalence on 3,674 registers and readback of 337,000 configuration
bits. The other seven routes in this build did not undergo those checks.

## Seed 1 across four families

The [paired LogicRook builds](verified.csv) use the same CLI and mapping.
Each passed simulation, a SAT proof of outputs, clocks and next state,
configuration readback and the dual-output LUT checks. The previous
results are the updated builds in the [earlier comparison](../fast/trials.csv).
The [stock Yosys and OpenXC7 measurements](../fast/stock.csv) use the
same source and trial pins. All clocks are software estimates. We had
no hardware measurements.

| Device | Stock MHz | Previous MHz | Updated MHz | Stock sites | Previous sites | Updated sites |
|---|---:|---:|---:|---:|---:|---:|
| XC7S50 CSGA324-1 | 60.111 | 62.590 | 63.690 | 5,181 | 3,960 | 3,956 |
| XC7K70T FBG484-1 | 71.388 | 76.470 | 77.399 | 5,128 | 3,961 | 3,954 |
| XC7Z020 CLG400-1 | 54.493 | 61.350 | 66.939 | 5,145 | 3,962 | 3,961 |
| XC7A35T CPG236-1 | 52.154 | 60.408 | 63.569 | 5,231 | 3,956 | 3,960 |

Geometric means of the four device ratios give **4.28% higher
estimated Fmax** and **0.05% fewer physical LUT sites** relative to
the previous router. Relative to stock, estimated Fmax rose **14.52%**
and occupied LUT sites fell **23.46%**. These figures cover one core.
The two LogicRook versions used the same 5,872 logical LUTs, 3,674
flip-flops and 208 carry cells. Neither used DSPs or block RAM.

The [16 smaller controls](controls.csv) cover a counter, CRC, accumulator
and FIR on each family. The routed designs, reports, FASM, images and
verification outcomes matched between routers.

## Reproduce

Use the [pinned source and setup](../README.md). Prepare two otherwise
identical LogicRook toolchain folders with the router up to patch 0020
and through patch 0021 respectively. Prepare the [delay tables](../../delays/README.md)
for each router. Set `$cli` to the same LogicRook executable for both,
`$kit` to OpenXC7 and `$sha512Checkout` to the pinned source tree.
Use fresh short work paths.

```powershell
python scripts/compare_series7_spread.py --cli $cli --openxc7 $kit `
  --baseline $oldTools --candidate $newTools --rtl $sha512Checkout `
  --work $work --results $results --timeout 180 --jobs 3

python tests/nextpnr/check_series7_placement.py --cli $cli --openxc7 $kit `
  --baseline $oldTools --candidate $newTools --work $controls --jobs 3
```

The [comparison script](../../../../scripts/compare_series7_spread.py)
checks the synthesis executable and Yosys libraries before normalizing
installation paths in the netlist hashes. It checks seed 1 against
the verified CLI routes. Repeat the first command with `--audit` to
check existing outputs. The second command writes `placement_checks.csv`
under `$controls`, published here as `controls.csv`.
