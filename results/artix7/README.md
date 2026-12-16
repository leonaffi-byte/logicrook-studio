# Artix-7 implementation and checks

This experimental backend runs in the native LogicRook CLI and Studio. Start with the [setup guide and Basys 3 tutorial](../../docs/guide/setup.md#artix-7-with-openxc7). See [the target table](../../lib/artix7.tsv) for the current package list.

The FIR measurements here predate [registered DSP timing and product pairing](../series7/products/README.md). Earlier clock estimates omit paths through multipliers. Use the new matched results to compare FIR clock rates.

The [router comparison](../series7/router/README.md) covers first and repeat builds and checks all 441 enabled 7-series combinations against the previous router.

The [latest counter sweep](../series7/profiles/artix7.csv) verified all 140 Artix-7 codes using 22 physical LUT sites each. The [comparison](../series7/profiles/README.md#catalog-checks) tracks timing changes by family. See the [PicoRV32 results](../series7/profiles/README.md#picorv32) for an example where Fast build used more sites.

## Artix-7 device coverage

Studio and the native CLI build for the eight standard XC7A models in [AMD's product table](https://www.amd.com/en/products/adaptive-socs-and-fpgas/fpga/artix-7.html). The [AMD pinout list](https://www.amd.com/en/developer/resources/adaptive-socs-and-fpgas/package-pinout-files/artix-7-package-device-pinout-files.html) supplies package names. The [stock OpenXC7 distribution](https://github.com/openXC7/distribution#supported-devices) and [Project X-Ray Artix device map](https://github.com/openXC7/prjxray-db/blob/master/artix7/mapping/devices.yaml) cover four models. For the other four, install OpenXC7 and [build the LogicRook router](../../docs/guide/setup.md#artix-7-with-openxc7). All builds here are experimental, with no hardware test.

| Device | LogicRook implementation | Packages |
|---|---|---|
| XC7A12T | OpenXC7 + LogicRook router | CPG238, CSG325 |
| XC7A15T | OpenXC7 + LogicRook router | CPG236, CSG324, CSG325, FGG484, FTG256 |
| XC7A25T | OpenXC7 + LogicRook router | CPG238, CSG325 |
| XC7A35T | OpenXC7 | CPG236, CSG324, CSG325, FGG484, FTG256 |
| XC7A50T | OpenXC7 | CPG236, CSG324, CSG325, FGG484, FTG256 |
| XC7A75T | OpenXC7 + LogicRook router | CSG324, FGG484, FGG676, FTG256 |
| XC7A100T | OpenXC7 | CSG324, FGG484, FGG676, FTG256 |
| XC7A200T | OpenXC7 | FBG484, FBG676, FBV484, FBV676, FFG1156, FFV1156, SBG484, SBV484 |

Open **Target device** and select **Artix-7**. In the CLI, run `fpgaflow devices --family Artix` or `fpgaflow devices --device XC7A75T-1FGG484C`. The table describes the supported targets. `fpgaflow doctor` shows which toolchain is present. The build checks the required extension and database before synthesis.

The [Project Combine database](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/virtex7.txt) contains entries for all eight models. Its [status page](https://prjunnamed.github.io/prjcombine/) lists geometry and bitstream data for the virtex7 database and identifies speed data and verification as unfinished. This is a different database format from Project X-Ray. It cannot be used as a drop-in replacement for the files required by OpenXC7.

Studio and the CLI use the embedded [I/O index](../../lib/artix7_io.tsv) for offline lookup. The [CLI package test](shared_io.csv) checked 8,052 pin and bank assignments across 35 model and package combinations. The 5,677 assignments for the 22 stock combinations match the OpenXC7 CSVs. The other 2,375 match Vivado 2018.3 on all 13 additional combinations. The importer can also check the 1,851 assignments on the 15T and 75T against their shared 50T and 100T package tables. Together with the stock models this gives 7,528 OpenXC7 comparisons. The 12T and 25T use separate Artix package data for their remaining 524 assignments. The [importer](../../scripts/artix7_io.py) verifies the upstream file's SHA-256 and rejects incomplete package coverage. The CLI reports user I/O pins only. Power, configuration-only and transceiver pins are outside this index.

```powershell
fpgaflow devices --device XC7A12T --pins CPG238
python scripts/artix7_io.py --check --openxc7 $env:FPGAFLOW_OPENXC7
```

To run the importer offline, pass `--source PATH` pointing to the pinned `virtex7.txt`. The installed application reads the embedded package data without a network connection. The physical implementation tools still use their own package and electrical validation. A pin lookup cannot establish board compatibility.

To reproduce the extra pin check with a separate Vivado installation, run the [Tcl exporter](../../tests/nextpnr/artix7_pins.tcl) in a scratch folder. It elaborates a two-port module for each additional package. Pass the generated directory to the [CLI test](../../tests/nextpnr/check_artix7_packages.py). Omit `--vivado-pins` to check against the installed open-source package tables alone.

```powershell
$src = (Get-Location).Path
$work = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
Push-Location $work.FullName
try {
    vivado -mode batch -source "$src/tests/nextpnr/artix7_pins.tcl" -tclargs pins
    python "$src/tests/nextpnr/check_artix7_packages.py" --cli "$src/gui/target/release/fpgaflow.exe" --openxc7 $env:FPGAFLOW_OPENXC7 --vivado-pins pins --output io.csv
} finally {
    Pop-Location
}
```

For future ports, [Yosys](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_xilinx.html) has family-level 7-series synthesis. [RapidWright's data manifest](https://github.com/Xilinx/RapidWright/blob/71d7eb00adb232d57e91702d658614564615bca3/src/com/xilinx/rapidwright/util/DataVersions.java#L49-L72) lists device files for all eight models. Its [FAQ](https://www.rapidwright.io/docs/FAQ.html) describes the Vivado dependency for final checks and bitstreams. [openFPGALoader's part list](https://github.com/trabucayre/openFPGALoader/blob/master/src/part.hpp#L104-L111) also includes all eight models. This utility programs an existing image. The [F4PGA device map](https://github.com/f4pga/prjxray-db/blob/master/artix7/mapping/devices.yaml) covers the same four parts as OpenXC7. A new open-source target needs verified placement and routing data, package pins, configuration frames and bitstream metadata for that part. Never substitute a different device based only on the package or logic capacity.

The shared 7-series router also passed a [fresh run of all 140 Artix-7 targets](series7_router.csv) after the Spartan-7, Kintex-7 and Zynq-7000 additions. Each build compared the two frame writers and the packed bitstreams apart from timestamps. The [pin check](series7_router_pins.csv) matched 8,052 user I/O entries across the 35 device and package pairs. The comparison uses generated package data when there is no stock pin map.

## Shared-die validation

LogicRook uses the requested model for capacity checks, the package pinout, the configuration ID and the bitstream header. The [router patch](../../patches/nextpnr-artix7/0005-artix-shared-dies.patch) applies the part limits before placement and again after routing. The [packer](../../gui/src/engine/artix7/parts.rs) checks a pinned layout hash, writes a separate part description before frame packing and verifies both the output part name and the IDCODE register write. It never changes an installed database or rewrites an existing image.

| Target | Physical routing data | IDCODE | Frame addresses | LUTs | FFs | BRAM36 | DSP |
|---|---|---|---:|---:|---:|---:|---:|
| XC7A12T | XC7S25 fabric + Artix package tables | `0x037c3093` | 3,060 | 8,000 | 16,000 | 20 | 40 |
| XC7A15T | XC7A50T fabric | `0x0362e093` | 5,408 | 10,400 | 20,800 | 25 | 45 |
| XC7A25T | XC7S25 fabric + Artix package tables | `0x037c2093` | 3,060 | 14,600 | 29,200 | 45 | 80 |
| XC7A75T | XC7A100T fabric | `0x03632093` | 9,448 | 47,200 | 94,400 | 105 | 180 |

The 12T and 25T share 10,710 tiles and 7,545 common sites with the open XC7S25 data. The [generator](../../scripts/artix7_fabric.py) keeps the pinned routing and delay records and constructs new CPG238 and CSG325 package tables. It combines [Project Combine site assignments](../../lib/artix7_small.tsv) with the I/O tiles in the common database and the additional Artix configuration pin functions. The toolchain stores the generated chip database and both CSVs under `xc7-router`. The build checks their hashes. The 28 extra sites in the independent inventory are transceiver, differential clock, dedicated pad and PCIe sites. **GTP and PCIe are unavailable on the 12T and 25T.** The other two models had exact tile and site name sets on the checked packages.

### What passed

* [140 CLI counter builds](shared_packages.csv) span 35 combinations with four requested speed settings each (`-1`, `-2`, `-2L`, `-3`). Each passed simulation, formal checks, native versus reference frame comparison, part name and IDCODE checks, and decoded bitstream readback. These are software settings. Check the exact order code and grade availability before choosing a device.
* [140 route replays](shared_replay.csv) used stock OpenXC7 nextpnr on the same mapped inputs, constraints and routing databases, including the new small package tables. FASM bytes and parsed post-route JSON matched. The [replay test](../../tests/nextpnr/compare_artix7.py) checks both sets of capacity numbers explicitly and compares all other report fields. Stock reports the larger physical limits on the 12T, 15T and 75T.
* [Independent placement](shared_placement.csv) and [routed loopbacks](shared_fabric.csv) exercised all 2,375 GPIO locations across the 13 added combinations. The latter pairs nearby I/O sites and checks every placed pin after routing. The test compares the pin, bank, site, tile and function to separately exported Vivado 2018.3 reports. On one package per model it also checks the full frame address set, IDCODE, tile names and site inventory. Test netlists with exactly the specified DSP count passed placement. One more DSP triggered the expected capacity error.
* [FIR and PicoRV32](shared_designs.csv) passed all eight builds with the 50 MHz target, seed one, trial pins and both frame assemblers. The FIR exercises eight DSPs. The CPU fixture uses the firmware embedded by [the benchmark](../../scripts/benchmark_artix7.py).
* [Twelve memory builds](shared_memory.csv) covered initialized block RAM, distributed RAM and shift registers on all four devices. Each passed simulation, formal checks, both assemblers and readback. There is no internal clock-to-clock path for a frequency estimate in these fixtures.

**Cross-package routing.** The separate 75-connection XC7A25T CSG325 test now passes both direct router replay and full CLI verification. See [routing and bitstream validation](#routing-and-bitstream-validation) for the scope of the speedup and the reproduction commands.

**Limits.** These tests use trial pins. Do not load the images onto a board. No hardware, external voltages, timing closure on silicon, arbitrary XDC, or full hard IP coverage has been verified. Readback compares two representations of the configuration on disk. The two assemblers share the open feature data. The independent inventory checks layout and identity, leaving the meaning of individual configuration bits and actual board operation unverified.

### Reproduce the checks

Run in the checkout with the LogicRook router installed and a fresh work directory. The first three commands after setup use the open-source tools alone. Vivado is optional and only needed to regenerate the independent reference inventory.

```powershell
$kit = $env:FPGAFLOW_OPENXC7
$work = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))
python scripts/benchmark_artix7.py --openxc7 $kit --matrix --all-grades --compare-frames --jobs 4 --work "$work/matrix"
python tests/nextpnr/compare_artix7.py --openxc7 $kit --matrix "$work/matrix" --jobs 4 --work "$work/replay"
python tests/nextpnr/check_artix7_fabric.py --openxc7 $kit --work "$work/fabric"
$src = (Get-Location).Path
Push-Location $work.FullName
try {
    vivado -mode batch -source "$src/tests/nextpnr/artix7_inventory.tcl" -tclargs inventory
    python "$src/tests/nextpnr/check_artix7_fabric.py" --openxc7 $kit --work checked --inventory inventory
} finally {
    Pop-Location
}
```

## Placement refinement

The [Artix-7 placer](../../patches/nextpnr-artix7/0008-cache-placement-timing-weights.patch) recalculates the weight of each timing arc after timing analysis. During the following moves it reuses that weight and predicts delay at the new location for each arc with nonzero weight. It also checks site legality before updating tentative net costs. The search schedule, random draws and checks for accepting a move stay the same. Building the router with [the installer](../../scripts/build_artix7_router.py) enables this change in the native CLI and Studio.

### Routing checks

[Thirty release comparisons](refine_replay.csv) on XC7A35T CPG236-1 covered five mapped inputs per mode. The optimized and previous routers produced identical FASM bytes, parsed routed netlists, parsed timing and utilization reports, and iteration counts in all 30 pairs. A separate [PicoRV32 check](refine_cpu.csv) reproduced the configuration from the updated CLI in each of the [eight earlier device comparisons](demand_cpu.csv) on seed 1. The device check used automatic trial pins and concurrent jobs, so it contributes no performance measurements.

| Inputs | Seeds per design | Prior refinement (s) | New refinement (s) | Prior place and route (s) | New place and route (s) |
|---|---:|---:|---:|---:|---:|
| Performance | 4 | 7.09 | 5.84 | 35.872 | 31.844 |
| Minimum area winners | 2 | 4.31 | 3.23 | 29.867 | 25.878 |

Times are sums over serial runs, alternating which router ran first by seed. Performance replays use the saved delay matrix. Minimum area replays regenerate it and time only the winning netlist from each search. The refinement step took 20.4% less time overall. The whole process took 12.2% less time, including startup and file access. Other steps also varied. For example, a [prototype comparison](refine_prototype.csv) using saved delay matrices in both modes showed 16.2% less time in refinement and only 3.1% less time for the whole process. These replays exclude synthesis and image packing.

### Shorter search experiments

[Seventy trial placements](refine_search.csv) varied the number of complete cell and chain sweeps per refinement round and the minimum relative wire length improvement. For nonzero thresholds we required a strictly greater improvement than the threshold starting at round four. The control used 15 sweeps and a threshold of zero. Each case used seed 1 with both sets of saved inputs. No shorter schedule improved the geometric mean of Performance clock estimates. The losses ranged from 2.20% to 4.45%. At a 0.2% threshold and 15 sweeps, PicoRV32 finished in seven rounds instead of sixteen, but the CRC estimate dropped from 403.063 to 327.547 MHz. The best geometric mean improvement in Performance LUT sites was only 0.33%. These trials informed the choice to retain the existing schedule. The trial switches are absent from the release.

### Fresh builds with the same CLI

The paired tests used one CLI and two toolchain directories with the same synthesizer, libraries, package data and OpenXC7 release. Only the router and its build manifest changed. Each round ran the same RTL, XDC, requested clock and seed through both versions in alternating order. Timed builds included synthesis, placement, routing, assembly and file readback with no cache reuse. Simulation and formal checks ran separately. Raw synthesis hashes include toolchain paths. Replacing the old toolchain directory with the new one made the synthesis and placement inputs byte-identical. All paired configuration files matched exactly, and the bitstreams matched outside timestamps.

The first [40 runs](refine_trials.csv) used an external drive for the OpenXC7 database. Across the five designs the geometric mean of median build times was 14.17% lower. Conversion to frames alone accounted for 10.044 seconds of the 11.948 seconds saved in total. That step did not change. The refinement step fell from 6.59 to 5.45 seconds. The external-drive comparison overstates the repeatable benefit of the code change.

A separate [storage test](refine_storage.csv) used the same new router and alternating copies of the same OpenXC7 distribution on the external drive and a local SSD. Using the SSD reduced the geometric mean of median full build times by only 0.52%. Total elapsed time was 54.07 seconds externally and 54.25 seconds locally across 20 builds per location. We kept the existing database location.

The [40-build SSD comparison](refine_ssd.csv) used the same local database for both router versions. Conversion times were close at 0.932 and 0.949 seconds summed over the 20 runs per version. The table gives the median of four full builds per version and design, with clocks and site counts common to both routers.

| Design | Prior seconds | New seconds | New router faster | Physical LUT sites | Estimated MHz |
|---|---:|---:|---:|---:|---:|
| Counter | 0.873 | 0.851 | 2/4 | 24 | 402.253 |
| CRC | 2.327 | 2.286 | 4/4 | 420 | 403.063 |
| Accumulator | 2.109 | 2.048 | 3/4 | 436 | 305.810 |
| FIR | 2.276 | 2.252 | 4/4 | 299 | 215.239 |
| PicoRV32 | 6.252 | 5.812 | 4/4 | 1,122 | 170.765 |

The new router won 17 of 20 pairs. **Full build time fell 3.07%** by geometric mean of design medians. PicoRV32 improved 7.03%. Across all 20 pairs, refinement fell from 6.57 to 5.38 seconds, a reduction of 18.11%. The [five separately verified builds](refine_verified.csv) used the installed router through normal CLI discovery. They passed simulation, formal equivalence, comparison with the reference frame and bitstream writers, and readback. Each reproduced its previous verified image outside timestamps. No hardware was used.

### Remaining opportunity

For a five-design improvement of another 5%, refinement alone would need to become about 68% shorter, holding all other stages constant. We estimated this by subtracting the same fraction of each new median refinement time from its median build time, then taking the geometric mean of the five new-to-current ratios. Even halving that step projects only 3.68% less full build time. With the shorter searches losing estimated clock speed, we stopped this round. This estimate applies to the measured flow and workloads. A new synthesis algorithm or a different design mix could change the result. The [stock comparison](#updated-builds-against-stock-tools) predates this router change.

| Router | SHA-256 |
|---|---|
| Prior | `948f2405436abe6a75aa1aa877cb480197a4016f263213b3de8fed335a71def5` |
| Prototype | `191d1c42e75837b2effaa9a789fbf8052ff78bf283ec91fc6d56f0030b635f31` |
| Release | `fac4df477883ac3827d04c1ffdba253bb4a45008f853d498086674ef66418ed9` |

### Reproduce the router comparison

Save the previous toolchain directory before rebuilding the router. Set `PREVIOUS_TOOLCHAIN` and `FPGAFLOW_TOOLCHAIN` to the two toolchain directories and `FPGAFLOW_OPENXC7` to the same kit for both builds. The [benchmark](../../scripts/benchmark_artix7.py) checks both router hashes, rejects matching routers or a different synthesizer and compares the generated configurations. Use the [suite instructions](#reproduce-the-library-tests) to create the inputs for the replay commands. Use fresh output directories.

```powershell
$kit = $env:FPGAFLOW_OPENXC7
$old = $env:PREVIOUS_TOOLCHAIN
$priorRouter = Join-Path $old "xc7-router"
python scripts/benchmark_artix7.py --suite --openxc7 $kit --previous-toolchain $old --repetitions 4 --work paired-builds
python tests/nextpnr/compare_artix7.py --suite speed --openxc7 $kit --previous-router $priorRouter --toolchain $env:FPGAFLOW_TOOLCHAIN --seeds 4 --work paired-performance
python tests/nextpnr/compare_artix7.py --area area --openxc7 $kit --previous-router $priorRouter --toolchain $env:FPGAFLOW_TOOLCHAIN --seeds 2 --work paired-area
```

## On-demand synthesis libraries

LogicRook can skip work on a fresh build when a design uses only a small part of the vendor library. The [preparation tool](../../scripts/prepare_artix7_library.py) checks all 328 black-box declarations and probes the installed synthesizer with a small circuit. The [native driver](../../gui/src/engine/artix7/library.rs) verifies the compiler, Verilog source and RTLIL hashes. It stages one read-only input for all mapping workers. This is separate from reusing previous design results.

The [Yosys change](../../patches/yosys/0016-load-xc7-templates-on-demand.patch) checks the elaborated cells after loading the simulation models. Missing definitions trigger loading the extra library. Hierarchy checks still reject unresolved cells. Once `memory_libmap` has chosen the memory primitives, the mapper opens the distributed RAM and block RAM templates only if matching cell types exist. The [regression test](../../tests/yosys/compare_xc7_libraries.py) exercises ordinary logic, a built-in primitive, a generated differential input instance in a child module, distributed memory, block memory, both together and a missing primitive. It checks the loaded files and compares primitive counts and parameters with full synthesis.

### Wire delay and placement

Removing unused declarations can change internal names and placement. The first on-demand version reduced the single-seed PicoRV32 estimate from 168.27 to 157.83 MHz. The [ABC9 adjustment](../../patches/yosys/0017-xc7-distributed-memory-delay.patch) raises the wire delay estimate from 300 to 450 only when this synthesis pass has mapped distributed RAM and wide LUTs are enabled. Narrow LUT mapping and explicit settings retain their original values. This heuristic aims to account for placement restrictions on memory-capable slices.

On XC7A35T, [12 placement seeds](demand_seeds.csv) gave the following medians. We used seeds 1 and 2 when choosing the setting. The last ten seeds give a separate check. Each row compares the same PicoRV32 RTL, constraints and clock target. The other seeds are placement and routing tests. Seed 1 also passed full verification.

| Seeds | Earlier LUT sites | Updated LUT sites | Earlier MHz | Updated MHz |
|---|---:|---:|---:|---:|
| 1–12 | 1,156 | 1,133.5 | 163.76 | 164.73 |
| 3–12 | 1,157 | 1,135 | 163.21 | 164.30 |

Clock estimates varied by seed. The updated placement lost frequency on some seeds. The file includes a narrow LUT experiment, which achieved a lower median clock. All frequencies in this section are software estimates.

### PicoRV32 on all eight models

The [16 builds](demand_cpu.csv) compare the earlier and current native CLIs with the same router, firmware, single placement seed and 50 MHz target. Each pair used identical automatic pin assignments. All builds passed simulation, formal equivalence, native and reference bitstream comparison and file readback. Do not program these trial images.

| Part | Earlier sites | Updated sites | Earlier MHz | Updated MHz |
|---|---:|---:|---:|---:|
| `xc7a12tcpg238-1` | 1,154 | 1,123 | 167.926 | 161.108 |
| `xc7a15tftg256-3` | 1,180 | 1,154 | 171.116 | 163.265 |
| `xc7a25tcsg325-2L` | 1,154 | 1,135 | 160.128 | 158.579 |
| `xc7a35tcpg236-1` | 1,151 | 1,122 | 168.265 | 170.765 |
| `xc7a50tcpg236-1` | 1,151 | 1,122 | 168.265 | 170.765 |
| `xc7a75tfgg676-2` | 1,172 | 1,152 | 145.539 | 182.648 |
| `xc7a100tfgg484-1` | 1,150 | 1,131 | 151.906 | 156.348 |
| `xc7a200tfbg676-2` | 1,170 | 1,147 | 186.498 | 181.653 |

All eight used fewer sites, saving 2.11% by geometric mean. Estimated frequency increased on four and decreased on four. The overall 2.03% increase depends heavily on the 75T result. The devices share routing fabrics and these observations cover only one CPU design. For a tight clock, check your own constraints with multiple seeds. Set `FPGAFLOW_OPENXC7_LIBRARY=reference` to compare with the original Yosys library path.

### Verification coverage

* All [140 package and speed-setting tests](demand_packages.csv) reproduced the earlier counter's timing and utilization counts. Each passed simulation, formal equivalence, reference bitstream comparison, device identity checks and file readback.
* The [33 initialized block RAM builds](demand_ram.csv) cover 18 and 36 Kibit blocks, three read modes and several data widths. The tests checked the mapped block type, width and mode, compared 615,888 simulated output bits and verified the images using both assemblers.
* The counter produced the same configuration when requesting the original library, when falling back after an executable checksum mismatch and when using the earlier verified library. The comparison ignored image timestamps. These three fallback runs used `--no-check`.
* The original and rebuilt Yosys executables produced identical accumulator netlists in the unmodified iCE40, ECP5, Nexus, MachXO2 and XC7 flows after normalizing toolchain paths. The new Yosys code requires explicit selection by the driver. The engine can still run older installations.

No physical board was used. The bitstream writers use the same underlying open device data.

### Updated builds against stock tools

The [45 trials](demand_trials.csv) use OSS CAD Suite Yosys 0.71+243 with OpenXC7 2026-12-13 as the reference. Both flows use the same design sources and pins on XC7A35T CPG236-1 with one seed. The [summary](demand_summary.csv) compares median fresh build times over three runs per tool and design. Each design also has a verified build, a cache repeat and a checked comparison using both frame and bitstream writers. Those three builds are excluded from the speed calculation. See [the FIR synthesis correction](#interpreting-a-run).

Read the site and clock columns in the order **stock / Performance / Minimum area**. The speed columns compare stock and Performance only.

| Design | Stock seconds | Performance seconds | Speedup | Physical LUT sites | Estimated MHz |
|---|---:|---:|---:|---:|---:|
| Counter | 11.291 | 3.502 | 3.22× | 32 / 24 / 22 | 349.528 / 402.253 / 344.353 |
| CRC | 14.104 | 2.933 | 4.81× | 437 / 420 / 316 | 360.360 / 403.063 / 369.140 |
| Accumulator | 20.646 | 2.964 | 6.97× | 513 / 436 / 427 | 310.752 / 305.810 / 340.020 |
| FIR | 20.341 | 2.387 | 8.52× | 303 / 299 / 277 | 209.074 / 215.239 / 214.408 |
| PicoRV32 | 38.593 | 8.413 | 4.59× | 1154 / 1122 / 1075 | 167.504 / 170.765 / 146.263 |

* Performance achieved **5.31× speedup**, **10.08% fewer physical LUT sites** and **5.86% higher estimated frequency** by geometric mean against stock.
* [Minimum area](demand_area.csv) used **18.83% fewer sites** and had **0.22% lower estimated frequency** than stock. The [candidate list](demand_area_trials.csv) includes every placement. PicoRV32 grew from 1,066 sites at 126.37 MHz in the [prior search](local_area_summary.csv) to 1,075 at 146.26 MHz. The other four winners retained their earlier site counts and clock estimates.
* The [per-design targets](demand_targets.csv) show the remaining gap to 10× build speed, half the physical LUT sites and twice the estimated frequency. Timing and placement are specific to this machine and these designs. LUT positions do not account for all device resources.

The [earlier 4.74× result](local_speed_summary.csv) came from a different set of timings. The reference builds took longer on all five designs this time. Counter times alone ranged from 7.44 to 31.44 seconds on stock and 0.98 to 4.77 seconds in the current CLI. Use the direct paired comparison below to assess the change between releases.

### Earlier versus updated Performance builds

The two CLI versions used the same updated synthesis executable, router, RTL, XDC, seed and clocks on XC7A35T CPG236-1. The earlier CLI loads the precompiled declarations and leaves the new code disabled. The updated CLI opts into both changes. Times include image packing and file readback. Timed builds skipped simulation and formal verification. The current images matched separately checked builds outside header timestamps. Four designs produced the same image on both versions. The PicoRV32 placement changed.

The [first 30 runs](demand_pair.csv) took [**17.4% more elapsed time**](demand_pair_summary.csv) in the updated version. Individual stages varied widely. For example, current counter builds ranged from 1.02 to 3.73 seconds. A separate [80-run repeat](demand_extended.csv) gave [**12.5% less elapsed time**](demand_extended_summary.csv). We ran all jobs serially, alternating order each round. Each version went first four times per design in the repeat.

The [combined results](demand_combined.csv) include all 55 pairs. Each column uses the median per design over 11 builds per version. The geometric mean of the five ratios gives **1.11×**, or **9.6% less elapsed time**. The updated version was quicker in 29 of 55 pairs. Synthesis times in the build log are rounded to tenths of a second. Their approximate medians fell by 25.1% by geometric mean.

| Design | Earlier seconds | Updated seconds | Speedup | Faster pairs | Earlier synthesis seconds | Updated synthesis seconds |
|---|---:|---:|---:|---:|---:|---:|
| Counter | 1.948 | 1.190 | 1.64× | 7/11 | 0.6 | 0.4 |
| CRC | 3.262 | 3.014 | 1.08× | 6/11 | 1.1 | 0.8 |
| Accumulator | 2.982 | 3.409 | 0.87× | 6/11 | 1.0 | 0.7 |
| FIR | 3.728 | 2.925 | 1.27× | 8/11 | 1.1 | 0.9 |
| PicoRV32 | 5.879 | 7.025 | 0.84× | 2/11 | 2.0 | 1.7 |

| Executable | SHA-256 |
|---|---|
| Earlier CLI | `7603973d423f857cbe78087af5e01fdd98926d144b800239cce838d7846c8046` |
| Updated CLI | `77c1536bb2d9a69cf77f805a3baef55ee61fa636cd1e95067539e41b210a140c` |
| Shared synthesizer | `cedd8b0983ce84268a3c2b0f991adc1cb81caf724da6323eadf225b86aefa4ea` |
| Shared router | `948f2405436abe6a75aa1aa877cb480197a4016f263213b3de8fed335a71def5` |

The updated version took longer on the accumulator and PicoRV32. The [PicoRV32 logs](demand_cpu_stages.csv) show why the synthesis gain did not carry through to the total. Median placement and routing rose from 2.95 to 4.21 seconds. Simulated annealing refinement took 16 iterations instead of 7, increasing its median from 0.46 to 1.09 seconds. Router2 took 11 iterations instead of 7 and rose from 1.14 to 1.57 seconds. The initial placement changed little in elapsed time. This result covers one CPU placement seed. The other seeds above measure area and timing quality only.

### Reproduce the library tests

Use the [setup instructions](../../docs/guide/setup.md#artix-7-with-openxc7), including the optional library preparation step. Save a copy of the previous CLI near the checkout so it can find `lib/devices.tsv`. In a fresh PowerShell session, set `PREVIOUS_CLI` to that copy, `OSS_YOSYS` to the stock executable and `FPGAFLOW_OPENXC7` to the kit directory. Run from the checkout with new work folders.

```powershell
$kit = $env:FPGAFLOW_OPENXC7
$cli = ".\gui\target\release\fpgaflow.exe"
$env:FPGAFLOW_TOOLCHAIN = (Resolve-Path ".\gui\target\release\toolchain").Path
$env:FPGAFLOW_OPENXC7_ROUTER = "optimized"
$env:FPGAFLOW_OPENXC7_LIBRARY = "auto"
$env:FPGAFLOW_OPENXC7_MAPPING = "auto"
$env:FPGAFLOW_OPENXC7_ASSEMBLER = "auto"
python tests/yosys/compare_xc7_libraries.py
python scripts/benchmark_artix7.py --cli $cli --openxc7 $kit --matrix --all-grades --jobs 6 --compare-frames --work matrix
python tests/nextpnr/check_artix7_ram.py --cli $cli --size 18 --jobs 5 --work ram18
python tests/nextpnr/check_artix7_ram.py --cli $cli --size 36 --jobs 5 --work ram36
python scripts/benchmark_artix7.py --cli $cli --openxc7 $kit --suite --search minimum-area --repetitions 1 --compare-frames --work area
python scripts/benchmark_artix7.py --cli $cli --openxc7 $kit --suite --repetitions 3 --previous-cli $env:PREVIOUS_CLI --work pair
python scripts/benchmark_artix7.py --cli $cli --openxc7 $kit --suite --repetitions 3 --yosys $env:OSS_YOSYS --check --compare-frames --work speed
python scripts/analyze_artix7.py speed --area area
python scripts/benchmark_artix7.py --cli $cli --openxc7 $kit --suite --repetitions 8 --previous-cli $env:PREVIOUS_CLI --work extended
```

Run the paired and stock speed tests separately on an idle machine. To repeat the eight-model CPU test, use `speed/multi_rv.v` from the suite and build with each CLI. Use the order codes above, `--top multi_rv --auto-pins --freq 50 --seeds 1 --rebuild` and set `FPGAFLOW_OPENXC7_ASSEMBLER=compare`. Choose separate output directories for each build and compare the generated XDC files before comparing placement results.

## Register placement and shared XOR logic

These measurements were taken before the on-demand library changes. See the [updated comparison](#updated-builds-against-stock-tools) for the current results.

### Choosing an objective

These results use one placement seed on XC7A35T CPG236-1 and the same sources, clocks and constraints as the [stock OpenXC7 trials](local_speed_summary.csv). The [installed Performance builds](local_performance.csv) and [Minimum area builds](local_area_checks.csv) passed simulation, formal equivalence, native versus reference frame and bitstream checks, and image readback. No board was used. Timing figures are estimates.

| Design | Stock OSS sites | Performance sites | Minimum area sites | Stock MHz | Performance MHz | Minimum area MHz |
|---|---:|---:|---:|---:|---:|---:|
| Counter | 32 | 24 | 22 | 349.53 | 402.25 | 344.35 |
| CRC | 437 | 420 | 316 | 360.36 | 403.06 | 369.14 |
| Accumulator | 513 | 436 | 427 | 310.75 | 305.81 | 340.02 |
| FIR | 303 | 299 | 277 | 209.07 | 215.24 | 214.41 |
| PicoRV32 | 1,154 | 1,151 | 1,066 | 167.50 | 168.27 | 126.37 |

* Performance used **9.62% fewer physical LUT sites** with **5.55% higher estimated frequency**, by geometric mean against stock. Only the counter image changed relative to the [previous Performance run](edges_summary.csv), ignoring header timestamps.
* Minimum area used **18.96% fewer sites** with **3.10% lower estimated frequency** than stock. The earlier area search saved 15.90%. None of the five designs reached half the stock site count or twice its estimated frequency.
* The [26 placement results](local_area_trials.csv) include every candidate. The [area audit](local_area_summary.csv) also records logical LUT, FF, carry and DSP usage. Its `fresh` columns refer to the earlier Performance builds used for the input cross-check. For current Performance estimates use the table above.
* Physical site savings can come at the cost of additional logic. CRC used 496 logical LUT outputs on 420 sites in Performance and 520 outputs on 316 sites in Minimum area. Each occupied position on a slice counts once, even when both outputs are in use. RAM, DSP, flip-flop and routing resources have separate limits.

### Fresh Performance builds against stock tools

On the same five designs, LogicRook in Performance mode was **4.74× faster** by geometric mean. This [45-run comparison](local_speed_trials.csv) uses the updated release and router. Stock uses OSS CAD Suite Yosys 0.71+243 and OpenXC7 2026-12-13. The [summary](local_speed_summary.csv) reports median seconds from three uncached RTL-to-bitstream builds per design and tool. These runs alternate order. LogicRook also decodes the image. Separate verified builds, cache repeats and independent bitstream comparisons are excluded from the speed ratio.

| Design | Stock seconds | LogicRook seconds | Speedup | Seconds needed for 10× |
|---|---:|---:|---:|---:|
| Counter | 9.006 | 1.066 | 8.45× | 0.901 |
| CRC | 10.241 | 2.800 | 3.66× | 1.024 |
| Accumulator | 9.670 | 2.390 | 4.05× | 0.967 |
| FIR | 10.089 | 2.583 | 3.91× | 1.009 |
| PicoRV32 | 26.377 | 5.398 | 4.89× | 2.638 |

The three counter trials ranged from 5.84 to 34.50 seconds for stock and 1.03 to 3.29 seconds for LogicRook. Tool startup, delay table generation and filesystem caching can affect short runs. The raw results include the first build. The stock FASM hashes matched the [earlier run](edges_summary.csv). All current images matched the [checked Performance results](local_performance.csv) after excluding header timestamps.

The [stage timings](local_speed_stages.csv) give medians in seconds. The seed timer includes loading, packing, placement, routing and writing the result. Router2 is part of that time. The CLI reports synthesis to the nearest tenth of a second. FASM conversion is separate from image packing and readback. These medians exclude process startup and some other work, so they do not sum to the wall time.

| Design | Synthesis | Whole placement and routing run | Router2 within that run | FASM conversion |
|---|---:|---:|---:|---:|
| Counter | 0.6 | 0.292 | 0.02 | 0.063 |
| CRC | 1.0 | 1.321 | 0.40 | 0.054 |
| Accumulator | 0.9 | 1.107 | 0.30 | 0.098 |
| FIR | 1.1 | 1.153 | 0.56 | 0.078 |
| PicoRV32 | 1.9 | 2.949 | 1.17 | 0.139 |

The [per-design targets](local_speed_targets.csv) compare each measured build with one tenth of the stock time, half the occupied LUT sites and twice the estimated clock. No design met any of the three thresholds in this mode. Even ideal pairing of existing LUT outputs would exceed the area budget on every design. Further savings require changing the logic that feeds those LUTs or using other resources.

### How the mapper and router changed

The [XOR search](../../gui/src/engine/parity/basis.rs) looks for inputs occurring together across several parity equations. It groups identical columns, then searches combinations of at most six inputs to make the output equations narrower. For up to eight distinct groups it computes the shortest representation of every combination using the proposed intermediate terms. It limits the work and number of temporary wires. The parent [parity pass](../../gui/src/engine/parity.rs) independently expands every observable equation, including inversions and cancellations, and rejects any difference.

Minimum area tries the [usual pairing](../../gui/src/engine/artix7/remap/dual.rs) on the leading placement. When dense XOR logic is eligible, it also tests a mapping from the original Standard synthesis graph. Terminal functions can share across logic levels only if each feeds one register data input and has no other load. The paired functions must still fit five distinct inputs. Every candidate goes through placement and routing. A failed candidate leaves earlier successful results eligible.

On the [CRC clock tests](local_clock_trials.csv) the 316-site result reached 369.14 MHz. At 370 MHz LogicRook selected 377 sites at 373.83 MHz. At 390 MHz it kept 420 sites at 403.06 MHz. The two-seed run at 50 MHz also selected the 316-site implementation. The build compares the fastest seed for each mapping and uses area only after accounting for the requested clock.

The [router patch](../../patches/nextpnr-artix7/0007-pack-secondary-ff.patch) keeps an eligible pair of registers beside a split LUT6_2. The O6 register goes first. The secondary register can use the direct O5 path only if it is the only load, its placement permits clustering and its controls agree with the first register. The [FASM checker](../../tests/nextpnr/check_artix7_pairs.py) checks the LUT truth tables against all 64 physical INIT bits per pair and verifies local register mux selections. It checked 413 explicit pairs and 207 pairs of local registers on the five area winners.

The [router comparison](local_registers.csv) uses identical input netlists, pins and delay matrices within each pair. The default counter median rose from 384.32 to 419.68 MHz over 12 seeds. Eight seeds per area input gave the medians below. For this isolated experiment CRC used the earlier 331-site prototype to hold its mapping fixed. The release comparison above uses the final 316-site mapping. A tighter cluster can also hurt timing.

| Area input | Previous MHz | Local registers MHz |
|---|---:|---:|
| Counter | 392.43 | 379.22 |
| CRC prototype | 333.44 | 377.33 |
| Accumulator | 324.32 | 319.29 |
| FIR | 208.21 | 205.96 |
| PicoRV32 | 134.49 | 141.56 |

All [140 package and grade trials](local_packages.csv) used the counter and passed software checks. The [physical checks](local_muxes.csv) covered 2,660 paired LUTs and 1,820 local register pairs. The [42 width and timing tests](local_widths.csv) span 12 to 64 bits. The 16-bit area search used 11 sites at a 100 MHz request and 16 sites at 450 MHz. These automated builds use trial assignments. Do not program them.

### CRC on all eight models

With one seed and a 50 MHz request, [all eight CRC builds](local_devices.csv) used **316 physical LUT sites**. Estimated maximum frequencies ranged from 334.45 to 369.14 MHz. Each build passed simulation, formal checks, bitstream comparison and readback. The 35T used the fixed [CRC constraints](crc8.xdc). The other seven builds used automatic pins for software tests only. Do not program these trial images.

The first version tried sharing XOR terms only on the best initial mapping. On some devices another mapping won that first comparison and hid the smaller solution. The final search always starts this extra candidate from Standard. The CSV compares the two searches on the same pins for seven models. The 35T row uses the checked reference build for both columns.

### Minimum area build times

Independent mappings and placement seeds now share a worker pool. The [paired trials](local_timing.csv) use **the same updated router** and tools for both versions of LogicRook. The [median times](local_timing_summary.csv) give a **1.32× speedup** by geometric mean, equivalent to 24.1% less elapsed time. This measures the CLI changes in Minimum area mode. The stock OpenXC7 comparison above measures physical resources and estimated frequencies separately.

| Design | Previous seconds | Current seconds | Speedup | Previous sites | Current sites |
|---|---:|---:|---:|---:|---:|
| Counter | 4.01 | 3.64 | 1.10× | 22 | 22 |
| CRC | 10.02 | 8.60 | 1.17× | 377 | 316 |
| Accumulator | 10.03 | 7.36 | 1.36× | 427 | 427 |
| FIR | 10.69 | 7.36 | 1.45× | 277 | 277 |
| PicoRV32 | 24.79 | 15.86 | 1.56× | 1066 | 1066 |

Three repetitions per design alternated which executable went first. Each run rebuilt from source with one seed, packed the bitstream and decoded the result. The timed builds skipped simulation and formal verification. Every timed current image matched its separately checked build after removing the header timestamp. The checks also required byte-identical FASM. Both versions produced stable results across their three repetitions.

| Executable | SHA-256 |
|---|---|
| Previous CLI | `4fc2598ff7e077674f4eae36b115b76ef143a83191ff38c5ff6a0a108dafe166` |
| Current CLI | `7603973d423f857cbe78087af5e01fdd98926d144b800239cce838d7846c8046` |
| Shared router | `948f2405436abe6a75aa1aa877cb480197a4016f263213b3de8fed335a71def5` |

### Reproduce the area and timing tests

Use fresh work directories in a source checkout. Set `FPGAFLOW_OPENXC7` to the installed kit directory, `OSS_YOSYS` to the stock Yosys executable and `PREVIOUS_CLI` to a saved copy of the earlier binary. Keep that copy near the checkout, for example under `gui/target/release`, so it can find `lib/devices.tsv`. Both versions must support Minimum area.

```powershell
$kit = $env:FPGAFLOW_OPENXC7
$cli = ".\gui\target\release\fpgaflow.exe"
$env:FPGAFLOW_TOOLCHAIN = (Resolve-Path ".\gui\target\release\toolchain").Path
$env:FPGAFLOW_OPENXC7_ROUTER = "optimized"
$env:FPGAFLOW_OPENXC7_MAPPING = "auto"
$env:FPGAFLOW_OPENXC7_ASSEMBLER = "auto"
python scripts/benchmark_artix7.py --openxc7 $kit --cli $cli --yosys $env:OSS_YOSYS --suite --check --compare-frames --repetitions 3 --work performance
python scripts/analyze_artix7.py performance
python scripts/benchmark_artix7.py --openxc7 $kit --cli $cli --suite --search minimum-area --repetitions 1 --compare-frames --work area
python tests/nextpnr/check_artix7_pairs.py --tilegrid "$kit/share/nextpnr/external/prjxray-db/artix7/xc7a50t/tilegrid.json" area/0-crc8-minimum-area/out
python tests/nextpnr/check_artix7_arithmetic.py --openxc7 $kit --cli $cli --work widths --compare-frames --jobs 4
python scripts/benchmark_artix7.py --openxc7 $kit --cli $cli --suite --previous-cli $env:PREVIOUS_CLI --release-objective minimum-area --repetitions 3 --work compare-area
```

The 35T uses the 50T routing grid. Run the paired speed test on an idle machine. Record the router and CLI hashes alongside the measurements.

## Routing and bitstream validation

### Cross-package routing on the XC7A25T

The [stress fixture](../../tests/nextpnr/check_artix7_fabric.py) sorts all 150 CSG325 user pin names, then connects pin 1 to pin 76, pin 2 to pin 77 and so on. Many connections span most of the device. This deliberately differs from the local loopbacks above. The original 120-second LogicRook trial and 90-second OpenXC7 trial had timed out. Longer runs provided completed comparisons for both.

The router can assign an edge pin to a worker whose search region excludes that pin. When the only starting wire on that side cannot reach even one legal neighbour, searching from the opposite end cannot reach it either. The [patch](../../patches/nextpnr-artix7/0006-stop-unreachable-worker-search.patch) ends that attempt after the first step and uses the existing serial retry. It leaves the partitioning, resource constraints and final route validation intact. The check excludes dedicated constants and searches starting from existing routes.

[Measured wall times](edges_wide.csv) cover one complete nextpnr invocation per tool and pair, including loading, packing, placement, routing and output. Both routers used the generated 25T package database. Stock OpenXC7 requires this additional data for the test. Comparisons require identical input netlists and pins, byte-identical FASM, equal parsed post-route JSON and equal route reports.

| Reference | Reference seconds | Updated seconds | Speedup |
|---|---:|---:|---:|
| Stock OpenXC7 nextpnr | 187.428 | 1.842 | 101.76× |
| Previous LogicRook router | 92.003 | 1.793 | 51.32× |

These are two single-seed comparisons of a pathological workload. The circuit is combinational, so it has no clock frequency to report. The separate RTL-to-image test checked every pad, ran 2,000 simulation cycles, passed formal equivalence, matched both frame and bitstream writers and read back 3,192 configuration bits. The generated pin list is for testing only. Do not program it.

The more representative [20 standard routes](edges_standard.csv) cover four seeds each of counter, CRC, accumulator, FIR and PicoRV32. Placement and routing achieved a [2.52× geometric mean speedup](edges_standard_summary.csv) against stock nextpnr. The [five minimum-area inputs](edges_area.csv) gave [2.13× geometric mean speedup](edges_area_summary.csv). All 25 pairs matched FASM bytes, placement JSON and report JSON. These measurements include earlier LogicRook router patches. Some runs overlapped development activity, and the stress test speedup should not be extrapolated to fresh RTL builds.

### Native Series-7 bitstream writer

The [Rust implementation](../../gui/src/engine/artix7/frames/bitstream.rs) ports the uncompressed [Project X-Ray writer](https://github.com/openXC7/prjxray/blob/930365e9b2b1f3e1b843f688e2598b532551eb3b/tools/xc7frames2bit.cc). It recognizes the four pinned frame layouts and checks the target IDCODE. It inserts omitted frame positions, calculates each frame's ECC and pads row boundaries. It retains the xc7frames2bit file header for compatibility. The build log identifies which writer ran. An unfamiliar layout takes the external path in automatic mode.

The default path keeps the frame words in memory. It checks the final image against those words using the independent OpenXC7 `bitread` executable. In `compare` mode, the reference assembler also generates a separate frame file. The external writer builds a second image from that file. Only the digits of the two timestamp fields may differ. Changing an ID, control packet, data word, ECC bit, length field or padding fails comparison.

### Fresh builds with native bitstream packing

These earlier measurements predate the register placement changes. See the [later Performance benchmark](#fresh-performance-builds-against-stock-tools) for the register placement changes and [on-demand synthesis](#updated-builds-against-stock-tools) for current results. The two runs used separate stock timings, so their speed ratios do not measure a change between LogicRook versions.

The [45 trials](edges_trials.csv) ran serially on XC7A35T CPG236-1 with identical RTL and XDC in both flows. The [summary](edges_summary.csv) uses median wall time from three fresh builds per tool and design. Each pair reverses the previous pair's order. The stopwatch includes RTL synthesis through bitstream generation. LogicRook also verifies image contents on disk. Simulation and formal equivalence run in separate verified jobs, alongside one cache repeat and one independent writer comparison per design. See [run modes and the FIR correction](#interpreting-a-run).

| Design | Stock OSS seconds | LogicRook seconds | Speedup | LUT sites, OSS → LogicRook | Estimated MHz, OSS → LogicRook |
|---|---:|---:|---:|---:|---:|
| Counter | 7.715 | 1.282 | 6.02× | 32 → 24 | 349.53 → 384.62 |
| CRC | 9.000 | 2.858 | 3.15× | 437 → 420 | 360.36 → 403.06 |
| Accumulator | 9.477 | 2.558 | 3.70× | 513 → 436 | 310.75 → 305.81 |
| FIR | 10.891 | 2.593 | 4.20× | 303 → 299 | 209.07 → 215.24 |
| PicoRV32 | 25.270 | 5.635 | 4.48× | 1,154 → 1,151 | 167.50 → 168.27 |

Geometric means against stock OSS were **4.21× faster**, **9.62% fewer physical LUT sites**, **13.83% fewer logical LUT entries** and **4.61% higher estimated frequency**. The accumulator lost 1.59% in estimated frequency. Physical LUT occupancy does not measure all device resources. The [per-design gaps](edges_targets.csv) show that no design reached any of the three targets. Even perfect LUT pairing at the current logic counts exceeds the half-area budget in every case.

The complete LogicRook images outside timestamps and the FASM bytes retained their [earlier hashes](search_summary.csv). The synthesis and placement input hashes match after normalizing the Yosys library path, including the `$20` spelling of spaces in synthesized cell names. The stock tools and OpenXC7 data were on a separate drive from the local SSD work folders and LogicRook installation. Disk activity, cache state and run-to-run variation can affect the comparison. The change from the earlier 4.10× does not isolate the writer's contribution.

Across the five separate comparisons, median time for just writing the image was 2 ms for the in-memory implementation and 113 ms for the external writer. The first timer covers generating the image bytes in memory. The second includes process startup and file I/O. These figures exclude translating FASM, reading back the bitstream and other build stages. A previous frame-only log has `bitstream_match=False` in the audit because it supplies no second image for comparison.

### Checks across all eight models

The [package matrix](edges_packages.csv) covers 35 device and package pairs at four speed settings. The [160-image comparison](edges_images.csv) includes those 140 counter builds plus the FIR, PicoRV32, initialized block RAM, distributed RAM and shift-register examples on the 12T, 15T, 25T and 75T. All passed simulation, formal verification, frame and image comparison, part and IDCODE checks and file readback. PicoRV32 simulation skips output samples where RTL returns unknown values. The formal result is a separate check.

The [audit](../../tests/nextpnr/check_artix7_images.py) also compared each result with the build from before the router and writer changes. All 160 matched on pins, FASM, the routed netlist, the timing and utilization report and the image outside timestamps. For JSON comparisons, only the explicit toolchain path prefixes in Yosys library references were normalized. Both writers use the same open device data. Agreement cannot establish how a board will behave.

To reproduce, start with fresh work folders and set the tool locations as in [reproduction](#reproduction). The suite creates the single-file PicoRV32 source with the firmware included. The additional builds use trial pins. Never program these images.

```powershell
$kit = $env:FPGAFLOW_OPENXC7
$cli = ".\gui\target\release\fpgaflow.exe"
$env:FPGAFLOW_OPENXC7_ROUTER = "optimized"
$env:FPGAFLOW_OPENXC7_MAPPING = "auto"
$env:FPGAFLOW_OPENXC7_ASSEMBLER = "auto"
python scripts/benchmark_artix7.py --openxc7 $kit --yosys $env:OSS_YOSYS --suite --check --compare-frames --repetitions 3 --work speed
python scripts/analyze_artix7.py speed
python scripts/benchmark_artix7.py --openxc7 $kit --matrix --all-grades --compare-frames --jobs 6 --work matrix
$parts = "xc7a12tcpg238-1", "xc7a15tftg256-3", "xc7a25tcsg325-2L", "xc7a75tfgg676-2"
$files = "speed/multi_rv.v", "designs/fir_ecp5/fir.v", "results/artix7/fixtures/bram.v", "results/artix7/fixtures/lram.v", "results/artix7/fixtures/srl.v"
$env:FPGAFLOW_OPENXC7_ASSEMBLER = "compare"
try {
    foreach ($part in $parts) {
        foreach ($file in $files) {
            $top = [IO.Path]::GetFileNameWithoutExtension($file)
            $dir = New-Item -ItemType Directory -Path "examples/$top/$part" -Force
            & $cli build $file --device $part --top $top --freq 50 --seeds 1 --auto-pins --rebuild --out "$($dir.FullName)/out"
            if ($LASTEXITCODE -ne 0) { throw "Build failed for $part $top" }
        }
    }
} finally {
    $env:FPGAFLOW_OPENXC7_ASSEMBLER = "auto"
}
python tests/nextpnr/check_artix7_images.py matrix examples --output images.csv
```

To include the previous release, add `--previous OLD_MATRIX OLD_EXAMPLES` to the last command. If the toolchain moved, repeat `--toolchain PATH` for each absolute toolchain directory recorded in the routed JSON. Without a previous build the audit leaves both previous-release comparison columns blank.

### Repeat the router benchmarks

Start in the repository root with the updated router installed. Keep the previous router folder if you want the second comparison. The source directories for `--suite` and `--area` are the completed benchmark work folders described under [reproduction](#reproduction).

```powershell
$kit = $env:FPGAFLOW_OPENXC7
$cli = ".\gui\target\release\fpgaflow.exe"
python tests/nextpnr/check_artix7_fabric.py --openxc7 $kit --wide --cli $cli --work wide-cli
python tests/nextpnr/compare_artix7.py --openxc7 $kit --wide --work wide-stock
python tests/nextpnr/compare_artix7.py --openxc7 $kit --wide --previous-router $env:PREVIOUS_ROUTER --work wide-previous
python tests/nextpnr/compare_artix7.py --openxc7 $kit --suite speed --work standard-replay
python tests/nextpnr/compare_artix7.py --openxc7 $kit --area area --work area-replay
```

## Earlier four-model checks

The [88 counter builds](search_packages.csv) cover the original 22 device and package combinations across four speed-grade requests. Each passed simulation, formal equivalence and image readback with automatically assigned trial pins. Replaying the mapped inputs with the stock OpenXC7 router matched every FASM byte and both parsed placement and timing JSON files. Every bitstream matched the [previous build](arithmetic_packages.csv) after excluding only the creation date and time fields. All 88 used 24 physical LUT sites, 43 logical LUT entries, 34 flip-flops and zero carry blocks. Each package returned the same estimate for all four requested speed grades. The [previous matrix](startup_packages.csv) used 32 sites and eight carry blocks. The [OpenXC7 device table](https://github.com/openXC7/distribution#supported-devices) and the [Project X-Ray mapping](https://github.com/openXC7/prjxray-db/blob/master/artix7/mapping/devices.yaml) describe the four supported Artix-7 devices. The results establish software coverage for these examples. They do not validate boards or characterize speed grades.

## Fresh builds with the updated placer and router

The [45 runs](search_trials.csv) use the same five designs, board constraints, frequencies, single seed and arithmetic mapping as the [previous run](arithmetic_summary.csv). The [summary](search_summary.csv) reports the median of three fresh builds per tool and design. Each design also had a verified build, an identical repeat and a native versus reference frame check. Those three extra jobs are excluded from fresh-build timings. All comparisons ran serially in a local SSD work folder. The OpenXC7 installation and the external OSS CAD Suite were on a separate drive.

| Design | Stock OSS seconds | LogicRook seconds | Speedup | LUT sites, OSS → LogicRook | Estimated MHz, OSS → LogicRook |
|---|---:|---:|---:|---:|---:|
| Counter | 6.386 | 1.960 | 3.26× | 32 → 24 | 349.53 → 384.62 |
| CRC | 9.531 | 2.954 | 3.23× | 437 → 420 | 360.36 → 403.06 |
| Accumulator | 10.745 | 2.642 | 4.07× | 513 → 436 | 310.75 → 305.81 |
| FIR | 17.094 | 2.697 | 6.34× | 303 → 299 | 209.07 → 215.24 |
| PicoRV32 | 25.903 | 6.083 | 4.26× | 1,154 → 1,151 | 167.50 → 168.27 |

Geometric means against stock OSS were **4.10× faster**, **9.62% fewer physical LUT sites**, **13.83% fewer logical LUT entries** and **4.61% higher estimated clock frequency**. LogicRook reproduced the previous synthesis files, placement inputs, FASM and timestamp-independent bitstreams. All five designs passed the simulation, formal, frame comparison and image readback checks. These timings were measured before the four additional shared-die models were enabled. They apply to the original XC7A35T suite.

The stock FIR times ranged from 10.07 to 17.99 s. LogicRook's PicoRV32 times ranged from 5.41 to 11.08 s. Storage and run-to-run variation affect the comparison with the earlier 3.59× figure. Use the paired replays below to isolate this update.

### Placement and routing replays

The [placement change](../../patches/nextpnr-artix7/0003-cache-placement-rejections.patch) remembers unsuccessful site probes only while placing one cell. It preserves random tie breaks and invalidates stale results as the placement advances. The [router change](../../patches/nextpnr-artix7/0004-reuse-wire-lookups.patch) shares a wire lookup across cost calculations and keeps search queue storage between connections. The [builder](../../scripts/build_artix7_router.py) isolates the exported source in a private Git repository and checks that each applied patch can be reversed. This prevents a build under an existing checkout from silently skipping the patches.

Each pair used exactly the same mapped input, pins, delay data, seed and requested clock. The order alternated between seeds. The stopwatch covers the entire nextpnr process, including startup and file output. The test compares all FASM bytes, the complete parsed routed netlist and the complete parsed timing and utilization report. [Executable identities](search_routers.csv) identify each comparison.

| Reference | Matched pairs | Speedup | Results |
|---|---:|---:|---|
| Previous LogicRook router | 20 of 20 | 1.064× | [Raw](search_previous.csv) · [Summary](search_previous_summary.csv) |
| Stock OpenXC7 | 20 of 20 | 2.386× | [Raw](search_replay.csv) · [Summary](search_replay_summary.csv) |
| Stock OpenXC7 on the selected Minimum area inputs | 5 of 5 | 1.892× | [Raw](search_areareplay.csv) · [Summary](search_areareplay_summary.csv) |

Speedups are geometric means of paired time ratios. Summary seconds are sums over the indicated seeds. The previous router spent 41.46 s on the 20 pairs and the new one spent 35.32 s. Most of this reduction came from PicoRV32, where placement legality checks fell from 5.62 to 2.50 s over four seeds. Its paired speedup was 1.37×. The counter improved 1.04×. CRC was effectively unchanged, the accumulator took about 3% longer and FIR about 1% longer.

To compare releases, save the previous `xc7-router` directory including its `build.json`. Follow [the suite instructions](#reproduce-the-arithmetic-results) to generate the mapped inputs in `speed`. Use the previous directory as the reference. Omit `--previous-router` to use stock OpenXC7.

```powershell
python tests/nextpnr/test_artix7_build.py
python tests/nextpnr/compare_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --suite .\speed --previous-router $env:PREVIOUS_ROUTER --work .\previous-replay
```

### What reaching the targets would require

[Per-design target gaps](search_targets.csv) come from `scripts/analyze_artix7.py`. Fresh builds still need a further 1.58× to 3.10× speedup, depending on the design. Half area here means at most half the stock physical LUT sites, rounded down. Each physical site can hold at most two of the counted 5-LUT and 6-LUT entries. Even perfect pairing leaves every current mapping above its area target.

| Design | Target sites | Best possible with current LUT entries | Minimum entries to remove | Current wiring delay (ns) | Wiring budget for twice stock MHz (ns) |
|---|---:|---:|---:|---:|---:|
| Counter | 16 | 22 | 11 | 1.875 | 0.706 |
| CRC | 218 | 248 | 60 | 1.781 | 0.688 |
| Accumulator | 256 | 359 | 205 | 1.734 | 0.073 |
| FIR | 151 | 211 | 120 | 2.263 | 0.009 |
| PicoRV32 | 577 | 768 | 381 | 3.522 | 0.564 |

The wiring budget holds the present critical path's clock-to-Q, logic and setup delays constant and subtracts them from the target period. Other paths can become critical after optimization. FIR traverses four LUT arcs and eight CARRY4 arcs. The accumulator's longest individual connection is 1.317 ns. Shortening those arithmetic paths and reducing the logic count are promising next experiments. Clock estimates come from nextpnr, with no hardware measurement. No design met all three targets.

## Fresh builds with arithmetic mapping

The [45 trials](arithmetic_trials.csv) compare LogicRook Performance against stock OSS CAD Suite Yosys and OpenXC7. The [summary](arithmetic_summary.csv) uses the median of three fresh builds for each tool and design. Each pair used the same RTL, XDC, XC7A35T-CPG236-1 target, clock and placement seed. Round two reversed the build order. Times include bitstream generation. LogicRook also reads back the image and exports the build. Each design had separate simulation and formal checks, a cache hit and an independent assembly comparison. Those jobs are excluded from the timing ratios.

| Design | Stock OSS (s) | Performance (s) | Speedup | OSS sites | Performance sites | OSS MHz | Performance MHz |
|---|---:|---:|---:|---:|---:|---:|---:|
| Counter | 6.260 | 1.342 | 4.67× | 32 | 24 | 349.53 | 384.62 |
| CRC | 9.486 | 3.018 | 3.14× | 437 | 420 | 360.36 | 403.06 |
| Accumulator | 9.862 | 2.585 | 3.82× | 513 | 436 | 310.75 | 305.81 |
| FIR | 10.398 | 3.749 | 2.77× | 303 | 299 | 209.07 | 215.24 |
| PicoRV32 | 25.393 | 6.653 | 3.82× | 1,154 | 1,151 | 167.50 | 168.27 |

Geometric means across the five designs were **3.59× faster fresh builds**, **9.62% fewer physical LUT sites**, **13.83% fewer logical LUT entries** and **4.61% higher estimated maximum frequency**. The counter used zero carry blocks instead of eight. The accumulator used 68 instead of 76. Registers, DSPs and block RAM counts were unchanged. The [area results](#minimum-area-with-arithmetic-mapping) use additional routes. Neither mode achieves all three goals of 10× speed, half the resources and twice the frequency.

The [previous release run](startup_summary.csv) used identical synthesis references for all five designs. The current mapping reduced physical LUT sites by 6.35% and raised estimated frequency by 0.57% overall. The accumulator dropped from 327.01 to 305.81 MHz in Performance. The smaller 429-site Minimum area result at 340.37 MHz came from another placement. The design files and logic mapping for CRC, FIR and PicoRV32 did not change. Their FASM files and timestamp-independent images matched the previous release byte for byte.

Elapsed times in this run were 7.10% longer overall than in the earlier run. The FIR showed the largest change, with individual fresh times of 3.749, 2.614 and 4.155 s against the earlier 2.735 s median. The direct comparison below uses both executable versions on the same machine.

### Direct comparison with the previous executable

The [raw release comparison](arithmetic_releases.csv) contains five rounds of paired builds. The first overlapped completion of the Studio build and is marked `timed=False`. The [release summary](arithmetic_release_summary.csv) uses four clean rounds per executable. Each version ran first twice. Both used the same installed synthesis executable, router, assembler data, board constraints and seed. The measured interval included a fresh build, configuration readback and export. All 50 jobs reproduced the expected synthesis and image hashes for their respective versions after removing the bitstream timestamp.

| Design | Previous median (s) | Current median (s) | Elapsed change | Same image across releases |
|---|---:|---:|---:|---|
| Counter | 1.163 | 1.132 | -2.60% | No |
| CRC | 3.486 | 2.953 | -15.29% | Yes |
| Accumulator | 2.777 | 2.814 | +1.34% | No |
| FIR | 2.789 | 2.875 | +3.08% | Yes |
| PicoRV32 | 7.117 | 7.273 | +2.19% | Yes |

The geometric mean elapsed time fell **2.51%**. CRC accounted for most of that improvement despite matching the previous image. Three of the five current medians were slower. Run-to-run variation is large compared with this change. For example, a 14.02 s PicoRV32 run spent 3.96 s converting FASM. Its placement and routing took 4.7 s, similar to the faster trials. Both versions produced the same CPU image. All designs used identical synthesis references across versions. Changes to the counter and accumulator came after synthesis.

To repeat the paired comparison, use the earlier binary in its original installation tree with its `lib` device tables. Set `FPGAFLOW_TOOLCHAIN` to the same absolute toolchain path for both executables. The [benchmark](../../scripts/benchmark_artix7.py) alternates the order within a run. It checks for stale builds, then reports per-design medians and checks the image hashes for reproducibility.

```powershell
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --previous-cli $env:PREVIOUS_CLI --suite --repetitions 4 --work .\releases
```

The [four-seed comparison](arithmetic_replay.csv) checked 20 placements. Every replay matched the stock router's FASM, placement and report on the same transformed input. Relative to the [previous four-seed results](mapping_replay.csv) the counter used 25% fewer sites and gained 6.28% estimated frequency across seeds. The accumulator used 3.91% fewer sites at 1.29% higher frequency. The other three designs retained their site counts and estimates. These replays overlapped compilation, so use them for placement comparisons only.

The PicoRV32 proof matched 471 registers and 44 memory blocks. Its simulation skipped 12% of samples with unknown RTL outputs. The [CPU notes](#picorv32) describe the limitations of these checks.

## Minimum area with arithmetic mapping

The [35 candidate placements](arithmetic_area.csv) include the five normal targets and two tests with tighter clocks. Each search tried four Yosys mappings, then placed the leading candidate again with compatible LUTs sharing both outputs. The extra placement can also group shorter increments. The mapper now allows LUTs feeding register enables to share sites with other independent functions. The [checks](arithmetic_checks.csv) include all five winners, their resource counts and the [previous area results](paired_checks.csv).

| Design | Stock OSS sites | Previous area sites | Current area sites | Stock MHz | Current area MHz |
|---|---:|---:|---:|---:|---:|
| Counter | 32 | 32 | 22 | 349.53 | 414.42 |
| CRC | 437 | 377 | 377 | 360.36 | 332.34 |
| Accumulator | 513 | 454 | 429 | 310.75 | 340.37 |
| FIR | 303 | 279 | 277 | 209.07 | 206.61 |
| PicoRV32 | 1,154 | 1,071 | 1,071 | 167.50 | 137.95 |

The geometric means relative to stock OSS were **15.90% fewer physical LUT sites**, **14.59% fewer logical entries** and **0.51% lower estimated frequency**. Against the previous Minimum area search, the new search used **8.40% fewer sites** at **6.14% higher estimated frequency**. Register, DSP and block RAM counts stayed unchanged. The counter and accumulator each used fewer carry blocks. These searches pay for additional synthesis and routing. The Performance times above exclude this search.

All winners passed simulation and formal checks, image readback and the reference assembler comparison. The stock router reproduced the complete parsed placement, report and exact FASM for all five selected inputs. The [pair audit](../../tests/nextpnr/check_artix7_pairs.py) checked all 20,992 INIT bits at 328 explicitly paired sites, including the physical pin permutation. Holding CRC to 370 MHz disqualified the 377-site placement at 332.34 MHz. The search retained 420 sites at 403.06 MHz. See the [PicoRV32 verification limits](#picorv32) for the treatment of unknown output samples.

## Updated counter and Fast build checks

See the [four-family measurements](../series7/profiles/README.md) for the updated enable packing, Fast build and the [42 counter builds](../series7/profiles/widths.csv). The earlier width results below use the previous mapping.

## Counter widths and timing

The [arithmetic mapper](../../gui/src/engine/artix7/remap/arithmetic.rs) recognizes unconditionally enabled binary increments on one clock, with ordinary FDRE or FDSE registers. It keeps the registers and synchronous controls. Each group of up to five bits computes its local increment. Its registers load the result exactly when all less significant groups are full. Prefix ANDs are shared. Two functions with up to five distinct inputs can occupy one LUT6_2. The mapper declines observable intermediate sums and carry outputs, protected nets, modified register polarities and existing enables.

Performance uses this layout for eligible widths of 28 to 256. The extra Minimum area placement also considers 16 to 27. The [42 builds](arithmetic_widths.csv) include 41 runs at 100 MHz and a separate 450 MHz test. At 100 MHz, the original and automatic runs used identical synthesis references at each of 17 widths. Seven short widths also ran the area search. Reset near rollover exercises the upper register bits in a short simulation. Every build passed simulation, formal equivalence, reference frame comparison and image readback. The [unit tests](../../gui/src/engine/artix7/remap/arithmetic/tests.rs) also check all 65,536 states at 16 bits, partial groups and unsupported structures.

* Across the nine tested widths from 28 to 64, the geometric means were 24.95% fewer sites and 11.12% higher estimated clock frequency. At 64 bits the result changed from 64 sites at 241.14 MHz to 53 at 302.48 MHz. At 37 bits it changed from 40 sites at 335.46 MHz to 28 at 327.98 MHz.
* The seven short area runs used 36.98% fewer sites at 7.52% lower frequency overall. At 16 bits, 11 sites gave 416.67 MHz. Raising the target from 100 to 450 MHz kept the dedicated chain at 16 sites and 494.32 MHz. These generated counters use a different reset from the Basys 3 example.
* For a comparison where only the last sum bit is live, the mapper can fold the first carry function into one LUT and implement the last two carry selections in a LUT5. The accumulator uses this eight times. Its unused high counter bit can disappear on only one side of a proof during cleanup. [The checker](../../gui/src/engine/transition.rs) now preserves register outputs before cleanup and proves every one of the 288 next-state functions, clock functions and visible outputs.

## Electrical settings and low-voltage banks

The [XDC reader](../../gui/src/engine/artix7/xdc.rs) and Studio pin planner preserve per-port `DRIVE`, `SLEW` and `PULLTYPE` settings. The [guide](../../docs/guide/setup.md#artix-7-with-openxc7) lists accepted values. Unsupported combinations produce an error before placement. The [software tests](../../tests/nextpnr/check_artix7_io.py) exercised [six single-ended standards](arithmetic_electrical.csv) at eight output pins each. They checked routed pad attributes, the FASM features for each physical IOB, input pulldown, frame agreement and readback. Six negative cases checked invalid drive, slew and pull requests, conflicting assignments, output settings on an input and a missing port.

The [native assembler](../../gui/src/engine/artix7/frames/stepdown.rs) now expands the IOB33 `STEPDOWN` tag for the pinned Project X-Ray data. It looks up affected banks in `package_pins.csv` and `part.json`, adds the clock tile setting, and covers the unused halves of IOB tiles in each affected bank. A single-site tile uses the half identified by the segment alias. An unresolved site or bank selects the reference path in automatic mode. Strict comparison stops if either conversion fails.

The [22 LVCMOS18 package tests](arithmetic_banks.csv) used one grade per device and package. They covered one, two or three affected banks per design. Every build passed simulation, formal equivalence, frame comparison and readback. These fixtures test software behavior only. Their pins and voltage settings are unsuitable for board programming.

## Reproduce the arithmetic results

Use the [tool setup](#reproduction) and new output folders for each run. Run the timing comparison on an otherwise quiet machine. The package run uses automatically selected trial pins. The I/O test uses several incompatible electrical configurations as separate software fixtures. Never load any of these test images onto hardware.

```powershell
$env:FPGAFLOW_OPENXC7_ROUTER = "optimized"
$env:FPGAFLOW_OPENXC7_MAPPING = "auto"
$env:FPGAFLOW_OPENXC7_LIBRARY = "auto"
$kit = $env:FPGAFLOW_OPENXC7
python scripts/benchmark_artix7.py --openxc7 $kit --yosys $env:OSS_YOSYS --suite --check --compare-frames --repetitions 3 --work .\speed
python scripts/benchmark_artix7.py --openxc7 $kit --suite --search minimum-area --compare-frames --repetitions 1 --work .\area
python scripts/analyze_artix7.py .\speed --area .\area
python tests/nextpnr/compare_artix7.py --openxc7 $kit --suite .\speed --work .\speed-replay
python tests/nextpnr/compare_artix7.py --openxc7 $kit --area .\area --work .\area-replay
$builds = Get-ChildItem .\area\0-*-minimum-area -Directory | ForEach-Object { Join-Path $_.FullName "out" }
python tests/nextpnr/check_artix7_pairs.py --tilegrid "$kit/share/nextpnr/external/prjxray-db/artix7/xc7a50t/tilegrid.json" @builds
python scripts/benchmark_artix7.py --openxc7 $kit --work .\parts --matrix --all-grades --jobs 4
python tests/nextpnr/compare_artix7.py --openxc7 $kit --matrix .\parts --work .\parts-replay --jobs 4
python tests/nextpnr/check_artix7_arithmetic.py --openxc7 $kit --work .\widths --compare-frames --jobs 3
python tests/nextpnr/check_artix7_io.py --openxc7 $kit --matrix .\parts --work .\io
Remove-Item Env:FPGAFLOW_OPENXC7_MAPPING
Remove-Item Env:FPGAFLOW_OPENXC7_LIBRARY
Remove-Item Env:FPGAFLOW_OPENXC7_ROUTER
```

The [analyzer](../../scripts/analyze_artix7.py) checks sources, constraints and image hashes. The optional `--area` argument also checks the part, target, selected seed, placement and verification status before comparing each area winner. It writes `summary.csv` and `area_summary.csv` under the speed work folder. Reproduce the separate CRC timing test by using the [CRC design](../../designs/crc8_hx1k/crc8.v) with a copy of [its XDC](crc8.xdc) using a 2.702702703 ns period, `--objective minimum-area --freq 370 --seeds 1 --rebuild` and `FPGAFLOW_OPENXC7_ASSEMBLER=compare`.

## Fresh performance with the RAM patch

The [45-run comparison](startup_trials.csv) uses LogicRook’s Performance objective, the optimized router, precompiled declarations and the [RAM template change](#xilinx-ram-template-loading). The [audit](startup_summary.csv) reports the median of three fresh builds per tool and design. Both flows used the same Verilog, XDC, device, speed grade, frequency and seed. The benchmark reversed the order in round two. Each design also had a checked rebuild, a cache hit and a separate checked frame comparison. Those three jobs are excluded from the speed ratio.

| Design | Stock OSS (s) | LogicRook (s) | Speedup | OSS sites | LogicRook sites | OSS MHz | LogicRook MHz |
|---|---:|---:|---:|---:|---:|---:|---:|
| Counter | 7.470 | 1.304 | 5.73× | 32 | 32 | 349.5 | 349.5 |
| CRC | 9.198 | 3.266 | 2.82× | 437 | 420 | 360.4 | 403.1 |
| Accumulator | 9.446 | 2.416 | 3.91× | 513 | 454 | 310.8 | 327.0 |
| FIR | 9.590 | 2.735 | 3.51× | 303 | 299 | 209.1 | 215.2 |
| PicoRV32 | 25.221 | 6.580 | 3.83× | 1,154 | 1,151 | 167.5 | 168.3 |

The geometric mean was **3.85× faster than stock OSS** with **3.49% fewer physical LUT sites**, **5.48% fewer logical LUT entries** and **4.01% higher estimated frequency**. Register, carry, DSP and block RAM counts were unchanged relative to stock. No design reached all three goals of 10× build speed, 50% lower resource use and twice the maximum clock. The area search has [separate results](#dual-output-lut-placement). None of its site counts are combined with the Performance times.

The five LogicRook designs reproduced the synthesis inputs, placement inputs, FASM and timestamp-independent bitstreams from the [earlier library comparison](library_summary.csv). That run used an SSD work directory. Both toolkits still used the same external OpenXC7 installation. Background disk activity and cold starts can affect elapsed time. The first counter build took 23.1699 s in stock OSS. The other two took 7.4698 and 6.0424 s. An [earlier run](startup_busy_trials.csv) overlapped other jobs and [measured 5.74×](startup_busy_summary.csv). Use the repeat above for comparison. The [isolated test](#xilinx-ram-template-loading) controls the mapper input and executable to measure the patch itself.

To reproduce, use the [mapping commands](#reproduce-the-mapping-comparison) with a new work folder and `FPGAFLOW_OPENXC7_LIBRARY` set to `auto`. The patched Yosys installation must include the updated `xilinx/brams_defs.vh`. Verify its contents with the [boundary test](../../tests/yosys/compare_xc7_init.py). The [analyzer](../../scripts/analyze_artix7.py) checks image payloads, source hashes, placements, paths and frame agreement.

## Xilinx RAM template loading

The [Yosys patch](../../patches/yosys/0015-skip-empty-xilinx-init-slices.patch) avoids expanding a 256-bit data or parity slice when its first bit is already beyond the initialization value. This saves work when Yosys loads the block RAM templates, including for circuits with no block RAM. Partially populated slices still run the original loop.

The [boundary test](../../tests/yosys/compare_xc7_init.py) checked both headers against an independent bit-index calculation for 88 slices per header. All 22,528 bits matched for each header, including unknown bits and input widths from 1 to 73,728. The [33 initialized RAM synthesis pairs](ram_netlists.csv) also produced identical JSON hashes across 15 RAMB18E1 and 18 RAMB36E1 designs covering three write modes.

In [six alternating timing pairs](ram_templates.csv), the median wall time for starting Yosys, reading an empty design, loading and applying the block RAM mapper and writing JSON fell from **495.1 to 69.5 ms**. The Verilog reader accounted for 462.3 and 39.3 ms respectively. These are isolated timings. Designs with populated memories still pay for the slices they actually use.

To repeat, point `$old` and `$new` at the original and patched `xilinx/brams_defs.vh`. Keep the original `brams_xc6v_map.v` next to the original header. The test uses one mapper and the same executable for both sets of timings. Choose a new CSV name on each run.

```powershell
$yosys = ".\gui\target\release\toolchain\bin\fpgaflow-synth.exe"
python tests/yosys/compare_xc7_init.py --yosys $yosys $old $new --timing-csv .\ram-templates.csv
```

## Earlier build with precompiled declarations

After [installing the optional router and Xilinx library](../../docs/guide/setup.md#artix-7-with-openxc7), the [second set of 45 runs](library_trials.csv) produced the following [audited medians](library_summary.csv). The two tools used the same target, input files, constraints and seed. Each fresh time is the median of three independent builds. The benchmark excludes verified cache hits, setup and one-time preparation of the device data.

| Design | Stock OSS (s) | LogicRook (s) | Speedup | LogicRook sites | Estimated MHz |
|---|---:|---:|---:|---:|---:|
| Counter | 7.726 | 2.901 | 2.66× | 32 | 349.5 |
| CRC | 13.103 | 4.524 | 2.90× | 420 | 403.1 |
| Accumulator | 12.186 | 3.989 | 3.06× | 454 | 327.0 |
| FIR | 11.843 | 5.839 | 2.03× | 299 | 215.2 |
| PicoRV32 | 28.862 | 8.556 | 3.37× | 1,151 | 168.3 |

Across the five designs, the geometric mean speedup was **2.76× versus stock OSS**, with **3.49% fewer physical LUT sites**, **5.48% fewer logical LUT entries** and **4.01% higher estimated frequency**. Each design used the same numbers of registers, carry blocks, DSPs and block RAMs as its stock counterpart. These numbers fall short of 10× speed, half the resources and twice the frequency.

The [preparation script](../../scripts/prepare_artix7_library.py) reloads the 328 black-box declarations and compares their full module definitions with the Verilog originals. LogicRook checks the hashes of the installed executable, source library and RTLIL before staging a private copy. ABC9 still receives its parametric simulation library. The original and precompiled runs matched on the synthesis, placement input, configuration features and image hashes after removing the generator date and time. The image audit also checks the length of the configuration payload.

The third round was slower for both pipelines on several designs. Some memory-model testing overlapped the second round. Run-to-run variability limits what the change from 2.72× to 2.76× tells us about the optional library. The geometric mean of LogicRook's own fresh times was 2.58% longer in the second set. Use both sets of raw trials to judge variability.

To reproduce, run `python scripts/prepare_artix7_library.py` once, then follow the [mapping comparison](#reproduce-the-mapping-comparison) with `FPGAFLOW_OPENXC7_LIBRARY` set to `auto` and new output folders. Check each fresh log for successful use of the precompiled declarations.

## Carry and XOR mapping

The native backend can reduce the number of physical LUT sites without changing the RTL or adding clock cycles. [Mapping controls and a before/after example](../../docs/guide/setup.md#artix-7-mapping) cover both Studio and the CLI.

* The [carry pass](../../gui/src/engine/artix7/remap.rs) looks at the two LUTs feeding a carry lane. When the select function reads the data LUT and the combined inputs fit in five pins, the mapper composes the two truth tables. It can also factor a six-input select LUT through the data function. It checks all 64 input combinations and rejects conflicting results.
* The [parity pass](../../gui/src/engine/parity.rs) identifies XOR and inverted XOR tables, cancels repeated inputs and shares common terms across output equations. It checks the phase and input set of each observable result before writing the netlist. Limits on cone width, depth and search work let other designs skip this pass.
* The unmodified synthesis output stays in `synth.json`. Rewritten placements use `route_input.json`. Each search candidate gets its own input. The winning route must still pass the requested simulation and formal checks. Unrecognized LUT parameters, fixed cells and protected nets are excluded.

### Results against stock OSS

The [45 trials](mapping_trials.csv) cover five XC7A35T-1CPG236C designs on Windows. Each design has three fresh trials per tool, one checked build, one verified cache hit and one independent assembly comparison. The [audit](mapping_summary.csv) checks RTL, pin, synthesis, placement input and configuration hashes across the corresponding runs. Fresh medians include bitstream generation. LogicRook also reads the image back and exports its files. Verification and cache hits are excluded from the speed ratio. The [previous run](router_summary.csv) used the same accelerated router and assembler before these two mapping passes.

| Design | Stock OSS (s) | LogicRook (s) | Speedup | OSS → LogicRook physical LUT sites | OSS → LogicRook estimated MHz |
|---|---:|---:|---:|---:|---:|
| Counter | 8.292 | 2.894 | 2.87× | 32 → 32 | 349.5 → 349.5 |
| CRC | 12.171 | 4.548 | 2.68× | 437 → 420 | 360.4 → 403.1 |
| Accumulator | 11.135 | 4.267 | 2.61× | 513 → 454 | 310.8 → 327.0 |
| FIR | 11.213 | 4.805 | 2.33× | 303 → 299 | 209.1 → 215.2 |
| PicoRV32 | 27.418 | 8.535 | 3.21× | 1,154 → 1,151 | 167.5 → 168.3 |

The geometric means were **2.72× faster builds**, **3.49% fewer physical LUT sites** and **4.01% higher estimated frequency** than the stock OSS pipeline. Logical LUT entries fell by 5.48%. Register, carry, DSP and block RAM counts stayed the same in each pair. The three goals of 10× build speed, half the resources and twice the frequency remain open. The older [Vivado 2018.3 timings](vivado.csv) divided by these LogicRook times give 20.96× across the four overlapping designs. That historical comparison uses one vendor trial per design and different reporting and timing models.

Compared with the previous LogicRook run, all five synthesis references were byte-identical. CRC shared 68 XOR intermediates, the accumulator composed 96 carry functions, and the FIR factored 18. Neither the counter nor PicoRV32 changed. The physical LUT and clock estimates improved by 3.51% and 5.42% respectively across all five. Fresh elapsed time fell 4.84% overall, but CRC and FIR took longer in the new run. Disk activity, process startup and the first delay calculation vary between runs.

The [four-seed replay](mapping_replay.csv) matched the reference router on all 20 FASM files and complete parsed placement and report JSON files. Across the same seeds in the [previous LogicRook replay](router_replay.csv), the geometric mean changes were 3.11% fewer sites and 3.15% higher estimated frequency. The accumulator used 12.85% fewer sites and CRC gained 10.23% in clock rate. Some seeds regressed. For example, CRC seed 2 needed one more site, and the FIR seed 4 estimate fell by 2.77 MHz. Compilation overlapped this replay, so use it for placement comparisons only.

The [minimum-area search](mapping_area.csv) evaluated four mappings per design. All five winners passed the configured checks. It reduced PicoRV32 from 1,151 to 1,087 sites at 145.29 MHz, below the default 168.27 MHz but above the requested 50 MHz. The standard mapping won on the other four designs. The PicoRV32 result is subject to the [unknown-output coverage limit](#picorv32).

### What limits the clock

For each reported register-to-register critical path, the audit checks that clock-to-output, combinational logic, routing and setup sum to the observed period within 1 ps. The split below uses the LogicRook seed 1 reports. The last column gives the period required to double the stock OSS estimate.

| Design | Logic and register delays (ns) | Routing (ns) | Total (ns) | Target period (ns) |
|---|---:|---:|---:|---:|
| Counter | 2.113 | 0.748 | 2.861 | 1.431 |
| CRC | 0.700 | 1.781 | 2.481 | 1.388 |
| Accumulator | 1.795 | 1.263 | 3.058 | 1.609 |
| FIR | 2.383 | 2.263 | 4.646 | 2.392 |
| PicoRV32 | 2.421 | 3.522 | 5.943 | 2.985 |

Even zero routing delay would leave the present counter and accumulator paths above the target period. They require changes to the logic structure. For the FIR, the remaining routing budget would be about 9 ps. The CRC and PicoRV32 have more headroom for placement improvements, but the limiting path can change after a rewrite. These are router estimates. No device was programmed.

### Reproduce the mapping comparison

From the checkout, use the tool paths in [reproduction](#reproduction) and new output folders. The mapping run used the original Verilog library. To isolate the rewrites, repeat with `FPGAFLOW_OPENXC7_MAPPING` set to `reference` and another work directory. Keep the router and assembly modes fixed.

```powershell
$env:FPGAFLOW_OPENXC7_ROUTER = "optimized"
$env:FPGAFLOW_OPENXC7_MAPPING = "auto"
$env:FPGAFLOW_OPENXC7_LIBRARY = "reference"
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --yosys $env:OSS_YOSYS --work .\mapping-trials --suite --check --compare-frames --repetitions 3
python scripts/analyze_artix7.py .\mapping-trials
python tests/nextpnr/compare_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --suite .\mapping-trials --work .\mapping-replay
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --work .\mapping-area --suite --search minimum-area --repetitions 1 --compare-frames
Remove-Item Env:FPGAFLOW_OPENXC7_MAPPING
Remove-Item Env:FPGAFLOW_OPENXC7_LIBRARY
Remove-Item Env:FPGAFLOW_OPENXC7_ROUTER
```

## Optimized router

[Build the optional router](../../scripts/build_artix7_router.py) after installing the pinned OpenXC7 release. [Setup and selection](../../docs/guide/setup.md#artix-7-with-openxc7) cover prerequisites, the reference fallback and the checksum check. The [router patches](../../patches/nextpnr-artix7/) target [OpenXC7 nextpnr 7077312a](https://github.com/openXC7/nextpnr/tree/7077312a9a78169c8fc43bf104bebcf1c9928e05). Router2 indexes each wire by its tile and position. It allocates search records in groups of 64 as a route reaches them. It checks reservations and thread boundaries before scoring a connection and calculates the base cost once. Configuration output uses buffered writes, a checked flush and close, then an atomic rename. The build also reuses the project's [compact routed JSON writer](../../patches/nextpnr-common/0006-buffer-routed-json.patch) and the Windows allocator.

### End-to-end results

The [45 runs](router_trials.csv) include three fresh trials per tool and design, one verified run, one repeat of that verified run and one assembly comparison. The [summary](router_summary.csv) gives medians for fresh builds. The speed ratio uses the stock OSS times from this run. All builds targeted XC7A35T-1CPG236C with the same design inputs, XDC and seed. See [reproduction](#reproduction) for the versions and the signed FIR synthesis correction used by both tools.

| Design | Stock OSS (s) | Earlier LogicRook (s) | Updated LogicRook (s) | Speedup vs OSS |
|---|---:|---:|---:|---:|
| Counter | 7.399 | 3.858 | 3.691 | 2.00× |
| CRC | 10.808 | 5.728 | 4.334 | 2.49× |
| Accumulator | 11.965 | 5.687 | 4.273 | 2.80× |
| FIR | 11.767 | 5.551 | 4.403 | 2.67× |
| PicoRV32 | 27.280 | 13.886 | 9.805 | 2.78× |

The geometric mean of the five fresh speed ratios was **2.53× vs stock OSS** and **1.27× vs the [previous native assembler build](native_summary.csv)**. The previous measurements were made separately on the same Windows machine. File system load and the first delay-table calculation introduce timing variation. Each new LogicRook FASM hash matched the previous LogicRook hash. The physical LUT and clock comparisons [below](#frame-comparison-and-physical-utilization) still apply. Relative to OSS, the geometric mean physical count was up 0.02% and estimated frequency was down 1.33%. This leaves all three optimization targets open. The OSS measurements include the reference Python assembler. The previous Vivado measurements have not been repeated.

### Router regression test

[Paired replays](router_replay.csv) used identical synthesized netlists and measured delay tables, alternating driver order across four seeds for each design. All 20 pairs matched on every FASM byte, the complete parsed placement and routing JSON, and the complete parsed timing and utilization report. JSON whitespace is immaterial. The geometric mean of 20 reference-to-optimized elapsed time ratios was **1.99× for placement, routing and output**. Some replays overlapped compilation of the CLI. These results exclude synthesis, packing and verification.

The [88 package and grade replays](router_packages.csv) compare the accelerated router with the outputs of the [previous verified matrix](native_packages.csv). All 22 package and device pairs at four grades matched on configuration bytes and both JSON files. This test reroutes the synthesized counter on each target. It does not reassemble the bitstreams or establish speed-grade accuracy.

To repeat the measurements, set the two tool paths as in [reproduction](#reproduction) and choose new work directories.

```powershell
$env:FPGAFLOW_OPENXC7_ROUTER = "optimized"
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --yosys $env:OSS_YOSYS --work .\router-trials --suite --check --compare-frames --repetitions 3
python scripts/analyze_artix7.py .\router-trials
python tests/nextpnr/compare_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --suite .\router-trials --work .\router-replay
$env:FPGAFLOW_OPENXC7_ROUTER = "reference"
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --matrix --all-grades --compare-frames --work .\reference-matrix
python tests/nextpnr/compare_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --matrix .\reference-matrix --work .\matrix-replay
Remove-Item Env:FPGAFLOW_OPENXC7_ROUTER
```

## Native frame conversion

The native CLI and Studio now assemble supported nextpnr-xilinx features directly from the installed Project X-Ray database. LogicRook builds a frame for each address in the fabric grid, applies the routing and logic features, checks for conflicting bit assignments, and passes those frames to OpenXC7's bitstream writer. The independent bitread comparison is unchanged. The stock OpenXC7 tools remain required.

### Fresh builds

With the reference router, the [45 trial records](native_trials.csv) and [cross-checked summary](native_summary.csv) cover the same input files, pins, XC7A35T-1CPG236C target and seed as the earlier trials. Fresh columns use three runs per design, alternating which compiler went first. Verified and identical-repeat columns are single measurements. The separate comparison job runs both assemblers and is excluded from the speed ratios. All times include process startup and are in seconds.

| Design | Current OSS | LogicRook before | LogicRook now | Speed vs OSS | Verified | Identical repeat |
|---|---:|---:|---:|---:|---:|---:|
| Counter | 8.091 | 4.597 | 3.858 | 2.10× | 4.042 | 0.223 |
| CRC | 11.973 | 7.592 | 5.728 | 2.09× | 6.660 | 0.332 |
| Accumulator | 12.686 | 7.756 | 5.687 | 2.23× | 6.802 | 0.262 |
| FIR | 11.871 | 7.755 | 5.551 | 2.14× | 7.960 | 1.268 |
| PicoRV32 | 27.824 | 19.832 | 13.886 | 2.00× | 15.290 | 0.493 |

Across these five designs the geometric mean fresh speed ratio was **2.11× against current OSS** and **1.34× against the previous LogicRook measurements**. The earlier measurements used the Python assembler. The previous and new LogicRook FASM files matched byte for byte for each design. The previous column comes from separate runs on the same shared workstation. Release compilation and other tests overlapped some trials. Timing differences of a few percent could be system noise.

The older Vivado 2018.3 timings below give a geometric mean ratio of 16.53× against the new fresh times for the four common designs. This calculation reuses the prior single-run vendor measurements, including startup. There is no vendor timing for PicoRV32 here.

### Frame comparison and physical utilization

| Design | Reference conversion (s) | Native conversion (s) | Physical LUTs, OSS | Physical LUTs, LogicRook | Estimated MHz, OSS | Estimated MHz, LogicRook |
|---|---:|---:|---:|---:|---:|---:|
| Counter | 1.251 | 0.079 | 32 | 32 | 349.53 | 349.53 |
| CRC | 3.849 | 0.090 | 437 | 425 | 360.36 | 352.98 |
| Accumulator | 2.320 | 0.086 | 513 | 526 | 310.75 | 322.48 |
| FIR | 2.418 | 0.098 | 303 | 305 | 209.07 | 191.46 |
| PicoRV32 | 5.855 | 0.098 | 1,154 | 1,151 | 167.50 | 168.27 |

These are one paired conversion per design. The native measurement includes database loading and formatting in memory. The Python measurement includes interpreter startup and writing its file. The native file write is included in the end-to-end build time. The **30.62×** geometric mean speed ratio applies to conversion alone. The converter matched all reference frame addresses and words in these five checked builds. A separate replay compared 96 files covering the package sweep, the five designs and the three storage fixtures. It also matched in every case. Comparison ignores only Windows versus Unix line endings.

The physical count groups paired 5LUT and 6LUT outputs at the same slice coordinate and A/B/C/D location. The analyzer checks that every logical LUT entry has a unique placement before grouping. Against OSS, the geometric mean physical LUT count changed by **+0.02%**, logical entries by **−0.70%** and timing by **−1.33%**. FF, carry, DSP and block RAM counts matched for each design. Resource usage and estimated timing are unchanged by the converter itself. The 10× fresh speed, half-resource and double-clock targets remain open.

### Reproduce and audit

Run the following with the release CLI built and the two tool paths defined as in [Reproduction](#reproduction). Use a new work directory.

```powershell
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --yosys $env:OSS_YOSYS --work .\native-trials --suite --check --compare-frames --repetitions 3
python scripts/analyze_artix7.py .\native-trials
```

The [audit script](../../scripts/analyze_artix7.py) checks source and XDC hashes, implementation stability, physical occupancy, verification, readback and frame comparison, then writes `summary.csv`. Add `--compare-frames` to a package matrix run to compare both assemblers for every selected part.

For a single job, `FPGAFLOW_OPENXC7_ASSEMBLER` accepts `auto` (default), `reference` or `compare`. Automatic mode falls back to OpenXC7 for different assembler rules, extra part features, unsupported bank or clock expansion, or unknown FASM forms. Comparison mode checks the frame words before packing and the complete [images after packing](#native-series-7-bitstream-writer). Use `--rebuild` to force the test.

## Dual-output LUT placement

In this earlier **Minimum area** test, LogicRook placed the standard mapping and three alternative synthesis mappings. It then tried one extra placement when the leader had [eligible LUT pairs](../../gui/src/engine/artix7/remap/dual.rs). The extra placement reuses the leader’s synthesis result and receives the same seeds. The earlier placement remains eligible. A failed extra route cannot erase it.

Both functions must lie at the same logic depth and require at most five distinct inputs in total. The mapper excludes protected nets, fixed cells and drivers of dedicated carry, wide multiplexer and memory connections. It calculates both halves of the 64-bit truth table, ties the sixth input high and leaves the original register boundaries intact. The two logical LUT entries can then occupy one physical site. Some eligible pairs would already occupy the same site without a constraint.

[Candidate measurements](paired_area.csv) include the previous four mappings, all additional placements and a separate 370 MHz CRC test. [Verification results](paired_checks.csv) record the number of paired sites and physical initialization bits checked. Each design used one seed on the XC7A35T-CPG236 at 50 MHz, except the 100 MHz counter and the tighter CRC test. The 20 original placements reproduced their earlier site counts and clock estimates.

| Design | Four mappings, sites | With pairing, sites | Selected MHz | Paired sites |
|---|---:|---:|---:|---:|
| Counter | 32 | 32 | 349.53 | 0 |
| CRC | 420 | 377 | 332.34 | 115 |
| Accumulator | 454 | 454 | 327.01 | 0 |
| FIR | 299 | 279 | 200.84 | 71 |
| PicoRV32 | 1,087 | 1,071 | 130.01 | 102 |

Across the five designs, pairing lowered physical site count by another 3.77% relative to the four-mapping search. Compared with the stock OSS results, the geometric mean was **8.19% fewer physical LUT sites** and **6.27% lower estimated maximum frequency**. All five winners met the benchmark clocks. The router replays overlapped the package checks, so their elapsed times are for diagnostics only.

At 370 MHz, the 377-site CRC candidate missed timing at 332.34 MHz. LogicRook kept the 420-site mapping at 403.06 MHz. The area objective uses the requested clock as the threshold. Set the real requirement before choosing this objective. Search time includes up to five placements per seed and is excluded from the fresh Performance benchmark.

The five [router replays](paired_replay.csv) produced byte-for-byte identical FASM and equal routed netlists and timing reports with stock and optimized OpenXC7. The [formal verification retry](../../gui/src/engine/transition.rs) preserves separate flip-flops when the first normalization merges registers on just one side. This recovered all 468 PicoRV32 register comparisons and 44 hard-block matches without changing its placed design or extending the proof deadline.

Each selected build passed simulation, formal checks, native versus reference frame comparison and image readback. PicoRV32 simulation excluded 12% of output samples marked unknown by its RTL. The independent [configuration test](../../tests/nextpnr/check_artix7_pairs.py) checked the physical BELs, tied selector, common wiring and every FASM INIT address after the router’s pin permutations. It also detected intentional one-bit changes in each half of a scratch CRC configuration.

Repeat the [area search command](#area-search) with automatic mapping enabled. Run `python tests/nextpnr/compare_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --area .\area-trials --work .\paired-replay` to compare the two routers on each winning placement input. For the three selected paired builds, run the following from the repository root. The 35T uses the 50T tile grid.

```powershell
$grid = Join-Path $env:FPGAFLOW_OPENXC7 "share/nextpnr/external/prjxray-db/artix7/xc7a50t/tilegrid.json"
python tests/nextpnr/check_artix7_pairs.py --tilegrid $grid `
    .\area-trials\0-crc8-minimum-area\out .\area-trials\0-fir-minimum-area\out `
    .\area-trials\0-multi_rv-minimum-area\out
```

## Area search

These measurements predate the carry and XOR rewrites. See [the new area comparison](mapping_area.csv) for the remapped runs. The original [minimum area trials](area.csv) route four mappings at the same seed and clock constraint. The count is the number of physical LUT sites used by each mapping's fastest seed. The search prefers the smallest mapping that meets the clock target. If two candidates tie on size, it takes the faster one. If no clocked candidate meets timing, it keeps the fastest measured miss. This is a bounded search for fewer LUT sites. Check other resources separately.

| Design | Target MHz | Default sites | Selected sites | Selected MHz | Mapping |
|---|---:|---:|---:|---:|---|
| Counter | 100 | 32 | 32 | 349.53 | Standard |
| CRC | 50 | 425 | 418 | 336.36 | Register-aware |
| Accumulator | 50 | 526 | 514 | 311.82 | Uniform LUT cost |
| FIR | 50 | 305 | 305 | 191.46 | Standard |
| PicoRV32 | 50 | 1,151 | 1,095 | 145.48 | Uniform LUT cost |

The geometric means across the five designs give **1.78% fewer physical LUT sites tha LogicRook Performance** and **1.75% fewer than stock OSS**. PicoRV32 saved 56 sites (4.9%) and lost 22.79 MHz of estimated clock margin. The extra work for these searches is excluded from the default build speed figures. All five selected routes passed frame comparison, bitstream readback, simulation and formal verification. The unselected candidates have placement and timing results only.

The [higher clock tests](timing_targets.csv) changed the requested frequency and matching XDC period together on the same RTL and pins. The limits below come from nextpnr. Run hardware and independent timing checks before relying on them.

| Design | Mode | Target MHz | Standard MHz | Selected MHz | Physical LUTs | Selection |
|---|---|---:|---:|---:|---:|---|
| CRC | Balanced | 330 | 352.98 | 352.98 | 425 | Standard. The 418-site alternative reached 290.02 MHz. |
| Counter | Automatic | 360 | 349.53 | 366.17 | 34 | Register-aware. Two more sites. |
| FIR | Minimum area | 200 | 191.46 | 204.08 | 307 | Prefer 5-input LUTs. Two more sites. |

All three winning circuits passed the same checks. To repeat the area search with the current CLI, run the following from the repository root.

```powershell
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --suite --work .\area-trials --search minimum-area --compare-frames --repetitions 1
```

Each selected implementation is in its job's `out` directory. Inspect `flow.json` for the candidate table, `pack.log` for the frame comparisons, and `route.report.json` for the original router measurements. For the higher clock tests, copy the relevant inputs to a fresh directory. Set `create_clock -period` to 1,000 divided by the target MHz, rounded to nine decimal places. Rebuild with the same frequency in `--freq`, the mode in `--objective` and `--seeds 1`.

## Evidence

The [original package sweep](packages.csv) and [fresh dual-assembler sweep](native_packages.csv) cover 88 part numbers, spanning 22 device and package combinations across XC7A35T, XC7A50T, XC7A100T and XC7A200T. Each row identifies the actual speed grade, image SHA-256, check verdicts, estimated frequency and router resources. Each used the same counter, seed 1 and a 100 MHz target. The package sweep auto-assigns trial pins. The results cover grades 1, 2, 3 and 2L for every listed package. They provide no evidence of physical timing or operation on a board.

The fresh sweep required full frame agreement before packing, independent image readback, SAT verification and a 2,000-cycle simulation. All 88 passed with zero unknown samples or mismatches. The exported image digests were recalculated, and all 88 FASM files matched their counterparts from the original sweep. The LUT column contains logical entries.

For every one of the 22 device and package combinations, the router returned the same estimated frequency across all four speed grades. This sweep tests acceptance of the part number and image generation. It cannot distinguish speed grades for timing sign-off.

The normal build reads a literal subset of XDC, selects the part and chip database, runs Yosys and nextpnr-xilinx, then assembles features using Project X-Ray. LogicRook decodes each image with bitread and compares the nonzero configuration bits against its frame file. This detects discrepancies in bitstream conversion. A common error in the architecture data or the earlier feature generation can survive that comparison.

The comparator checks RTL against a functional reconstruction of the winning route over 2,000 cycles. It uses the packer's original primitive and pin attributes on routed wires. The formal step compares the synthesized design with that reconstruction. It checks clocks, register transitions and outputs. Matching DSP48E1 blocks are compared by configuration and equivalent inputs, with shared symbolic outputs. This proof assumes the same DSP behavior on both sides. It does not prove RTL synthesis, bitstream semantics or timing. A model the backend cannot unpack leads to an incomplete verdict.

## Earlier open-source comparisons

These measurements were taken on Windows x64 on an Intel Core i7-14700 with 32 GB of RAM. All four designs targeted XC7A35T-1CPG236C with seed 1. The counter used a 100 MHz constraint and the other three designs used 50 MHz. The LogicRook binary used the project's Yosys 0.70+post and OpenXC7 2026-12-13. The stock compiler was OSS CAD Suite Yosys 0.71+243. The second reference uses that same stock compiler with the older Apio OpenXC7 2026-09-24 router, part database and packing tools.

The first three time columns give the median wall time in seconds across three complete implementations. The two additional columns record single measurements. The [current flow CSV](timings.csv) and [Apio CSV](apio.csv) include input hashes, each trial and separate resource counts. These are small regression designs on a shared development workstation. Some compilation and test jobs overlapped, and the binaries were installed on different drives. Treat the numbers as indicative.

| Design | OSS + current OpenXC7 | OSS + Apio | LogicRook fresh | With verification | Identical repeat |
|---|---:|---:|---:|---:|---:|
| Counter | 9.002 | 7.676 | 4.596 | 5.288 | 0.192 |
| CRC | 12.109 | 11.270 | 7.592 | 8.633 | 0.339 |
| Accumulator | 12.326 | 10.812 | 7.756 | 8.674 | 0.250 |
| FIR | 12.546 | 12.756 | 7.755 | 9.326 | 0.265 |

Both current flows built a device delay matrix on their first run and reused it on subsequent jobs. This saves about 0.9 seconds of device characterization on the tested 35T. A separate CRC comparison produced identical FASM files and the same reported clock estimate with and without the delay table. The older Apio router uses its own delay model.

| Design | LUTs, current OSS / Apio / LogicRook | FFs in LogicRook | Estimated MHz, current OSS / Apio / LogicRook |
|---|---:|---:|---:|
| Counter | 64 / 65 / 64 | 34 | 349.53 / 276.09 / 349.53 |
| CRC | 585 / 585 / 564 | 400 | 360.36 / 273.45 / 352.98 |
| Accumulator | 865 / 889 / 861 | 288 | 310.75 / 187.58 / 322.48 |
| FIR | 422 / 426 / 422 | 243 | 209.07 / 152.14 / 191.46 |

Using geometric means of per-design ratios, LogicRook achieved **1.68×** the fresh build speed of the current OSS flow, **1.0% fewer** reported LUTs and **1.8% lower** estimated frequency. Against the older Apio flow, the corresponding results were **1.54×**, **2.3% fewer** LUTs and **37.1% higher** estimated frequency. A changed delay model can move the frequency number independently of the circuit. The targets of 10× speed, half the resources and twice the clock frequency remain unmet.

The LUT estimate counts packed SLICE_LUTX entries reported by each router. A fracturable physical LUT can have two logical outputs. A route-through can also be counted differently by another tool. Look at every resource class and the actual placed design before making a device-sizing decision.

## Vivado 2018.3 reference

The separate [vendor results](vivado.csv) come from one fresh Vivado 2018.3 batch process per design, using the same sources, pins, part and clock periods. Elapsed time includes startup, synthesis, optimization, implementation, report generation and bitstream writing. The LogicRook denominator in this historical table is the three-trial median before native frame conversion. This comparison uses the older locally installed version. Current vendor versions, project-mode reuse and incremental builds could give different results.

| Design | Vivado seconds | LogicRook speed ratio | Vivado slice LUTs | Registers | DSPs | Estimated MHz |
|---|---:|---:|---:|---:|---:|---:|
| Counter | 98.637 | 21.46× | 1 | 34 | 0 | 363.11 |
| CRC | 71.858 | 9.47× | 421 | 400 | 0 | 273.30 |
| Accumulator | 72.232 | 9.31× | 405 | 287 | 0 | 257.33 |
| FIR | 101.709 | 13.11× | 162 | 252 | 8 | 142.27 |

The geometric mean speed ratio was 12.55×. Two designs fell below 10×. Vivado reported fewer LUTs on every design. The counter illustrates the reporting difference. Vivado listed one LUT and eight carry blocks. OpenXC7 reported 64 packed LUT entries and eight carry blocks. These counts alone cannot establish how many physical LUT sites could be freed for other work.

The Vivado estimate uses 1,000 divided by the clock period minus the worst register-to-register setup slack, both in ns. The implemented design was constrained at its requested clock. This is a slack-based estimate at that operating point. It does not measure a maximum clock on a board or establish an advantage over a different timing model.

Every run warned that configuration voltage and CFGBVS were unspecified. FIR also produced DSP pipeline warnings. No images were programmed. The installed WebPACK configuration reported mandatory WebTalk usage collection at bitstream generation. Review your local tool configuration before running it.

The optional [batch script](../../scripts/benchmark_artix7_vivado.tcl) takes the top module name. Start in a fresh directory containing the benchmark Verilog file and its matching XDC named `pins.xdc`. For example, run `vivado -mode batch -source PATH/benchmark_artix7_vivado.tcl -tclargs crc8` and time the entire process. Inspect `utilization.rpt`, `timing.rpt` and `result.csv`. This vendor tool is strictly a reference. Studio builds Artix-7 with the open-source tools.

## PicoRV32

The separate CPU test combines the [PicoRV32 core](../../designs/rv32i_ecp5/picorv32.v), the [RV32I wrapper](../../designs/rv32i_ecp5/rv32i.v) and [initialized firmware](../../lib/fw/fw_init_rv32i.vh) into a single file shared by both tools. It uses the same 35T part, a 50 MHz constraint and [trial pins](multi_rv.xdc). The firmware and CPU RTL are unchanged.

The CPU uses three read banks per RAM32M register-file primitive. The checker reassembles its two-bit words from paired LUT halves. Each RAM256X1S comprises four 64-bit banks and a tree of MUXF7 and MUXF8 cells. The checker follows the actual bank connections, verifies common write controls and addresses, and checks the mux selects before combining the initialization bits. These models cover the specific modes exercised here. Other port combinations may be rejected.

In the checked release run, 1,735 output samples matched and 239 samples had an unknown RTL value. The testbench excluded those unknown samples. The SAT comparison matched 468 registers and 44 memory blocks (12 RAM32M and 32 RAM256X1S). The memory check compares parameters and proves equivalent input signals while assuming identical primitive behavior. Bitstream readback matched 72,210 nonzero configuration bits. These results do not establish instruction-set compliance or boot behavior on a board.

Across [three fresh CPU trials](picorv32.csv), median elapsed time was 19.832 s for LogicRook and 26.885 s for stock OSS, a 1.36× speedup. The single checked run took 21.638 s. An identical verified repeat took 0.424 s. LogicRook used 1,535 packed LUT entries against 1,526 for OSS. Both used 471 flip-flops and 66 carry blocks. Estimated frequency was 168.27 MHz versus 167.50 MHz.

Before native frame conversion, taking all **five** designs together, geometric means of per-design ratios against the current OSS baseline give **1.61× fresh build speed**, **0.7% fewer packed LUTs** and **1.3% lower estimated frequency**. The FF, carry, DSP and block RAM counts matched for each design. The CPU was measured after the hierarchy and memory checker updates. The other four times were recorded earlier in development. All four were rebuilt with the final release. Their FASM files matched the measured implementations byte for byte, and all four passed formal checks and 2,000 cycles of simulation with zero unknown samples or mismatches.

To repeat this test, use the timing command below with `--cpu` and a separate work directory. The CPU results are excluded from the original four-design ratios.

## Storage and I/O

The [fixtures](fixtures) test three mappings independently on XC7A35T-1CPG236C. The initialized memory patterns exercise both data and parity lanes. The 16-bit fixture uses a RAMB18E1 configured for 1024 × 18 in read-first mode with the other port disabled. A separate mapping handles a single read/write address on RAM64X1S. Other port modes and cascade configurations need their own checks.

| Fixture | Mapping | Compared output bits | Unknown bits | Mismatches | Formal evidence |
|---|---|---:|---:|---:|---|
| [bram.v](fixtures/bram.v) | 1 block RAM | 31,584 | 0 | 0 | Matching configuration and equivalent inputs on 1 block |
| [lram.v](fixtures/lram.v) | 8 distributed memories | 15,792 | 0 | 0 | Matching configuration and equivalent inputs on 8 blocks |
| [srl.v](fixtures/srl.v) | SRLC32E | 1,974 | 0 | 0 | SAT and induction |

For example, run `fpgaflow build results/artix7/fixtures/bram.v --top bram --device XC7A35T-1CPG236C --auto-pins --seeds 1 --freq 50 --rebuild` from the repository root. Use the corresponding file and module name for each fixture. Automatic pins are for software checks only.

[Fifteen additional RAM builds](router_ram.csv) cover one RAMB18E1 at each of 16,384 × 1, 8,192 × 2, 4,096 × 4, 2,048 × 9 and 1,024 × 18. Each width was exercised in READ_FIRST, WRITE_FIRST and NO_CHANGE modes. The [fixture generator](../../tests/nextpnr/check_artix7_ram.py) checks that synthesis and placement preserve the requested mode, including the parity bits of 9- and 18-bit data. The runs compared 201,348 output bits over 2,000 cycles per design with zero unknowns and zero mismatches. Each build passed the hard-block equivalence check, exact frame comparison and bitstream readback. The formal check compares the block configuration and its inputs. The independently simulated RTL tests the behavior of the model. The [standalone testbench](../../tests/nextpnr/ram18_tb.v) also exercises byte strobes, disabled writes and address limits.

The [expanded block RAM sweep](block_ram.csv) covers 33 builds with initialized contents. The 15 RAMB18E1 configurations reproduced their previous FASM hashes. Another 18 builds used [RAMB36E1](https://docs.amd.com/r/en-US/ug953-vivado-7series-libraries/RAMB36E1) at 32,768 × 1, 16,384 × 2, 8,192 × 4, 4,096 × 9, 2,048 × 18 and 1,024 × 36, each in all three write modes. These larger blocks added 414,540 compared output bits for a combined 615,888. Each run passed 2,000 cycles with zero unknowns and zero mismatches, matching memory parameters and equivalent inputs, exact frame comparison and image readback. A single clocked RAM without a register-to-register path can report no frequency estimate.

The [memory importer](../../gui/src/engine/artix7/memory.rs) checks both physical halves against each other before combining duplicated controls. The [OpenXC7 packer](https://github.com/openXC7/nextpnr/blob/7077312a9a78169c8fc43bf104bebcf1c9928e05/himbaechel/uarch/xilinx/pack.cc#L1402-L1424) duplicates data bit 0 at width 1 and parity bit 0 at width 9. Those connections must agree before the model restores the unused padding pins. The checks exclude simultaneous use of port B, ECC, cascade, output registers and active resets. No RAM or board was probed.

To repeat from the repository root, add the toolchain’s `bin` directory to PATH and choose new work directories.

```powershell
python tests/nextpnr/check_artix7_ram.py --work .\ram-sweep
python tests/nextpnr/check_artix7_ram.py --work .\ram36-sweep --size 36 --jobs 3
iverilog -g2012 -s ram18_tb -o .\ram-sweep\model.vvp gui/src/engine/artix7/ram18.v tests/nextpnr/ram18_tb.v
vvp .\ram-sweep\model.vvp
```

When a design has a bidirectional port, the current release skips generic simulation and reports incomplete verification (exit 3). An exploratory tri-state test built an image, but nearly half the sampled RTL output bits were unknown without an external pad driver. A bidirectional bus needs a board-specific testbench and separate validation. The generic flow also lacks full simulation coverage for PLLs, transceivers and uncommon memory configurations.

Five negative tests rejected duplicate pin assignments, a period inconsistent with the requested frequency, a nonexistent package pin, an unsupported timing exception and a missing location.

## Reproduction

Use a native release build, the pinned [OpenXC7 kit](https://github.com/openXC7/distribution/releases/tag/2026-12-13) and a separate [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build) install. From the repository root, choose new work folders on a drive with room for logs and netlists. These PowerShell examples assume the kit and stock Yosys locations are in environment variables.

```powershell
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --work .\matrix --matrix --all-grades --jobs 4 --compare-frames
python scripts/benchmark_artix7.py --openxc7 $env:FPGAFLOW_OPENXC7 --yosys $env:OSS_YOSYS --work .\timings --repetitions 3 --check
```

Omit `--all-grades` to check one grade per package. Omit `--jobs 4` to run one build at a time. The benchmark keeps raw logs, generated inputs, bitstreams and per-run CSV files. All XDC files in this directory serve benchmark runs only. Never load the benchmark images on a board.

To measure the older Apio flow, pass its extracted toolchain as the OpenXC7 path and supply `--apio-chipdb PATH` pointing to the matching xc7a35tcpg236.bin. Use a separate work folder. This mode runs only the reference pipeline.

## Interpreting a run

* **oss** runs the external Yosys, OpenXC7 placement and routing, feature conversion and bitstream packing. The current LogicRook builds use the optimized nextpnr executable and native assembly. Both flows use OpenXC7 device data.
* **fresh** forces a new native build with one seed and disables simulation and formal proof. File readback and CLI export are still included. Exit 3 is expected here.
* **verified** includes RTL simulation and the formal check. **repeat** submits the identical request once more and must find a verified cache hit. A repeat is useful for interactive work and excluded from fresh-build speedups.
* The clock numbers come from the final nextpnr JSON report. LUT and FF figures are router resource counts. Carry, DSP and RAM are separate, so adding their counts would be misleading.

### Why the FIR baseline needs a correction

On the repository's [FIR design](../../designs/fir_ecp5/fir.v), the default DSP packing in both tested Yosys builds extended a signed product differently from the RTL when adding into a wider register. At cycle 12 one accumulator read `0ffffa4a5` in RTL and `fffffa4a5` in the synthesized model. The first visible output discrepancy occurred at cycle 26. The comparison logged 15,797 mismatches in 31,584 compared bits. This happened before routing and with the routed model.

Both measured FIR flows keep the multiplier and its registers in DSP48E1 while excluding adders from DSP folding. The corrected native route passed simulation with zero mismatches and the formal comparison covered 243 registers and eight matching DSPs. Comparing against the faster but functionally different FIR would reward an incorrect implementation.
