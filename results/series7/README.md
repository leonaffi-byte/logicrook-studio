# Spartan-7, Kintex-7 and Zynq-7000 programmable logic

The native LogicRook CLI and Studio use the OpenXC7 flow. The [setup guide](../../docs/guide/setup.md#spartan-7-kintex-7-and-zynq-7000) covers installation, pin lookup and a first build. Artix-7 has a [separate test record](../artix7/README.md).

The FIR measurements here predate [registered DSP timing and product pairing](products/README.md). Earlier clock estimates omit paths through multipliers. Use the new matched results to compare FIR clock rates.

The [router comparison](router/README.md) covers first and repeat builds and checks all 441 enabled 7-series combinations against the previous router. With the same router on both sides, [preparing the placement delay tables](delays/README.md) reduced fresh implementation time by 15.52% across 16 Fast build cases.

The [catalog setup comparison](delays/README.md#preparing-the-full-catalog) covers generating all 441 files from 20 checked local measurements. The [solver comparison](large/README.md#reusing-connections-in-the-equation-solver) examines five larger designs with two placement seeds each. Solving was faster in every case. Total runtime varied.

## What passed

The [updated Performance run](profiles/counter.csv) and [earlier counter run](counter.csv) cover all 301 enabled device, package and grade combinations in the [package table](../../lib/series7_packages.tsv). Each build started from HDL with seed 1, a 100 MHz target and ten automatic pin assignments. We checked unique pins, retained part number and package, a 2,000-cycle post-route simulation, formal equivalence, the native frame and bitstream writers against the OpenXC7 reference writers, and decoded configuration frames. The test rejects any build that reused earlier synthesis or routing.

| Family | Models tested | Device and package pairs | Order codes |
|---|---|---:|---:|
| Spartan-7 | XC7S6, S15, S25, S50, S75, S100 | 16 | 64 |
| Kintex-7 | XC7K70T, K160T, K325T, K355T, K410T, K420T, K480T | 36 | 144 |
| Zynq-7000 PL | XC7Z007S, Z010, Z012S, Z014S, Z015, Z020, Z030, Z035, Z045, Z100 | 34 | 93 |

The measurements apply to one small design. Frequency is nextpnr's estimate. Several speed grades use common timing data. No hardware was programmed. The tests give no assurance about boards, transceivers, processing-system setup, other primitives or timing closure on a particular speed grade. Never program images built with automatic pins.

The updated counter uses 22 physical LUT sites, down from 24. See the [timing changes by family](profiles/README.md#catalog-checks) and the [CPU check](profiles/README.md#picorv32).

## Reproduce the run

Use the pinned OpenXC7 distribution and build the LogicRook router and additional databases as described in the setup guide. Set `FPGAFLOW_TOOLCHAIN` to the native toolchain folder and `FPGAFLOW_OPENXC7` to the extracted OpenXC7 root.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
python scripts/series7_catalog.py --openxc7 $env:FPGAFLOW_OPENXC7 --check
python tests/nextpnr/check_series7.py --cli $cli --openxc7 $env:FPGAFLOW_OPENXC7 --work series7-check --extended-pins --jobs 2
python tests/nextpnr/check_series7.py --cli $cli --openxc7 $env:FPGAFLOW_OPENXC7 --work series7-check --extended-pins --audit
```

Choose a fresh work directory and allow several GB of space. The audit rechecks saved artifacts and compares the result with the CSV. The bitstream digest omits the creation timestamp. The `lut` column counts logical LUT entries. The `sites` column counts distinct physical A, B, C and D LUT sites, including a dual-output LUT only once. The [device table](../../lib/series7.tsv) links to this record. The [license inventory](../../THIRD_PARTY_LICENSES.md) lists the sources and terms.

## Expanded I/O coverage

The [extra pin tables](../../scripts/series7_pins.py) supply 150 missing balls
in banks 16, 35 and 36 of each XC7S75 and XC7S100 package. On XC7Z035
and XC7Z045 the FFG900 and FFV900 packages expose twelve more balls
in bank 9. The shared Zynq grid omits six bonded I/O pairs. LogicRook
uses the XC7Z035 package table to identify the pairs and the adjacent
I/O interface to recover each configuration address. Its three mandatory
configuration-center features are checked against the pinned X-Ray data.

The [explicit constraints test](pins.csv) drives all 648 restored device
and package pin assignments across eight builds. The test checks the ball
and physical I/O site for every pad, simulates the resulting circuit,
proves equivalence and compares configuration output and readback.
Only the added pins were exercised as outputs. Electrical compatibility,
input behavior on these pins and hardware operation remain untested.

```powershell
python tests/nextpnr/check_series7_pins.py --cli $cli --openxc7 $env:FPGAFLOW_OPENXC7 --toolchain $env:FPGAFLOW_TOOLCHAIN --work pin-check
python tests/nextpnr/check_series7_pins.py --cli $cli --openxc7 $env:FPGAFLOW_OPENXC7 --toolchain $env:FPGAFLOW_TOOLCHAIN --work pin-check --audit
```

## Derived Kintex layouts

The optional `--kintex-layouts` install supplies separate graphs, I/O tables,
configuration columns and part IDs for XC7K355T and XC7K410T. The
[generator](../../scripts/kintex_layout.py) reads the column and bond
descriptions in Project Combine. It takes the middle six clock regions
of the XC7K480T pattern for the 355T and removes the top and bottom
turnaround wires. The 410T uses the seven-region XC7K325T pattern with
its own logic, DSP and BRAM columns, tile coordinates and frame addresses.

| Die | IDCODE | Packages | Order codes | Tiles | Modeled sites | Configuration columns | Frames |
|---|---|---|---:|---:|---:|---:|---:|
| XC7K355T | `03747093` | FFG901, FFV901 | 8 | 102,351 | 98,247 | 816 | 34,752 |
| XC7K410T | `03656093` | FBG, FBV, FFG and FFV in 676 and 900 | 32 | 113,880 | 112,581 | 924 | 39,268 |

The [six larger builds](kintex_designs.csv) add a CRC, accumulator and FIR
on one order code per die at a 50 MHz target. Reproduce them with the
same counter command, a fresh directory and `--kintex-designs`. Include
that flag when auditing the results.

For an independent check, we used a local [RapidWright 2026.2.0 beta](https://github.com/Xilinx/RapidWright/releases/tag/v2026.2.0-beta)
standalone JAR. All tile names, coordinates and types, modeled sites,
4,200 package ball assignments, order codes and configuration column
addresses and frame counts matched. RapidWright includes 666 additional
sites on the 355T and 775 on the 410T. Clock regions are compared where
both sources describe them. Of the 29,444 and 33,628 comparable tile
addresses, three on each die differ by one column. The same differences
occur on the original 480T and 325T for `CFG_CENTER_MID`,
`MONITOR_BOT_FUJI2` and `PCIE_BOT`. The generator keeps the X-Ray
convention. Treat the configuration center, monitor and PCIe blocks as
unverified. The column checks do not validate every programmable wire.

Run this optional comparison locally with a compatible Java runtime.
RapidWright may populate its own device cache. The build uses only the
pinned open databases and does not require Java.

```powershell
python tests/nextpnr/check_kintex_layouts.py --database "$env:FPGAFLOW_TOOLCHAIN/xc7-kintex" --jar $env:RAPIDWRIGHT_JAR
```

## Current build profiles

The [placement scheduling comparison](batch/README.md) measures full
Minimum area build times. It checks the trial rankings and the routed
outputs of every seed in the winning mapping.

The [shared clock enable comparison](enables/README.md) uses SHA-512
to compare Minimum area with its previous release and with stock Yosys
and OpenXC7. It also checks the programmed truth tables of paired LUTs.
The [single-mapping Fast build results](enables/fast/README.md) show
how splitting the enables across a wide bank affects LUT use, runtime
and estimated clock frequency on the same design.
The [follow-up placement comparison](enables/spread/README.md) shows
how spreading dense register banks across columns let all eight Artix-7
seeds finish within three minutes each. It also compares the estimated
clocks and occupied LUT sites across all four families.

The [carry sharing comparison](carry/README.md) covers accumulator and
filter builds on all four families. Relative to the preceding release,
the selected implementations occupied 10.98% fewer physical LUT sites
in Fast build and 10.03% fewer in Minimum area. The timing results
vary by design. See the [guide](../../docs/guide/build.md#check-carry-logic-sharing)
for an example.

The [four-family comparison](profiles/README.md) measures Performance and Fast build against the same stock runs and the preceding executable. It includes Artix-7. See the [checked placements](profiles/verification.csv) for image hashes, timing, resource counts and the dual-output LUT audit.

## Earlier comparison with the stock flow

The [summary by design](summary.csv) and [raw samples](trials.csv) cover a counter,
CRC, accumulator and FIR filter on each of XC7S50, XC7K70T and XC7Z020.
Ratios are geometric means of paired results. Speedup is stock wall time
divided by LogicRook wall time. Frequency and LUT sites are changes from stock.

| Device family | Speedup | Estimated Fmax | Occupied LUT sites |
|---|---:|---:|---:|
| Spartan-7 | 4.61× | +0.09% | -12.25% |
| Kintex-7 | 4.74× | +9.97% | -11.26% |
| Zynq-7000 PL | 4.93× | +15.66% | -12.40% |
| All 12 builds | 4.75× | +8.38% | -11.98% |

Four pairs lost estimated clock speed. The Kintex FIR used two additional
LUT sites. Flip-flop and DSP counts stayed the same in every pair. The
goals of 10× speed, 20% higher frequency and 50% lower utilization remain open.
The results describe these small, single-clock designs only.

Both releases ran from the same Windows SSD. The baseline used Yosys
0.71+243 (f67048a5f), OpenXC7 2026-12-13 nextpnr-xilinx, fasm2frames and
xc7frames2bit. LogicRook used its native synthesis, patched router and frame
writer with readback. Both flows applied the signed-product workaround for
the FIR. Every pair used the same XDC, HDL, frequency target and seed 1.
Each flow warmed up once (sample 0), then ran three timed builds in alternating
order. The summary uses the median per flow. Timings include process startup
through image generation. The stock time sums the four invocations. Device
delay tables could be reused. No synthesized or routed designs were reused.
Simulation and proof ran separately. Each timed LogicRook bitstream matched
its verified run after removing timestamps.

To audit the published results, run
`python scripts/check_fpga_benchmarks.py results/series7`. The checker
compares trial counts, target clocks, constraint hashes, image stability
within each flow, resource counts, medians and speedups. Three of the 12
pairs reached the 20% higher Fmax goal. None reached 10× speed or halved
the occupied LUT sites.

The timing run preceded the addition of the XC7K325T and XC7Z012S/014S
mappings. The measured parts do not use those mappings.
Run the [benchmark](../../scripts/benchmark_series7.py) on an idle system.
Set `OSS_CAD_SUITE` to the reference installation and use a new work directory.

```powershell
python scripts/benchmark_series7.py --cli $cli --openxc7 $env:FPGAFLOW_OPENXC7 --yosys "$env:OSS_CAD_SUITE/bin/yosys.exe" --work series7-bench
```

## Coverage boundaries

* XC7K70T FBV485 appears in Project Combine but lacks a corresponding part in the OpenXC7 and RapidWright inventories. Its pin map remains available for inspection.
* XC7K325T uses eight checked package maps and four grades per package. The importer verifies the package bond and bank assignments against the two reference maps, FFG676 and FFG900. XC7Z012S and XC7Z014S share routing data with XC7Z015 and XC7Z020 respectively. LogicRook checks their separate device IDs and resource ceilings. Build the latest router to use these extensions.
* The [offline pin index](../../lib/series7_io.tsv) includes pin names and banks. The CLI lists pins that require the extra `--extended-pins` installation. The `missing_pins` column in the package table records omissions from the stock graph.
* XC7S6 and XC7S15 need the additional S15 graph and X-Ray map. XC7K420T and XC7K480T need the additional K480T graph. The smaller products have separate resource ceilings and bitstream identifiers. The memory-saving generator matched the unmodified generator byte for byte on S15.
* XC7Z010CLG400-1, XC7Z020CLG400-1 and the expanded XC7Z035 and XC7Z045 databases require extra part-specific FASM features. The native writer verifies their expected content. Zynq projects cover programmable logic only. Processing-system boot, MIO and dedicated DDR wiring are outside the flow.
