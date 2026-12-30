# Setup and devices

For the first tutorial you need Studio, its native tools and **ECP5** data. A full release bundle is the shortest offline route. A smaller bundle lets you install only the families you use.

Windows examples use PowerShell. In a packaged build, double-click `Guide.html` to open the offline handbook.

## Install a release
<!-- topics: setup cli -->

| Platform | Start here | If Studio cannot find tools |
|---|---|---|
| Windows x64 | Extract the complete ZIP to a writable folder. Start `fpgaflow-studio.exe`. In PowerShell in that folder, run `.\fpgaflow.exe doctor`. | Confirm the sibling `toolchain` folder came out of the ZIP too. |
| Linux x86-64 | From the repository, run `scripts/install.sh --from-archive /path/to/release.tar.gz` with your actual archive. Launch `fpgaflow-studio`. | Check `~/.local/bin` on PATH or use the executable in the extracted bundle. |
| macOS | Open the matching disk image and launch the Studio application. | Keep the application bundle intact. Check **Settings → Toolchain**. |

Use a release matching the platform and CPU. Compare the archive hash with the published `SHA256SUMS.txt`. On Windows use `Get-FileHash` with the ZIP path and `-Algorithm SHA256`. Keep a separate copy of any work before replacing an existing installation. The Linux installer replaces the contents of a recognized install prefix.

The **native** desktop bundle includes the tools used to build designs. Building the Rust front ends alone leaves that toolchain as a separate prerequisite. Developers can follow [the build and installation notes](../install.md) for Windows MSYS2, Linux, macOS or the Linux/WSL backend. A source checkout can have both commands named `fpgaflow`. Check [which one you are running](cli.md#choose-the-executable).

## Install chip data
<!-- topics: databases setup cli -->

Open **Start → Manage databases** or **Settings → Chip databases**. Select the family for your target. **Included** means the bundle already supplies it. Download the matching pack when offered. For an offline install, transfer a matching `fpgaflow-db-<family>-<version>.tar.gz` and choose **Install from file**. A build with no configured download address can still install from a local file.

![Chip databases showing the four included packs and the local installer](images/databases.png)

*This full bundle already includes ECP5. In a smaller bundle, look at the ECP5 row before trying the walkthrough.*

```sh
fpgaflow version
fpgaflow doctor
fpgaflow db list
fpgaflow db path
fpgaflow db install ecp5
```

The last command is only needed for a missing pack and a configured download source. With a file use `fpgaflow db install --file fpgaflow-db-ecp5-<version>.tar.gz`, where `<version>` matches `fpgaflow version` (for example `1.0.0-beta.5`). Reopen the list after installation. The family needs part and routing data even when synthesis works. Use **Settings → Toolchain** to recheck tools or run the family test before debugging your project.

`FPGAFLOW_TOOLCHAIN` selects a native toolchain root containing `bin` and `share`. `FPGAFLOW_DB_DIR` overrides the per-user pack directory and `FPGAFLOW_DB_URL` selects the release pack source. Use a trusted source. The address can be an `https://` server, a folder such as `file:///D:/packs`, or an `http://` server on this computer (`localhost`, `127.0.0.1` or `[::1]`). Write a space as `%20`. LogicRook refuses other `http://` addresses, because someone on the network could change the files on the way, and never follows a redirect to one. See [installation details](../install.md) for platform paths, versions and pack checks.

## Choose a supported part
<!-- topics: devices projects pins boards -->

Open a project and click the device beside its name in the top bar. Search for the device, filter by family, select the row, choose a **Package** and check the status before **Use device**. The package changes the available pins. Revisit constraints after changing any target. **Show unsupported** is useful for understanding limits.

![Target device window with family filters, package and support indicator](images/device.png)

*The package selector is below the device table. The status applies to the selected target. A device entry alone cannot establish compatibility with a particular board.*

| Database | Target examples | Usual physical constraints |
|---|---|---|
| iCE40 | LP, HX, UP, UL and other listed variants | PCF |
| ECP5 | LFE5U and listed ECP5 variants | LPF |
| MachXO | Supported MachXO2, MachXO3 and MachXO3D parts | LPF |
| Nexus | Listed CrossLink-NX and Certus-NX parts | PDC |
| OpenXC7, installed separately | [Artix-7](#artix-7-with-openxc7), [Spartan-7, Kintex-7, Zynq-7000 PL](#spartan-7-kintex-7-and-zynq-7000) | XDC |
| OSS CAD Suite or local router, graphs and Apicula | [Gowin](#gowin-with-oss-cad-suite) | CST |
| OSS CAD Suite with nextpnr-himbaechel and gmpack | [GateMate A1 and A2 preview](../../results/gatemate/README.md) | CCF |
| [Additional open tools](../../results/native/README.md) | ispMACH 4000, XC9500, XC9500XL, XC9500XV, XPLA3, GAL, PAL16, PAL20, PALCE, ATF including ATF15xx, MAX including MAX II and V, Cyclone IV E and 10 LP, Certus-NX, iCE65, small PAL, PEEL and FPLA parts, XC2000 to XC5200, Spartan to Spartan-6, Virtex to Virtex-7, CoolRunner-II, GreenPAK4 and EOS-S3 | Select an exact part |
| Separately built nextpnr-mistral | [417 Cyclone V order codes and five Terasic presets](../../results/cyclonev/README.md) | QSF |

For either preview board, use **New project → Presets** and keep the exact part and package. For other Cyclone V parts, choose **Device only**, filter by the order code and assign every port bit in the QSF. Check the [pin and voltage limits](../../results/cyclonev/README.md) first. Run `fpgaflow doctor` to check which external tools are available. Use the linked Mistral build script for Cyclone V so the routed netlist records the input pin states. Blinky, counter and PWM support routed simulation and formal checks. A verified build returns code 0. If a required check is unavailable, the CLI reports **Not fully verified** and returns code 3. Check the report before using any image. The corresponding virtual panels work with Icarus alone.

Run `fpgaflow devices --family ecp5 --long`. **checked** records build and check evidence for a device. For Cyclone V, `same` in the build and verification columns refers to a tested part with the same image ID and package. **external** offers an [optional implementation driver](cli.md#build-a-bitstream-with-external-tools). It requires a separate installation. Check the driver’s evidence before relying on it. **synth-only** offers [family-level mapping](cli.md#synthesize-for-a-device) without physical implementation. **check-only** lacks formal evidence, **build-only** records a build, **untried** has no recorded run and **blocked** is refused. Look at the package and limits columns. Test coverage can vary within a family. See the [Lattice order codes](../../results/lattice-parts/README.md) and [Artix-7](../../lib/artix7.tsv) inventories. See [family-specific limitations](../families.md) before relying on hard IP, flash support or timing.

## Artix-7 with OpenXC7
<!-- topics: artix devices cli projects -->

Use the **native** Studio or CLI with a LogicRook toolchain. The optional [OpenXC7 distribution](https://github.com/openXC7/distribution/releases/tag/2026-12-13) provides the router, device data, assembler and bitstream tools. Start in a source checkout with the native release already built. The installer uses Python 3.12 or newer and verifies the archive digest.

```powershell
python scripts/install_openxc7.py
$cli = ".\gui\target\release\fpgaflow.exe"
& $cli doctor
& $cli devices --family Artix
& $cli build designs/counter_artix7 --seeds 1
```

**Check a part before starting a project.** The native CLI and Studio can build for all eight standard XC7A devices. The stock OpenXC7 kit covers XC7A35T, XC7A50T, XC7A100T and XC7A200T. **XC7A12T, XC7A15T, XC7A25T and XC7A75T also need the LogicRook router** built below. The catalog shows the capabilities of the software. Run `fpgaflow doctor` to see which router your installation uses.

In **Target device**, select **Artix-7** or search by part number. Hover over a model to see the user I/O count for each package and the number of pins in each bank. Try `fpgaflow devices --device XC7A75T-1FGG484C` for device details or `fpgaflow devices --device XC7A75T --pins FGG484` to list pins and banks offline. Paste an exact part number such as `XC7A75T-1FGG484C` in the search box to check the package and grade. **Copy pin list** copies the same table as `fpgaflow devices --device XC7A75T-1FGG484C --pins`. Choose **Change** to return to the package and grade selectors. See the [device and package table](../../results/artix7/README.md#artix-7-device-coverage).

Pass `--toolchain PATH` to the installer for a different LogicRook toolchain folder. Use the `FPGAFLOW_TOOLCHAIN` environment variable to select that folder when running the native CLI. `--target PATH` extracts to a new location on another drive. `--file ARCHIVE.tgz` uses a downloaded copy of the pinned archive. `--register PATH` runs the checker against a trusted extracted kit and saves its location beside the tools. Set `FPGAFLOW_OPENXC7` to override that location or `OPENXC7_PYTHON` to select the Python executable. Restart Studio after changing environment variables.

1. Open **Basys 3 LED counter** from the examples, or use the Digilent Basys 3 board preset for a new project. The example selects XC7A35T, CPG236, grade 1 and a 100 MHz clock. The CLI accepts both `xc7a35tcpg236-1` and `XC7A35T-1CPG236C`.
2. Open the Verilog and XDC tabs. The 32-bit counter drives its high eight bits onto LEDs. Two registers synchronize the centre button. The [reference board assignments](https://github.com/Digilent/digilent-xdc/blob/master/Basys-3-Master.xdc) use W5 for the clock and U18 for reset. A 10 ns period means 100 MHz. The project frequency and XDC must agree.
3. In **Constraints → Pin planner**, inspect the package pins and banks. Assign a location and I/O standard for each top-level bit. Applying a change keeps the clock statement. Save before rebuilding. The package database cannot confirm the board wiring or supply voltage.
4. Run the build and inspect the selected seed, LUT and register counts, timing estimate, simulation and formal lines. Open the floorplan for placed cells and routing. The counter changes very slowly at its external pins, so the formal next-state check adds coverage to a short simulation.
5. The build directory contains the normalized constraints in `pins.xdc`, placement in `post_pnr.json`, timing and usage in `route.report.json`, configuration features in `design.fasm` and the image in `design.bit`. `pack.log` records the comparison of decoded image bits with the generated configuration frames. This checks the file on disk. No hardware is accessed.

To search for a smaller placement, select [an Artix-7 objective](build.md#choose-an-artix-7-objective).

**Build the LogicRook Artix-7 router.** The [LogicRook router builder](../../scripts/build_artix7_router.py) compiles a patched copy of OpenXC7's nextpnr. The placer remembers rejected locations while it searches for a home for one cell. During placement refinement it reuses timing weights until the next timing analysis. It still updates wire delays for each move that affects the timing cost. The router allocates data as it visits wires, skips scoring rejected connections and reuses search queues. Both output files use buffered writes. The original OpenXC7 installation stays intact.

From the source checkout, use Python 3.12 or later, Git, CMake 3.25 or later, Ninja, a C++ compiler, Eigen and Boost. On Windows use the MSYS2 MinGW64 GCC, binutils and static Boost libraries on `PATH`. Windows builds also compile the pinned mimalloc allocator. Allow space for a temporary source and build directory. Use `--work PATH` to put that directory on another drive.

```powershell
python scripts/build_artix7_router.py --jobs 4
& $cli doctor
& $cli build designs/counter_artix7 --seeds 1 --rebuild
```

The builder fetches exact commits. For offline builds, pass `--nextpnr PATH` and, on Windows, `--mimalloc PATH` pointing to trusted local Git repositories with those commits. Use the same `--toolchain PATH` as for the OpenXC7 installer. A successful build adds `xc7-router` to that LogicRook toolchain. The folder includes the executable, notices, the XC7A12T and XC7A25T package tables, a routing database for those two devices and a build record with hashes. The builder generates these files from open data on your machine. No Vivado installation is needed. The builder applies and checks each patch in a private Git repository, even when the build directory sits inside your checkout.

Patches 0018 and 0019 speed up timing updates and wire searches on [large routed designs](../../results/series7/large/README.md#reusing-routing-costs). Patch 0020 [reduces placement time](../../results/series7/large/README.md#checking-fewer-placement-candidates) by skipping impossible LUT pairs and reusing checks on unchanged parts of a logic tile. It works automatically with all three build objectives. After a router update, regenerate the optional part tables for the new executable.

**Prepare delay tables for fresh builds.** With the optimized 7-series router installed, run this optional command once from the repository root. To cover the entire catalog, first install the additional device and pin databases below.

```powershell
python scripts/build_series7_delays.py --jobs 2
```

For just one part, append `--part xc7s50csga324-1`. Repeat `--part` for other full order codes. The builder uses an empty design to measure 2,401 offsets for placement and routing. For [verified databases and router versions](../../results/series7/delays/README.md#preparing-the-full-catalog), one local measurement can serve several order codes when it matches every previously measured table in the group. Use `--measure-each` to measure each part separately. It needs no board or project files. Each measurement may use three threads.

Studio and the CLI find the new `xc7-delays` folder automatically. Look for **Delay matrix: loaded** in `best.log` on a build with an empty temporary folder. Each file is tied to the part, router and database. A missing or invalid table triggers normal measurement. After replacing a router or database, move the previous `xc7-delays` folder to a backup location and rerun the command. Set `FPGAFLOW_NO_CACHE=1` to bypass the installed and temporary tables. See the [matched build results](../../results/series7/delays/README.md).

To upgrade, save the old `xc7-router` directory outside the toolchain, then rerun the builder. It refuses to overwrite an existing installation. Keep the old directory intact to [compare both versions on the same netlists](../../results/artix7/README.md#placement-and-routing-replays) or restore it if the new build fails. To measure the complete build, keep a copy of the previous toolchain as well. The [router comparison](../../results/artix7/README.md#placement-refinement) uses the same CLI, design files and synthesizer with both installations.

Restart Studio and check **Settings → Toolchain** or run `doctor`. The default `auto` mode selects the optimized router when its revision matches the kit and the executable matches its recorded checksum. For the four stock models, LogicRook can fall back to the reference router. A model that needs the extension will stop with a setup message if it is missing or mismatched. The build notes identify the selected router. In PowerShell, set `$env:FPGAFLOW_OPENXC7_ROUTER = "reference"` for stock placement and routing or `"optimized"` to require the new executable. Use `Remove-Item Env:FPGAFLOW_OPENXC7_ROUTER` to restore automatic selection in that shell. See the [benchmarks and replay checks](../../results/artix7/README.md#optimized-router).

The updated router measures independent delay paths concurrently on the first build for a routing database. Later builds can reuse those measurements. The [7-series router comparison](../../results/series7/router/README.md) separates these two cases and checks that the delay tables, placement, timing and configuration still match.

**DSP timing.** For [registered product pairing](build.md#compare-registered-products), use a native synth build with Yosys patch 0018 and rebuild the optimized router with patch 0015. The matching router records its timing patch in `xc7-router/build.json`. An older router or the reference router leaves product pairing disabled. The build notes report how many DSP slices and cascades the timing model recognized. Its maximum delays and setup times cover selected multiply paths. Hold timing, speed grades and board behavior need independent validation.

**Try a smaller device.** After installing the router, run this from the repository root with a fresh output directory.

```powershell
& $cli devices --device XC7A12T --pins CPG238
& $cli build designs/counter_artix7/counter.v --device xc7a12tcpg238-1 --top counter --freq 100 --seeds 1 --auto-pins --out trial-12t
Get-Content trial-12t/pack.log
```

Check that the part name, IDCODE and frame readback matched. This trial uses automatic pins. **Do not program the trial image.** The Basys 3 XDC belongs to a different package. Use the board schematic to prepare a new XDC for any real project. The small-device routing data lacks GTP and PCIe sites. Timing is an estimate and no board was tested. See [shared-die validation](../../results/artix7/README.md#shared-die-validation).

**Optional faster synthesis.** From the checkout, run `python scripts/prepare_artix7_library.py` once. Pass `--toolchain PATH` for a custom installation. This builds a local copy of the extra Xilinx primitive declarations in Yosys RTLIL format. The script verifies that every black-box module loads with the original parameters and ports. It leaves the Verilog files intact.

Rebuild and look for **Loading 7-series primitive and memory libraries on demand** in the log. The preparation script tests whether the installed synthesizer supports this mode. Each mapping reads the simulation models first. If a cell still needs a definition, Yosys reads the extra declarations from the verified copy. After mapping memories, it opens only the templates needed for distributed RAM and block RAM. For designs using distributed RAM and wide LUTs, ABC9 puts more weight on wire delay. See the [library checks and measured results](../../results/artix7/README.md#on-demand-synthesis-libraries).

With an earlier synthesizer you may see **Using verified precompiled 7-series declarations** in Performance mode. Earlier versions use the original library for mapping searches. After a toolchain upgrade, move the old `xc7-library` folder aside and rerun the preparation script. A mismatched checksum disables the optimization. If the main synthesis fails, LogicRook retries it with the original library.

For a comparison, set `$env:FPGAFLOW_OPENXC7_LIBRARY = "reference"` in PowerShell and rebuild. Restore automatic selection with `Remove-Item Env:FPGAFLOW_OPENXC7_LIBRARY`. Changes in internal net names can affect placement. Compare clock estimates and site counts on your own design.

Builds from the patched Yosys 0.70 sources also skip Xilinx RAM initialization slices that are entirely outside the input data. Partial data and parity slices still use the original calculation. This optimization is independent of the precompiled declarations. Developers can check an installed header with [the boundary test](../../tests/yosys/compare_xc7_init.py).

**Read the resource report.** The physical LUT count uses placement locations. One physical LUT can supply both a five-input output and a six-input output. If they share a site, the utilization bar counts it once. The build notes include the logical count as well. The unmodified router JSON retains the original `SLICE_LUTX` entries. The 32-bit example can place 43 logical LUT entries in 22 sites by sharing both sums and clock enables. Find the exact count for your package in `flow.json` and the build summary.

**Check frame generation and image packing.** The default flow converts supported FASM features to frames, adds the error-correction bits and packs the image in memory. It uses the OpenXC7 reference tools for unfamiliar features or layouts. The final image always goes through the independent OpenXC7 decoder. See the [writer and routing checks](../../results/artix7/README.md#routing-and-bitstream-validation).

To audit the two implementations, run the following in PowerShell from the checkout.

```powershell
$env:FPGAFLOW_OPENXC7_ASSEMBLER = "compare"
try {
    & $cli build designs/counter_artix7 --seeds 1 --rebuild
} finally {
    Remove-Item Env:FPGAFLOW_OPENXC7_ASSEMBLER
}
```

Open `pack.log` in the build directory. Check the two match messages for frames and bitstreams, then check the device ID and image readback. Comparison stops if the native implementation cannot handle an input, the frame words differ, or the images differ in anything except the timestamp and the two CRC packets. The reference packer writes no CRC, so LogicRook checks those two values itself. Set `FPGAFLOW_OPENXC7_ASSEMBLER` to `reference` to use the Python converter and external image packer for a separate build. Use `--rebuild` when comparing tools so the build starts from RTL.

**Check a 7-series ground connection.** Some Zynq-7000 designs route a constant through an `INT_L_X62Y<number>` tile. The native converter checks whether the installed database would add any bits for that connection. If it would, LogicRook uses the reference assembler in automatic mode. A line beginning `Using the reference assembler` in `pack.log` explains the extra build time. [See the SHA-512 assembly comparison](../../results/series7/enables/fast/README.md#zynq-7000-assembly).

Use one literal port per statement. You can set `PACKAGE_PIN` or `LOC`, `IOSTANDARD` and the I/O properties below, separately or together in a `-dict`. Use one primary `create_clock` with a 50% duty cycle. It rejects unsupported commands, conflicts and incomplete assignments. Tcl programs, generated clocks and timing exceptions need a different flow.

```tcl
set_property -dict {PACKAGE_PIN W5 IOSTANDARD LVCMOS33} [get_ports {clk}]
set_property PACKAGE_PIN U16 [get_ports {led[0]}]
set_property IOSTANDARD LVCMOS33 [get_ports {led[0]}]
create_clock -period 10 [get_ports {clk}]
```

**Electrical settings in XDC.** Use the board documentation to choose the standard and settings for each pin. Edit the XDC tab and save. Moving the pin in Pin Planner preserves these options. After building, open `pins.xdc` in the build directory to see the normalized assignments.

| Property | Values accepted for single-ended I/O |
|---|---|
| `DRIVE` | Output or bidirectional port only. On high-range pins, use 4, 8 or 12 mA for LVCMOS12. LVCMOS15, LVCMOS18, LVCMOS25, LVCMOS33 and LVTTL also accept 16. Only LVCMOS18 and LVTTL also accept 24. On high-performance pins, use 2, 4, 6 or 8 mA for LVCMOS12. LVCMOS15 and LVCMOS18 also accept 12 and 16. |
| `SLEW` | `SLOW` or `FAST` on an output or bidirectional port. |
| `PULLTYPE` | `NONE`, `PULLUP`, `PULLDOWN` or `KEEPER`. The reader translates `PULLUP true`, `PULLDOWN true` and `KEEPER true` to the corresponding `PULLTYPE`. Use `PULLTYPE NONE` to disable a pull. |

For example, `set_property -dict {DRIVE 4 SLEW SLOW} [get_ports {led[0]}]` sets two properties on one output. The number after `DRIVE` is in mA. Use these properties with the LVCMOS and LVTTL standards in the table. Check external loads independently. Converting XDC to a different constraint format omits these settings and issues a warning.

**Bank voltages.** All pins of a bank share one supply. LogicRook stops when two ports of a bank need different voltages, and names both. This covers every output, LVCMOS and LVTTL inputs, and inputs with internal termination (DCI). LVDS, LVDS_25 and TMDS_33 inputs and SSTL and HSTL inputs without DCI accept any supply, as in [AMD UG471](https://docs.amd.com/v/u/en-US/ug471_7Series_SelectIO). The SSTL and HSTL inputs of a bank must agree on one reference voltage. LogicRook does not know the supply of your board, so compare it with the schematic. Trial pins get the LVCMOS standard that fits the ports already placed in the bank.

**Large designs.** Rebuild the optional router with patches 0016 and 0017 for timing on more registered multipliers and [size-dependent Fast build placement](build.md#choose-an-artix-7-objective). The CLI and Studio check the router record before sending the new option. Older binaries continue with the generic placement settings. The timing estimate covers selected data paths. Chip speed grades, control signals and hold margins still need independent checks.

**IP and memory.** In **IP catalog → Library**, you can add `clock_enable`, `sync_level` or `signed_product` (along with the other portable cores) to a Verilog project. Instantiate the generated module in your own top. Use the [storage tests](../../results/artix7/README.md#storage-and-io) for examples of inferred shift registers, distributed memory and synchronous block RAM. The [PicoRV32 test](../../results/artix7/README.md#picorv32) also exercises the register file, firmware memory and dedicated multiplexers. The verifier supports the following single-port block RAM configurations.

| Primitive | Equal read and write width in bits | Example |
|---|---|---|
| [RAMB18E1](https://docs.amd.com/r/en-US/ug953-vivado-7series-libraries/RAMB18E1) | 1, 2, 4, 9, 18 | 1,024 × 18 |
| [RAMB36E1](https://docs.amd.com/r/en-US/ug953-vivado-7series-libraries/RAMB36E1) | 1, 2, 4, 9, 18, 36 | 1,024 × 36 |

Use port A for both reads and writes. READ_FIRST returns the previous word, WRITE_FIRST returns the updated word and NO_CHANGE holds the previous output. Leave port B, the extra output registers and reset inputs inactive. Keep the write enables tied together below the maximum width for the primitive. The RAMB36E1 model requires a standalone block with ECC and cascade disabled. With an initialization file, keep it in the project directory and build the project so the tools receive the data file.

For two-port block RAM, the verifier also supports the single-clock READ_FIRST configurations below. Both ports must use the same clock, with one writer, no extra output registers, resets, ECC or cascade. Keep the default DELAYED_WRITE collision setting. In READ_FIRST mode, a read during a write to the same word returns the previous contents. See [AMD UG473, chapter 1](https://docs.amd.com/api/khub/documents/9gZGbqBxtlKXxBfkBt~lAg/content#page=19).

| Port arrangement | RAMB18E1 | RAMB36E1 |
|---|---|---|
| Port A writes, port B reads, unused widths set to zero | 9 or 18 | 36 |
| Both ports read, only B writes whole words, all four widths equal | 18 | 36 |
| Simple dual-port mode with A reading and B writing, including byte enables | 36 | Unsupported |

**Kintex-7 high-performance pins.** Trial assignment favors ordinary input sites over high-performance single-site boundaries. The native assembler handles direct single-ended RIOB18 pads on the pinned database for the tested LVCMOS18 drive and input tags. Other configurations can require reference assembly. If OpenXC7 reports an invalid configuration word, LogicRook stops before creating an image. Check the I/O bank, package and pin constraints. When synthesis leaves an output bit undefined, the verifier preserves it as unknown only after matching the buffer and port bit. Never depend on that bit having a fixed hardware value.

Designs with bidirectional pads require external stimulus. LogicRook can produce an image for them, but skips the generic simulation check and reports incomplete verification.

**Limitations.** Unknown primitive mappings prevent a complete verification verdict. The timing number is a router estimate. In our counter test, all four speed grades gave the same estimate for each package. Use separate timing validation for a specific speed grade. A successful file comparison cannot certify board operation. Never program images made with trial pins. Studio disables programming for this experimental family. See [coverage and measurements](../../results/artix7/README.md) for the tested combinations.

## Spartan-7, Kintex-7 and Zynq-7000
<!-- topics: xilinx devices pins cli -->

After [installing OpenXC7](#artix-7-with-openxc7), select **Spartan-7**, **Kintex-7** or **Zynq-7000 PL** in **Target device**. Choose the model, package and order code. Check the full code against the marking on your part. A package can support fewer grades than another package on the same die. Hover over a device to inspect its banks. The CLI also lists the pins that need the optional full I/O databases.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
& $cli devices --family Spartan-7 --long
& $cli devices --device XC7S50 --pins CSGA324
& $cli devices --device XC7K325T --pins FFG900
& $cli devices --device XC7Z020 --pins CLG400
```

**Try a build without a board.** Use the Verilog file alone so the Basys 3 board assignments in its project directory stay out of the build. Each command writes to a separate folder. The automatic pins are for testing only.

```powershell
$hdl = "designs/counter_artix7/counter.v"
& $cli build $hdl --device xc7s50csga324-1 --top counter --freq 100 --auto-pins --seeds 1 -o trial-spartan
& $cli build $hdl --device xc7k325tffg900-2 --top counter --freq 100 --auto-pins --seeds 1 -o trial-kintex
& $cli build $hdl --device xc7z020clg400-1 --top counter --freq 100 --auto-pins --seeds 1 -o trial-zynq
```

Open `flow.json` and compare `part`, `device`, `package`, `check` and `formal` with your selections. Inspect `pins.xdc`, `route.report.json` and `design.bit`. To build with real constraints, replace `--auto-pins` with the path to your reviewed XDC file. Specify the actual I/O standard of every port. LogicRook rejects standards above 1.8 V on high-performance banks. Zynq builds target the programmable logic only. They cannot configure or boot the processing system.

XC7Z012S, XC7Z014S and the additional XC7K325T package and grade combinations require the latest LogicRook router. Use the first command below to build it. Zynq support covers programmable logic. Processing-system boot, MIO and dedicated DDR pins require a separate workflow.

**Install the optional 7-series databases.** Use the [router build environment](#artix-7-with-openxc7), including Python 3.12 or newer, Git, a C++17 compiler and Boost.Program_options. Run the router builder first if the installed router predates these families. The database generator fetches pinned open sources and builds locally. Allow several GB of free memory for the Kintex graph. The optional `--die xc7s15` builds only the smaller graph. Use an empty destination for a new installation.

```powershell
python scripts/build_artix7_router.py --jobs 4
python scripts/build_series7_databases.py
python scripts/build_series7_databases.py --kintex-layouts
python scripts/build_series7_databases.py --extended-pins
```

Run the router builder once. Choose the database commands for your devices.

| Database command option | Native toolchain folder | What it enables |
|---|---|---|
| No option | `xc7-extra` | XC7S6, XC7S15, XC7K420T and XC7K480T |
| `--kintex-layouts` | `xc7-kintex` | XC7K355T and XC7K410T in ten packages. The derived layouts have [additional validation limits](../../results/series7/README.md#derived-kintex-layouts). |
| `--extended-pins` | `xc7-pins` | Full user I/O on XC7S75 and XC7S100, plus bank 9 on XC7Z035 and XC7Z045 in FFG900 and FFV900 |

Use the default router selection or set `FPGAFLOW_OPENXC7_ROUTER` to `optimized`.
The reference router keeps its original pin subset. To inspect a 410T package
and try a build offline, run the following after installing the Kintex layouts.

```powershell
& $cli devices --device XC7K410T --pins FFG900
& $cli build $hdl --device xc7k410tffg900-3 --top counter --freq 100 --auto-pins --seeds 1 -o trial-410t
```

The router goes into `xc7-router` below the native toolchain. To upgrade an existing router, close builds and move the old `xc7-router` folder to a backup location before running the builder. Keep the backup until you have checked the new router. Existing OpenXC7 data stays intact. The [test record](../../results/series7/README.md) lists all 23 tested models and their package restrictions. The displayed clock frequency is a timing estimate.

## Gowin with OSS CAD Suite
<!-- topics: gowin devices pins cli -->

Install [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases) separately. Use a distribution with `nextpnr-himbaechel`, `gowin_pack` and matching Apicula databases. The [Gowin test record](../../results/gowin/README.md) identifies the tested versions. LogicRook uses its own Yosys for synthesis. Set `FPGAFLOW_GOWIN` to the suite root before launching Studio or the CLI. Alternatively save that absolute path as one line in `gowin.path` in your native toolchain folder.

```powershell
$env:FPGAFLOW_GOWIN = (Resolve-Path .\oss-cad-suite).Path
$cli = ".\gui\target\release\fpgaflow.exe"
& $cli doctor
& $cli devices --family Gowin --long
& $cli devices --device GW1NR-9C
& $cli devices --device GW1NR-9C --pins QFN88P
```

In **Target device**, choose **Gowin**, select **GW1NR-9C**, choose **QFN88P** and select the exact order code. The prefix before the colon identifies the silicon revision. The same printed code sometimes occurs on more than one revision. LogicRook requires an explicit revision in that case. The pin listing shows the site, bank, alternate functions and which pads are excluded for configuration.

**Check a printed part number.** Paste `GW1NZ-ZV1FN32I2` into **Target device**. The result identifies QFN32 and I2. Choose **Copy pin list** to paste the package table into a spreadsheet. The **Untimed build** warning means **Use device** will select this exact grade for [a build without timing](#gowin-builds-without-timing). **Change** returns to manual selection. For a code shared by multiple revisions, select the correct model row or search for the complete identifier such as `GW1NR-9C:GW1NR-LV9QN88PC6/I5`. Check the silicon revision against the board documentation.

To check the same part offline, run the first command for the exact order code and the second for a tab-separated pin list. The timing warning appears on the error stream so the pin table can be saved separately.

```powershell
& $cli devices --device GW1NZ-ZV1FN32I2
& $cli devices --device GW1NZ-ZV1FN32I2 --pins
```

```powershell
& $cli build designs/counter_artix7/counter.v --top counter --device "GW1NR-9C:GW1NR-LV9QN88PC6/I5" --freq 100 --seeds 1 --auto-pins -o trial-gowin
Get-Content trial-gowin/pins.cst
Get-Content trial-gowin/flow.json
```

Inspect `design.fs`, `pins.cst`, `route.report.json` and the check logs. The .fs file contains the device configuration. For resource counts, use the final report or the Studio summary. The earlier text log can include LUTs that were later folded into arithmetic cells and omit pass-through LUTs added during placement. A passing simulation and proof check the routed logic. They do not verify electrical connections or decode the packed image. Do not program trial images. The 16-ball GW1NZ package needs a smaller design such as `tests/nextpnr/gowin_small.v`.

**Check the clock route** in `best.log`. A clock-capable pin can still require ordinary fabric wiring. For trial builds, LogicRook prefers pins that previously routed on global resources. It keeps explicit pin assignments. A **Hold violation** means data can reach a register too soon, even if the displayed maximum frequency exceeds the target. Open **Timing** and inspect the affected paths in `best.log`. Lowering the requested clock rate alone does not correct a hold violation.

**Use the pin planner** to assign each port to the pin on your schematic. In the editor, a single-ended assignment looks like this illustrative pair. Replace both the pin number and the voltage standard as appropriate for the board.

```text
IO_LOC "clk" 10;
IO_PORT "clk" IO_TYPE=LVCMOS33;
```

Save the file as `pins.cst`, set the target clock in **Build settings** and supply the file in place of `--auto-pins`. The supported CST subset accepts one location and a single-ended LVCMOS type per port. Unknown properties, conflicting settings and shared pins cause a diagnostic. The Studio programmer is disabled for these experimental targets.

**Build for a standalone A grade** such as GW1N-LV9QN60A4 with the optional LogicRook router. Use the same C++ build environment as the [7-series router](#artix-7-with-openxc7). The builder needs no OpenXC7 installation. The router reads the selected grade from the suite database. Check the grade in `best.log`. Ordinary C/I pairs and supported ES parts use the suite router unless the target requires an optional graph.

```powershell
python scripts/build_gowin_router.py --jobs 4
& $cli doctor
& $cli build designs/counter_artix7/counter.v --top counter --device "GW1N-9C:GW1N-LV9QN60A4" --freq 100 --seeds 1 --auto-pins -o trial-a4
Select-String "Selected Gowin speed grade" trial-a4/best.log
```

**Install the optional Gowin area router** for [Minimum area and Fast build](build.md#choose-a-gowin-objective). Use the same build environment as for A grades. This installs a separate executable in `gowin-area`. It includes the exact speed parser and leaves normal builds unchanged.

```powershell
python scripts/build_gowin_router.py --area --jobs 4
& $cli doctor
```

**Upgrade the routers.** Move any existing `gowin-area` and `gowin-router` directories to a backup location outside the toolchain. Run the corresponding build commands above. In each new `build.json`, look for `0006-index-global-routes.patch`. This change speeds up searches for routing wires and keeps the same route order. The largest measured gains were on [Minimum area accumulators](../../results/gowin/README.md#gowin-router-comparison).

**Accelerate packing** with a local installation of the native MessagePack, NumPy and CRC extensions. The builder verifies the suite's Apicula source and data, then installs pinned dependencies into the toolchain's `gowin-pack` directory. Use Python 3.13 with pip and a matching suite. The selected interpreter must remain installed. Use `--wheelhouse PATH` for an offline installation from downloaded wheels.

```powershell
python scripts/build_gowin_packer.py --suite $env:FPGAFLOW_GOWIN
```

`FPGAFLOW_GOWIN_PACKER=reference` uses the suite directly. On Windows, when the suite path contains spaces, LogicRook runs the stock script with the suite’s own Python if both are available. This avoids a launcher failure that can leave the image missing. The default `auto` selects the accelerated installation when available. Use `optimized` to require it.

New installations precompile Apicula and verify the source and compiled
file hashes. To upgrade an existing installation, move its `gowin-pack`
directory outside the toolchain, then run the same command again. Older
installations still work without the precompiled modules.

The accelerated packer loads the selected database during synthesis, then
writes ordinary uncompressed frames in batches after routing. Compression
and special sections such as GW5A block RAM initialization use Apicula's
original writer. Look for `uncompressed frames in batches` in `pack.log`
to confirm which writer ran. The [packing benchmark](../../results/gowin/README.md#gowin-packing-speed)
includes starting a fresh process for every build.

### Gowin builds without timing

All 460 listed revision-specific targets can now produce an experimental bitstream. Nine have no verified delay table. The updated LogicRook router uses the exact package for all nine. It leaves Fmax unset and can compare hypothetical models after routing.

| Model | Order codes | Packages |
|---|---|---|
| GW1NZ-1 | `GW1NZ-ZV1CS16`, `GW1NZ-ZV1FN32`, `GW1NZ-ZV1FN32F` and `GW1NZ-ZV1QN48`, each ending in `I2` or `I3` | WLCSP16, QFN32, QFN32F, QFN48 |
| GW2A-18 | `GW2A-LV18PG256EES` | PBGA256E |

1. Install the [LogicRook Gowin router](#gowin-with-oss-cad-suite) for **Performance**, or its `--area` version for **Minimum area** and **Fast build**. Look for **untimed builds available** in `fpgaflow doctor`. To upgrade, move the older `gowin-router` or `gowin-area` directory aside before rebuilding that router.
2. In **Target device**, paste the full order code. Confirm the package and **Untimed build** warning. Choose **Use device**. A package selection alone defaults to an available timed grade.
3. Build with a small single-clock design. Keep simulation and formal checks enabled. The CLI equivalent below uses trial pins. Never program this image.

```powershell
& $cli build designs/counter_artix7/counter.v --top counter --device "GW1NZ-1:GW1NZ-ZV1FN32I2" --seeds 1 --auto-pins -o trial-i2
$LASTEXITCODE
$report = Get-Content trial-i2/flow.json -Raw | ConvertFrom-Json
$report.timing
$report.check.state
$report.formal.state
$report.notes | Select-String 'frame CRCs'
```

The file check runs with either packer, including when you skip simulation and formal checks. For this example, look for a matching GW1NZ-1 device ID, 274 frame CRCs and the configuration checksum. A bad frame, an incomplete file or a different die stops the build. Devices that share a die can also share a device ID. Confirm the package and pins separately.

A successful trial writes `design.fs` and reports **Not fully verified** with [exit code 3](cli.md#interpret-build-exit-codes). Expect both checks to pass, timing state `not run` and Fmax `null`. Only the optional model comparison uses the frequency setting. Logic equivalence cannot tell you what clock the physical device will tolerate. See the [test results and limits](../../results/gowin/README.md#untimed-order-codes) and [how to decode the saved images](../../results/gowin/README.md#decode-the-saved-configurations).

### Compare timing models on an untimed route

Build one of the nine parts above with a current LogicRook Gowin router.
In Studio, open the build report and find **Timing models on this route** under **Verification**.
The CLI prints the same four rows below the summary. For automation, read
`unverified_gowin_models` in `flow.json`. Older routers and designs without a
single clock and an internal timing path can omit the comparison.

Each row holds placement and routing fixed and tries one hypothetical delay table.
**Model MHz** is the resulting frequency estimate under that assumption.
**Path ns** measures the critical path. **Cells ns** includes register launch,
logic and setup delays. **Routing ns** measures the interconnect. Clock skew
can affect the total. A different model can make a different path critical.

With a current router, use **Try a clock** above the model table. Drag
the frequency or type a value. **Reset to build target** restores the
original comparison. This control only changes the report. The project,
placement, seed choice and bitstream stay the same. The CLI uses the
build's `--freq` for this comparison.

* **Setup ns** is the smallest modeled margin before the capture edge.
  A negative value means a path needs more time. If a design uses both
  clock edges, the calculation allows half a period for opposite edges,
  assuming 50% duty cycle.
* **Hold ns** is the smallest modeled margin after the same clock edge
  between registers. A negative value suggests data may change too soon.
  Slowing the clock does not fix a same-edge hold problem. Expand the
  table's path to find the affected register pin. A dash means there was
  no applicable check. Neither column covers external I/O timing.

For example, on the [four-pin probe](../../results/gowin/timing_probe_margins.csv)
for `GW1NZ-ZV1CS16I2`, table 10 needs 58.429 ns for the longest full-cycle
path. At 50 MHz each cycle lasts 20 ns, leaving −38.429 ns of setup slack.
Try 15 MHz and the same model leaves +8.238 ns. The modeled hold slack
stays at +5.920 ns. These figures describe one assumed model only.

For automation, look under each model's optional `checks` object. With
a period of `1000 / MHz` ns, subtract `full_cycle_ns` from the period
and `half_cycle_ns` from half the period. Use the smaller result among
the available checks. The optional `hold_slack_ns` and `hold_endpoint`
fields describe the same-edge check. Older routers omit `checks`.

With a current router, expand a **Table** below the four rows to see its
critical path. Each step lists the source and destination pins, delay and
running total. A routing step also names the net. Select a name to copy
it for a search in `post_pnr.json`. A cell name can differ from its name
in the original RTL after synthesis. Start with the longest step, then
check whether the same connection dominates under the other tables.

The CLI prints the longest step per table. For every step, read
`critical_path.clock` and `critical_path.steps` in the corresponding
`unverified_gowin_models` row of `flow.json`. The steps are in path order.
The field is optional so older four-row reports still open. For example,
to inspect the first table from a build exported to `out`, run

```powershell
$flow = Get-Content -Raw out/flow.json | ConvertFrom-Json
$flow.unverified_gowin_models[0].critical_path.steps | Format-Table kind, delay_ns, from, to, net -Wrap
```

On the [four-pin probe](../../results/gowin/timing_probe_paths.csv) for
`GW1NZ-ZV1CS16I2`, all four tables identify `mix[9]` as the longest step.
The estimates for this one connection range from 28.97 to 47.70 ns.
This is a reason to investigate the routing. It gives no guarantee about
the physical part.

The **Hypothesis** column marks the delay tables worth checking against an
independent report for the exact part. In `flow.json` the optional
`hypothesis` field appears only on those rows. A blank entry is a comparison
with no proposed match. Older reports have no labels.

| Order code | Hypothesis | What is still missing |
| --- | --- | --- |
| GW1NZ ZV ending in I2 | Table 10 at typical conditions | A slow-corner model for worst-case timing |
| GW1NZ ZV ending in I3 | Table 8 at the slow corner and 11 at typical conditions | Confirmation that the exact part uses those delays and scale factors |
| GW2A-LV18PG256EES | Possible reuse of C7/I6 | Evidence that the engineering sample uses the same timing model |

These [hypotheses](../../results/gowin/README.md#compare-an-exact-part-timing-report)
come from speed numbers and the record layout. They do not change placement,
routing, the bitstream or the timing verdict.

For example, the Minimum area counter on `GW1NZ-ZV1FN32I2` gives 24.33 MHz
with table 8 and 42.78 MHz with table 11. Neither number is a clock rating
for the part. The four numbers do not bound the actual frequency.
LogicRook ignores them when selecting seeds and checking timing.
To investigate a grade without hardware, see the
[exact-part report comparison](../../results/gowin/README.md#compare-an-exact-part-timing-report).
It checks cell delays and short data connections separately. The
[four-pin test](../../results/gowin/README.md#prepare-a-timing-probe-without-hardware)
prepares Verilog, pin and clock files for all nine codes plus two known grades.
Run this from the repository root with a new output folder.

```powershell
python tests/nextpnr/check_gowin_timing_probe.py --work timing-inputs
```

Each folder also contains a `reference.tcl` for that exact part.
You can [check saved reports or run a separate local reference tool](../../results/gowin/README.md#collect-independent-reports-for-the-eleven-probes)
without a board. The resulting `reference.csv` shows missing reports,
control mismatches and hypotheses for further investigation.

For a second example with your own CST, follow the [four-pin serial CRC test](../../results/gowin/README.md#repeat-the-serial-crc-test-with-explicit-pins). It includes a pin table for all nine parts and shows how to inspect two routing seeds.

### GW1N-1P5C digital logic

Use the LogicRook Gowin router and accelerated packer installed above.
The additional builder uses the same Git, C++ and Boost environment
as the [7-series database builder](#spartan-7-kintex-7-and-zynq-7000).
It reads the pinned source hashes in the packer installation and
generates a `gowin-1p5` folder in the native toolchain. The source
database uses the die name `GW1N-2`. Select **GW1N-1P5C** in Studio
and use the exact order code printed on the package.

**Upgrade existing installations.** The original graph could route a
constant through a wire that changes with nearby logic. This can break
counters even when simulation passes. See [Apicula issue 607](https://github.com/YosysHQ/apicula/issues/607).
Move the old `gowin-1p5` directory outside the toolchain before running
the builder. Use the updated CLI and Studio. Rebuild any earlier images
from HDL. Do not reuse previous routes or images.

```powershell
python scripts/build_gowin_databases.py --die GW1N-2
& $cli devices --device GW1N-1P5C --pins QFN48X
& $cli build designs/counter_artix7/counter.v --top counter --device "GW1N-1P5C:GW1N-LV1P5QN48XC6/I5" --freq 100 --seeds 1 --auto-pins -o trial-1p5
Get-Content trial-1p5/pack.log
Select-String "dedicated routing" trial-1p5/best.log
```

Keep the packer on `auto` or `optimized`. The reference launcher lacks
this die. Check `pack.log` for the Q6/Q7 constant route check and
the readback message for the device ID
and 566,656 configuration bits. This path supports basic digital logic
with ordinary input and output pads. PLLs, DSP blocks, RAM, special I/O
and compression are excluded. All [eleven trial parts](../../results/gowin/README.md#gw1n-1p5c)
used fabric wiring for the clock. Treat the reported frequency as an
estimate and keep these trials offline.

**GW5AT-60B UBGA225 trial clocks.** On this separate device LogicRook
prefers K3 when assigning trial pins to the primary clock. This path
uses short local wires before the clock spines. A build note identifies
networks that use both. Check `post_pnr.json` alongside `best.log`.
The [clock route checks](../../results/gowin/README.md#clock-route-checks)
also found mixed paths on GW5AST-138C and other GW5AT-60B packages.
An explicit CST assignment takes precedence. Use the board schematic
for physical wiring and never program trial assignments.

### GW1N and GW2A multiplier timing

For a design that uses MULT9X9 or MULT18X18, install the accelerated
packer and the LogicRook router for your chosen objective. Install the
database that matches the **die**. For example, use these commands for
a GW1N-9C filter with **Minimum area**. Use a fresh destination if you
already installed an older router.

```powershell
python scripts/build_gowin_router.py --area
python scripts/build_gowin_databases.py --die GW1N-9C
```

The other database names are `GW1N-4`, `GW1N-9`, `GW1NS-4`, `GW2A-18`
and `GW2A-18C`. GW1NSR-4C uses GW1NS-4. GW1NR and GW2AR use their
corresponding GW1N and GW2A dies. For **Performance**, build the
router without `--area`. All three modes use the same database. No changes
are needed for a design that uses only logic.

In **Minimum area** and **Fast build**, LogicRook can move a bank of
output registers into a MULT9X9 or MULT18X18. To enable the smaller
multiplier on an older installation, rerun the router command above
with `--area` to include patch 0015. Patch 0009 alone supports MULT18X18.

Every used product bit must feed a single register on the same clock
with no enable. The whole bank can use one synchronous reset or omit
reset entirely. A second consumer, a preserved register or mixed reset
controls keep the bank in fabric. Check the build notes for the number
moved and the **DFF** count for the remaining fabric registers.
LogicRook keeps the original `synth.json` for verification. It sends
`route_input.json` to the router when it moves registers.

These are experimental timing estimates. LogicRook adds an allowance
for multiplication before the internal register. The
[measured tradeoff and timing assumptions](../../results/gowin/README.md#gw1n-and-gw2a-multiplier-paths)
explain why a smaller design can have a lower estimated clock.
Without matching delay data, a design with these multipliers can still
produce an image, but the main clock estimate remains blank. The
GW2A-18 ES part uses the database for diagnostic comparisons only.
It still has no verified speed grade.

### GW5A-25A multiplier timing

For this die, install the accelerated packer and the LogicRook router for
your chosen objective. Use the same Git, C++ and Boost tools as for the
GW1N-1P5C builder. Run the following command once from the project root.

```powershell
python scripts/build_gowin_databases.py --die GW5A-25A
```

The builder creates `gowin-25a` in the native toolchain. It leaves the
suite database in place. When LogicRook maps an eligible multiplication
to a MULTALU27X18, check the build notes for **Apicula combinational
multiplier delays**. All three Gowin objectives can use these delays
with their respective routers. Try the
[filter tutorial](build.md#try-a-gw5a-25a-filter) to check the installation.

Without the extra database and matching router, Performance leaves the
products to regular synthesis. Minimum area and Fast build can still map
products with the area router and the stock database. If you see **Fmax unavailable**,
the stock graph omits multiplier delays. LogicRook leaves the clock
estimate blank and reports **Not fully verified** even if simulation
and formal checks pass. Install the database, then rebuild.
Rebuild older `gowin-25a` databases after updating LogicRook. The corrected
model includes the output ALU for both multiplier inputs. The graph
identifier changes with the patch. Only standalone unregistered products
have timing estimates, and board measurements remain outstanding.
For the [optional output register experiment](build.md#try-gw5a-output-registers-without-timing),
also rebuild the router with `python scripts/build_gowin_router.py --area`.

## Artix-7 mapping
<!-- topics: artix objectives build reports cli -->

LogicRook looks for carry cells whose input functions can share a LUT. For wide XOR networks such as a parallel CRC, it also searches for terms used by several outputs. The build log gives counts for each change. A smaller logical network can still use more physical sites or route more slowly, so compare the final placement and timing on your design.

**Counters and comparisons.** A long binary counter can advance in groups of five bits. Each upper group gets a clock enable when all the lower bits are one. Two enables that read the same group signals can use a single dual-output LUT. Both outputs read their inputs directly, preserving the number of logic levels. The existing flip-flops, reset behavior and clock latency stay the same. The mapper can also replace a carry chain used only for a comparison with a smaller LUT network. The build log reports how many counters and comparisons changed.

The usual mapping considers eligible counters from 28 through 256 bits. **Minimum area** also tries 16 through 27 bits in the extra placement. Short chains can run faster on dedicated carry hardware. For example, the [16-bit test](../../results/series7/profiles/README.md#what-changed) chose 11 sites at a 100 MHz target and kept 16 sites at 450 MHz.

**Fast build** tries compatible LUT pairs during its only mapping. Its log reports additional LUT pairs. **Minimum area** can add a **+ dual LUTs** row to the report. LogicRook tries to place two functions that share at most five distinct inputs at one physical site. The regular pairing pass groups functions at the same logic depth. The optimized router can also place their destination registers beside the two outputs if each has a single data load and the register controls are compatible.

On dense XOR networks there can be a row labeled **Standard + shared XOR + dual LUTs**. LogicRook starts from the original synthesis result and looks for groups of inputs used together. It tests combinations of these groups, verifies each output equation and then tries pairing the narrower functions. Two functions feeding only separate register data pins can pair across different logic depths. Both placements compete under the same [timing and area rules](build.md#choose-an-artix-7-objective). Inspect the clock estimate as well as the site count.

**Shared clock enables.** In Minimum area, LogicRook checks for groups of at least eight registers that use the same clock, reset or preset, flip-flop type and hold condition. For example, each register might select one of two data inputs or keep its previous value. A shared two-input LUT can drive the built-in clock enables. Each register then needs only a three-input LUT to choose its data. Two such functions can share a physical site.

LogicRook checks all 32 input combinations for each original five-input LUT, including both possible values of the register. It skips protected cells, observed intermediate data signals and registers that already use an enable. This keeps the original clock and register latency. The separate placement competes with the ordinary pair placement under the same [timing and area rules](build.md#choose-an-artix-7-objective). The other objectives keep their existing placements.

For the filter example, `FPGAFLOW_OPENXC7_PRODUCT_PAIRS=off` disables just the DSP rewrite. The broader `FPGAFLOW_OPENXC7_MAPPING=reference` setting also disables that rewrite. Both switches affect build reuse.

To isolate the mapping change, keep the target, seed count, router and XDC fixed. This example uses the benchmark CRC constraints. They are for software comparisons only.

```powershell
$inputs = @("designs/crc8_hx1k/crc8.v", "results/artix7/crc8.xdc", "--top", "crc8",
            "--device", "xc7a35tcpg236-1", "--freq", "50", "--seeds", "1", "--rebuild")
$env:FPGAFLOW_OPENXC7_MAPPING = "reference"
& $cli build @inputs -o .\crc-original
$env:FPGAFLOW_OPENXC7_MAPPING = "auto"
& $cli build @inputs -o .\crc-mapped
Remove-Item Env:FPGAFLOW_OPENXC7_MAPPING
```

Open both `flow.json` files. Compare `LUT_SITES`, the timing estimate and the verification verdict. The `placement_input` field identifies the file used for placement. When LogicRook rewrites the logic, it saves that file as `route_input.json`. The original `synth.json` remains the independent synthesis reference for the formal check. If no rewrite applies, the router reads `synth.json` directly. The default is `auto`. Restart Studio after changing the variable in its launch environment.

Next, [build the FIR filter](first-build.md).
