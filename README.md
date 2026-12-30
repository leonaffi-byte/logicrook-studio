<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="gui/assets/brand/logo-dark.svg">
    <img alt="LogicRook Studio" src="gui/assets/brand/logo-light.svg" width="340">
  </picture>
</h1>

[**logicrook.dev**](https://logicrook.dev/) · [Try the counter online](https://logicrook.dev/#try) · [Watch the lessons](https://logicrook.dev/videos/) · [Read the handbook](https://logicrook.dev/guide/) · [Download the beta](https://github.com/leonaffi-byte/logicrook-studio/releases/tag/v1.0.0-beta.5)

**LogicRook Studio is a one-stop, open-source FPGA development environment for hobbyists and professionals.**

Try your first design on a virtual board, or take an existing project from HDL to a bitstream on Windows, Linux or macOS. Write Verilog, SystemVerilog or VHDL, choose from 100 reusable IP cores, inspect waveforms and trace a timing problem back to the design. The desktop app and the `fpgaflow` command line share a build engine, so you can repeat a build in a script.

We want FPGA design to be easy to learn and fast to iterate. Our goal is state-of-the-art performance for build time, clock frequency and logic use. You can measure all three on your own designs.

[Get started](docs/guide/first-build.md) · [Install](docs/install.md) · [Compare FPGA tools](docs/comparison.md) · [Boards](results/boards/README.md) · [IP library](results/ip/README.md) · [Contribute](CONTRIBUTING.md)

> **1.0.0-beta.5** has been tested in software. Physical board operation and programming have not been validated. Read the [release notes](RELEASE.md) for the limits of each preview.

![Virtual Basys 3 in LogicRook Studio showing switches, LEDs and a seven-segment display](docs/guide/images/virtual-board.png)

## How LogicRook fits into the FPGA toolchain

LogicRook brings the work of the Yosys, nextpnr, device database and simulator communities into one workspace. You can start with a switch and an LED on one of 88 virtual panels, then compare timing and area across builds of the same project. For designs that depend on vendor IP or on-chip debugging, the manufacturer's tools are often the best place to finish.

In our [December 14 ECP5 benchmark](results/external-ecp5-2026-12-14/README.md), LogicRook used **34.1% less build time** than the stock OSS CAD Suite flow across four designs (271.5 vs 411.7 seconds, summed medians). Both flows met the clock target on three designs. [Compare workflows, results and trade-offs](docs/comparison.md) for open-source tools and vendor suites including Vivado, Quartus Prime, Radiant, Diamond and GOWIN EDA.

## Try it without hardware

You can skip the build. Download the archive for your platform from the [release page](https://github.com/leonaffi-byte/logicrook-studio/releases/tag/v1.0.0-beta.5), extract it and start Studio. The archives include the synthesis and routing tools. See [Install](#install) for the two forms and each platform. To build from source, install stable Rust and the [desktop build dependencies](docs/install.md). For the virtual board, install Icarus Verilog and make sure both `iverilog` and `vvp` are on PATH. Add GHDL to run VHDL panels. From a terminal run the following commands.

```sh
git clone https://github.com/leonaffi-byte/logicrook-studio.git
cd logicrook-studio
cargo run --locked --manifest-path gui/Cargo.toml --bin fpgaflow-studio
```

The desktop executable is `fpgaflow-studio`. LogicRook keeps the original CLI, project format, settings paths and `FPGAFLOW_*` environment variables for compatibility. Studio checks for a full toolchain at startup. You can use the virtual board with just the simulators even if the synthesis tools are missing.

1. Launch Studio and open **Virtual FPGA**. Choose **Digilent Basys 3**.
2. Click **Step +1**. The first LED lights and the rightmost display shows 1. Change S15 to flip the high bit.
3. Select **Run** at 10 cycles per second. Hold U to pause the counter or press C to clear it. [Try your own design](docs/guide/simulation.md#connect-a-custom-design).

No FPGA, board cable or chip database is needed for this exercise. For synthesis and routing, follow the [native toolchain instructions](docs/install.md).

| Explore | What you can do |
|---|---|
| [Virtual boards](results/boards/README.md) | Explore 87 named panels and a generic FPGA. All 50 board lines in the survey can be simulated. Seventeen are simulation-only. |
| [Portable IP](results/ip/README.md) | Browse 100 editable cores, export HDL and compare the measured cost of pipelining. |
| [Block diagram](docs/guide/design.md#wire-a-block-diagram) | Connect IP, check port widths and export a single-clock Verilog design. |
| [Live logic analyzer](docs/guide/simulation.md#look-inside-a-running-design) | Pick internal signals of an iCE40 or ECP5 design and capture them on the virtual board, or make a debug build for a real one. Physical operation is unverified. |
| [Analyzer starter](results/scope/README.md#starter-project) | Add eight probes and a trigger in source form, or open the included simulated UART recording. |
| [System builder](docs/guide/system.md) | Build a small RISC-V computer with your own Verilog blocks on the HX8K Breakout or ULX3S. Write the program in C and reload it without a new FPGA build. Physical operation is unverified. |
| [Processor examples](results/firmware/README.md) | Run PicoRV32 with C firmware or try the Zynq register interface in emulation. |

The [implementation roadmap](docs/roadmap.md) links features to source files and test evidence. The [maintenance map](docs/guide/map.md) lists which guide sections and screenshots need updating after changes. Open `Guide.html` inside a bundle or `docs/guide/index.html` in a checkout for offline search.

## Optional native toolchains

These previews have separate installers and device-specific limits. Check your exact part and package first.

- [AMD/Xilinx 7-series](docs/guide/setup.md#artix-7-with-openxc7) covers Artix-7, Spartan-7, Kintex-7 and Zynq-7000 programmable logic. All eight standard Artix-7 models have software builds. Four require the [additional router](scripts/build_artix7_router.py). See [package coverage](results/series7/README.md) and [router results](results/series7/router/README.md).
- [Gowin](docs/guide/setup.md#gowin-with-oss-cad-suite) can run with local LogicRook routing graphs and Apicula after setup. Check [part coverage](results/gowin/README.md).
- [GateMate A1 and A2](results/gatemate/README.md) and [417 Cyclone V order codes, including five board presets](results/cyclonev/README.md) have separate routed simulation and equivalence records. Cyclone V requires the pin-state exporter.

## Additional builds with open tools

Use **Synthesis and bitstreams → Open bitstream tools** or run `fpgaflow devices --status native --long` to list exact parts for `build --native`. [Setup, examples and test limits](results/native/README.md) cover 4,846 targets across 533 models, plus the existing EOS-S3 route. These include Lattice ispMACH 4000, Xilinx XC9500, XC9500XL, XC9500XV and XPLA3, fixed-output PAL16 and PAL20, AMD PALCE, Lattice GAL, Microchip ATF including ATF15xx, Altera MAX including MAX II and MAX V, Cyclone IV E, Cyclone 10 LP, CoolRunner-II, GreenPAK4, Certus-NX, iCE65, small PAL, PEEL and FPLA parts, the XC2000 to XC5200 series, every Spartan family up to Spartan-6 and Virtex to Virtex-7. These routes require open tools and produce **Unverified** images. GateMate A2 uses the regular build command. No hardware was tested.

## Synthesis for additional families

Choose **Synthesis and bitstreams…** in Studio’s project menu. The [synthesis catalog](results/synthesis/README.md) adds 416 targets across 51 family labels. For example, run `fpgaflow synth tests/nextpnr/serial_crc.v --top serial_crc --device XC6SLX9 -o mapped-crc` for a Spartan-6 netlist.

Run `fpgaflow devices --status external` to find 409 targets with [optional bitstream drivers](results/bitstreams/README.md). Actual software builds cover [71 Intel order codes](results/quartus/README.md) across 57 models and [QuickLogic EOS-S3](results/quicklogic/README.md). The other nine drivers are experimental and have only offline tests. Supply your own toolchain, licensed where required, and trusted constraints. Studio and the native CLI label every external image **Unverified**.

## Bundled Lattice targets


| Family | Devices | Build, check, formal, timer | Details |
|---|---|---|---|
| iCE40 | every part and package (LP, HX, LM, iCE5LP, UP, UL; 101 device and package pairs) | yes; LM timing from open data, not checked against a vendor timer | [`results/ice40-parts.md`](results/ice40-parts.md), [`results/ice40-hardip.md`](results/ice40-hardip.md) |
| ECP5 | all 10 dies, 95 die, package and grade combinations | yes | [`results/ecp5-coverage.md`](results/ecp5-coverage.md) |
| MachXO2, MachXO3L/LF, MachXO3D | all 13 dies | yes | [`results/machxo-coverage.md`](results/machxo-coverage.md) |
| CrossLink-NX, Certus-NX | LIFCL-17, LIFCL-40, LFD2NX-40 | yes | [`results/nexus-coverage.md`](results/nexus-coverage.md) |
| Other Lattice families | MachXO, XP2, ECP2/3, MachXO4/5, CertusPro-NX, Avant, ... | refused: no open bitstream database | [`docs/families.md`](docs/families.md) |

Run `fpgaflow devices` for the combined catalog or `fpgaflow devices --device LCMXO3L-640E-6MG121I` for an exact part. See the [Lattice order codes and validation results](results/lattice-parts/README.md) and [family limits](docs/families.md).

## Install

Use the archives and `SHA256SUMS.txt` from the same GitHub release when available. Each platform archive bundles the
toolchain (Yosys, nextpnr, the bitstream packers, Icarus Verilog where available), the LogicRook Studio application and the
`fpgaflow` command. Each comes in two forms:

- `fpgaflow-studio-<version>-<platform>`: the app and tools without the chip databases. Install the database of each
  family you use (iCE40, ECP5, MachXO2/3/3D, Nexus) in *Settings > Chip databases*, from the prompt the first build for a
  family shows, or with `fpgaflow db install ice40`. Each is downloaded once from the same release, checked against its
  SHA-256, and works offline from then on.
- `fpgaflow-studio-<version>-<platform>-full`: the same with every family's chip database, for offline installs.

The database packs (`fpgaflow-db-<family>-<version>.tar.gz`) are the same for every OS; without a network, download one
and use *Install from file* or `fpgaflow db install --file <pack>`.

**Windows x64.** Unzip `fpgaflow-studio-<version>-windows-x64.zip` anywhere and run `fpgaflow-studio.exe`, or
`fpgaflow.exe` from a terminal. To build it yourself, run `scripts/build_win64_backend.sh` in an MSYS2 MINGW64 shell, then
`cargo build --locked --release --manifest-path gui/Cargo.toml --bins` ([`docs/install.md`](docs/install.md)).

**Linux x86_64.**

    scripts/install.sh --from-archive fpgaflow-studio-<version>-linux-x86_64.tar.gz

installs into `~/.local/fpgaflow` (checking the archive against `SHA256SUMS.txt` when it lies next to it), links
`fpgaflow` and `fpgaflow-studio` into `~/.local/bin` and adds a desktop entry. `scripts/build_linux_backend.sh --package`
builds the same bundle from source.

**macOS 13 or later (Apple Silicon and Intel).** Open the `.dmg` and drag *LogicRook Studio* to Applications. The
bundled tools need no Homebrew; simulation uses Icarus Verilog (`brew install icarus-verilog`).
`scripts/build_macos_backend.sh --package` builds it from source (needs Homebrew).

**From source, for the `bin/fpgaflow` command (Linux, WSL).** `scripts/install_deps.sh` builds every tool at the
commits the results were measured with, with this project's patches, and writes `scripts/env.local.sh`
(`--dry-run` prints what it would do). Details and prerequisites: [`docs/install.md`](docs/install.md).

Then check the installation:

    fpgaflow doctor                       # exit status 0 when every required tool and at least one chip database is found
    fpgaflow db                           # which families' chip databases are installed

## Quick start

**LogicRook Studio** (`fpgaflow-studio`, or `bin/fpgaflow gui`, or `fpgaflow-gui.bat` in a Windows source tree) is the
desktop application: project and HDL editor, simulation with a waveform viewer, pin planner, IP and PLL wizards, timing
and utilisation reports, a chip view, and device setup. On Lattice targets the **Program** page can invoke external
programmers (`iceprog`, `ecpprog` or `openFPGALoader` on `PATH`) after a confirmation dialog; hardware programming has
not been validated on physical boards and is disabled for experimental families (Xilinx 7-series, Gowin, GateMate and
Cyclone V).

Drop a project folder or `design.cfg` onto the window to open it. To try Studio without an existing project,
choose **Copy & open** beside an example on the Projects screen. Studio creates an editable copy in your projects
folder. Five examples are built in (iCE40, ECP5, MachXO2, Nexus and Artix-7 Basys 3). Running from a source checkout
adds more examples.

Press **Ctrl+K** to find a file or command. Use the arrow keys to select a result, **Enter** to open it and
**Esc** to dismiss the list. **F1** opens the shortcut guide. The sun or moon button switches themes.
In the dark theme, **Settings → Appearance → Pane contrast** defaults to **High**. The workspace
preview shows Files, Results and Output beside the editor sample. Choose **Standard** for softer
backgrounds or press **Ctrl+K** and search for **contrast** to switch directly.

Use **Files** (**Ctrl+1**) and **Results** (**Ctrl+2**) to show or hide the editor panes.
In narrow windows these shortcuts switch between panes and preserve your wide layout.
Drag a divider to resize a pane or double-click it to restore
its original size. **Reset editor layout** in Appearance or Quick open restores both side panes,
navigation and console size while keeping open files and output.

**F11** focuses the editor and restores the panes when pressed again. **Ctrl+J** toggles the console
even in focus mode. After scrolling back through a log, click the down arrow in the console toolbar
to jump to the latest messages and follow new output.

Use **Wrap** (**Alt+Z**) in the editor to read long lines without scrolling sideways. Studio
remembers this preference separately from console wrapping. Line numbers, diagnostics and the
saved source stay unchanged.

Use **Ctrl+F** to find text in the current file and **Ctrl+H** to replace it. **Ctrl+Z** undoes
a whole **Replace all** operation. **Ctrl+Shift+F** searches the project, including unsaved text
in open tabs. Use **↑** and **↓** to choose a matching line, then **Enter** to select the first
match on it. Click **Refresh project files** if files changed on disk while the dialog was open.

Try **F7** to lint the sources, **F5** to simulate and **Ctrl+B** to build. For the CRC engine example,
Studio generates input signals so you can explore the waveform without writing a testbench. This run does
not check the output for correctness. Press **Ctrl+J** to toggle the console. The funnel filters messages
by text or by warnings and errors. Click an underlined message to jump to the source line. The bent
arrow toggles **Wrap long lines** for both Output and Simulation. Turn it off to keep table columns
aligned. Copy preserves the original lines and respects the current filter.

Open **Constraints → Pin planner** and click an assigned package pin to find its port in the table.
Hollow pins are reserved for power or configuration. Free I/O pins are solid grey.
To change a connection, select a port, then click a free pin. If the pin is occupied, Studio shows
which port would lose its assignment and asks you to confirm the move. **Deselect** returns to
browsing. Choose **Apply to constraints**, then save the constraints file to keep the changes.

During a native build, open the **Build pane** to see how many routing seeds have finished.
The trials run in parallel, so seed 3 might finish first. Simulation and formal verification
can also run together. Timing analysis shows the estimated maximum frequency alongside
your clock target. If the target is the only failure, the Build pane and status bar show
**Timing missed**. Choose **Inspect timing** below the frequency to open the timing summary.
A missed clock still fails the build even when both functional checks pass. Designs without
a clocked path show **No clocked path** in place of a frequency.

On MachXO2, MachXO3 and MachXO3D, Studio adjusts placement to the size of the design and
its use of block RAM. Each effort setting still runs the same number of trials.

For distributed RAM on MachXO and ECP5 devices, native synthesis records the packer's
zero value for unspecified startup bits. Explicit startup data stays intact. Formal
verification compares the initial contents and proves that the address, data, clock and
enable signals agree after routing. Simulation still compares against the original RTL
and reports unknown samples separately.

When a bitstream builds but simulation or formal verification does not pass, open **Reports**
and choose **View verification logs**. Use **Copy excerpt** to share the last 4 KiB from
each relevant log. **Build folder** opens the complete files. A passing simulation alone
leaves the build unverified.

Open **Timing** to inspect the critical path. On iCE40, expand **icetime report** to see the
path behind the final timing result, or use its copy button to share the report. The
**nextpnr path** picker selects a separate placement and routing estimate. Its clock and
path can differ from icetime. Choose **Netlist** to inspect ports and cell counts.

In **Chip view**, follow the highlighted path from the ring to the solid dot. Select a linked
net name in the inspector to see its driver and fanout. **Show in code** takes you to the source.
Use **Timing** to check whether the path meets your clock target.

Press **Ctrl+F** in Chip view to find a net or cell. The inspector counts matching nets and
cells separately, including cells connected to a matching net. **Enter** and **Shift+Enter**
step through the matches and bring off-screen tiles into view. **Escape** in the search field
clears it. Turn on **Coordinates** and zoom in to read tile positions.

For an unchanged project, Studio and both CLIs can reuse a verified build. With the native CLI,
you can reuse the same `-o` folder. The exporter compares file contents, preserves timestamps
on identical regular files and updates changed outputs, including the current `flow.json`.
The Linux/WSL command
looks in the same output directory. Studio labels the result **Restored verified build**.
In the Files pane, **Seeds** shows how many placements the current effort will try automatically.
Choosing a number fixes the count. In the Build pane, the Synthesis step identifies a restored
build or a reused netlist.
When you reduce the seed count or switch to Fast, Studio and the native CLI can reuse the verified
bitstream if the requested seeds used the same settings and still include the winning placement.
Otherwise, eligible Verilog projects can reuse synthesis and run routing and verification again.
Changing the target frequency or swapping pins reruns routing. Studio can keep the synthesized
netlist when those changes leave the synthesis inputs untouched.

After a Verilog edit, Studio and the native CLI run synthesis again. If it produces the same
circuit and the routing inputs match, Studio can reuse the verified routes, bitstream and
formal proof. It still recompiles and simulates your edited RTL. The build report identifies
the reused routes. See [which builds qualify](docs/performance.md#when-a-previous-native-build-is-eligible).

Open **Reports** to see which place-and-route seed produced the bitstream. The chart shows each
clock estimate when space allows. Hover over a bar or its label to see the margin above or below
the target and the routing settings. Expand **Compare seeds** for all results, including timeouts
and routes without a clock estimate. Choose **Timing details** in the verification section to
open the current build's clock summary and inspect its critical path. Choosing **Timing**
from the sidebar keeps your place in the last timing or netlist view for that build.

Under **Output files**, save the bitstream or copy a file path or the bitstream's SHA-256
checksum. On wide screens these files sit beside verification and the charts. In smaller
windows, scroll down past the charts to reach them.

With **Seeds** set to **Automatic**, choose **Try Normal** or **Try High** below the chart to
search more placements once. Your saved effort stays the same. Studio and the native CLI can
reuse matching trials from a verified Verilog or SystemVerilog build. The report labels those
trials and shows their original times. If a new route wins, Studio packs and verifies it.

Press **Ctrl+Shift+B**, hold **Shift** while clicking **Build**, or use
`fpgaflow build <project> --rebuild` to run the tools again. Setting `FPGAFLOW_NO_CACHE` disables reuse.
See [build performance](docs/performance.md) for measurements, eligibility rules and limitations.

To inspect a saved waveform without opening a project, drop a `.vcd` file into Studio or choose
**Open VCD waveform** on the Projects screen. If a simulation fails and Studio keeps an older trace on
screen, **Viewing previous run** identifies it. Studio shows matching aliases of the same signal
once in the automatic view. Use the signal tree to add any alias. Names that repeat in the waveform
include their scope. Hover over a row to see its full path.

**On the command line** (`fpgaflow` from a release bundle, or `bin/fpgaflow` in a source tree with the tools installed):

    fpgaflow devices                                          # every Lattice device and what works on it
    fpgaflow build top.v pins.pcf --device iCE40UP5K --package sg48 --freq 50
    fpgaflow build designs/crc8_hx1k --seeds 4                # a design directory (design.cfg names top, device, pins)
    fpgaflow sim designs/crc8_hx1k --vcd wave.vcd             # simulate and write a VCD waveform
    fpgaflow constraints pins.pcf --to lpf                    # translate a pin file between formats

`bin/fpgaflow` also has `check`, `formal`, `timing` and `report` for a finished build (exit status 0 only if they all
passed), `program` (prints the programmer command; never runs it) and `test` (this tree's own tests,
`tests/run_all.sh`); `bin/fpgaflow --help` lists them.

A device may also be given as a full part number (`LFE5U-25F-6BG256C`). Pin files are read in PCF, LPF, PDC or SDC
([`docs/constraints.md`](docs/constraints.md)). A walk-through: [`docs/getting-started.md`](docs/getting-started.md).

Programming is left to the programmer of your choice: `iceprog` for iCE40, `ecpprog` for ECP5 and Nexus, `ecpdap` for
ECP5, `openFPGALoader` for every family (the only one for MachXO2/3). `bin/fpgaflow program` prints the command for those
it finds on `PATH` and never runs it.

## Xilinx 7-series optimization objectives

For faster first builds, [prepare the placement delay tables](results/series7/delays/README.md) with `python scripts/build_series7_delays.py`. Each table is checked against the exact part, optimized router and chip database. On 16 Fast build cases the installation reduced elapsed time by 15.52% with the same output payloads.

Select **Files → Build settings → Objective** on an Artix-7, Spartan-7, Kintex-7 or Zynq-7000 PL target. Performance uses one standard mapping. Fast build uses a shorter ABC9 pass and tries to pair compatible LUTs in one placement per seed. Compare the results on your design with the same constraints and seeds. Balanced, Automatic and Minimum area try two, three and four synthesis mappings respectively. Minimum area can try two additional placements that pair compatible LUTs and share XOR terms across outputs. Independent 7-series placements share the same worker limit. LogicRook compares physical LUT sites among candidates that meet the requested clock. Each mapping receives the same seed budget. See the [guide](docs/guide/build.md#choose-an-artix-7-objective) and [four-family build comparison](results/series7/profiles/README.md).

**Large designs.** Fast build now adjusts placement effort using the packed size. In [eight matched place-and-route runs](results/series7/large/README.md), the updated router was 1.28× faster on average. SHA-512 finished both seeds within 40 seconds after the earlier search hit a 75-second budget on each seed. The [large-design checks](results/series7/large/README.md#verification) now prove AES and SHA-512 within the original time limit. The unmodified VexRiscv test still fails. A [separate startup comparison](results/series7/large/README.md#vexriscv-startup) traces its first divergence to the uninitialized trap address.

**Registered multipliers.** Fast build and the area searches can combine compatible pairs of products in DSP48E1 slices. In the [four-family filter test](results/series7/products/README.md), pairing used 27% fewer physical LUT sites and 24 more flip-flops with the same eight DSPs. See [how to compare two builds](docs/guide/build.md#compare-registered-products).

All objectives can optimize carry inputs, group long counters, simplify comparisons and share XOR terms before placement. The [mapping walkthrough](docs/guide/setup.md#artix-7-mapping) shows how to compare against the original synthesis output. See the [benchmark report](results/artix7/README.md#fresh-builds-with-the-updated-placer-and-router) for placement, timing and full-build results.

```sh
fpgaflow build designs/counter_artix7 --objective minimum-area --seeds 1
```

## Gowin placement

Studio and the native CLI can build all 460 listed Gowin revision-specific targets (363 distinct printed order codes) with the required optional tools. [Nine grades build without timing](docs/guide/setup.md#gowin-builds-without-timing). For these nine codes LogicRook checks the device ID, frame CRCs and configuration checksum in `design.fs` as well as running simulation and formal checks. The CLI returns 3 on an otherwise successful untimed build. The [timing study](results/gowin/README.md#what-would-enable-timing-on-the-nine-remaining-grades) explains what is missing for those nine grades. No Gowin trial has been validated on hardware.

Use **Files → Build settings → Objective** or the CLI option `--objective`.
[Performance, Minimum area and Fast build](docs/guide/build.md#choose-a-gowin-objective)
use the same seed budget. Performance is the default. The other two modes
map logic to four-input LUTs and pair arithmetic outputs with compatible
registers. Install the optional area router with
`python scripts/build_gowin_router.py --area`. Choose `fast-build` for a
shorter ABC9 pass and faster routing on eligible multiplier designs. See
the [timings and clock tradeoffs](results/gowin/README.md#gowin-fast-build).

For GW1N and GW2A, install the [multiplier delay database](docs/guide/setup.md#gw1n-and-gw2a-multiplier-timing).
Minimum area and Fast build can move compatible flip-flops into the multiplier.
On GW5A-25A, install the [multiplier timing database](docs/guide/setup.md#gw5a-25a-multiplier-timing)
and matching LogicRook router to [map multipliers into DSP blocks](docs/guide/build.md#try-a-gw5a-25a-filter)
with any of the three objectives. Rebuild older GW5A-25A databases to include
the output ALU delay. The optional [output register experiment](docs/guide/build.md#try-gw5a-output-registers-without-timing)
saves fabric registers in Minimum area and disables timing when it moves a bank.

## ECP5 optimization objectives

In Studio, open **Files → Build settings → Objective**. Select an ECP5 target to
enable the control. Studio saves the selection as `OBJECTIVE` in the project's
`design.cfg`. The native CLI accepts the same keys. An explicit `--objective`
applies to one build.

| Objective | CLI and design.cfg key | Mappings considered |
|---|---|---|
| Performance | `performance` | Standard synthesis and the fastest placement. Default for existing projects. |
| Balanced | `balanced` | Standard and ABC9 with a five-input LUT limit. |
| Automatic | `automatic` | Both Balanced choices and synthesis with wide LUTs disabled. |
| Minimum area | `minimum-area` | All Automatic choices plus explicit four-input LUT mapping in ABC9. |

```sh
fpgaflow build designs/acc8_ecp5 --objective automatic --freq 100 --seeds 2
```

The search runs synthesis alternatives in parallel, then uses nextpnr packing
to count ECP5 combinational logic cells (`TRELLIS_COMB`). It routes the
smallest mapping first, giving each mapping the requested number of placement
seeds. Once a mapping meets the clock target, the search stops and saves its
fastest route. If all measured routes miss, the build keeps the fastest result
and reports a timing failure. When no clocked path exists, the smallest routed
mapping wins. The search minimizes logic cells among the tested alternatives.
Block RAMs, multipliers and flip-flops are reported separately.

The normal simulation and formal settings apply to the selected mapping.
The build report and `flow.json` show the selected mapping, packed counts and
which alternatives were skipped. Search modes can take longer than Performance,
especially with tight clock targets. An identical verified search can be reused.
Changing the objective, target, constraints or placement budget triggers a fresh
search. Other device families retain their existing Performance flow.

## Verification

Every build is checked, and the result says which checks ran and which could not; a build that could not be checked is
reported as such, never as a pass. What is checked depends on which tool built it.

**`bin/fpgaflow` (Python command, Linux/WSL).** The bitstream itself is checked:

- *check*: the bitstream is decompiled back to a netlist and simulated against your RTL with the same stimulus; every
  output bit the RTL defines must agree every cycle;
- *formal*: the decompiled bitstream is proven equivalent to the Yosys netlist (SAT, flip-flops by induction);
- *timing*: an independent timer reads the bitstream (on iCE40, `icetime`).

**LogicRook Studio and the release CLI** use the native Rust engine. It compares the routed netlist with your
RTL in simulation and checks formal equivalence against the synthesized netlist. All three 7-series and Gowin
build objectives can run the [native gate evaluator](docs/guide/analysis.md#check-which-simulator-ran) while
Icarus runs the RTL. See the [paired measurements](results/clocked/objectives/README.md) for coverage and limits.

Image checks depend on the device. The 7-series flow reads configuration bits back from the generated file and
compares them with the intended frames. For the [nine untimed Gowin order codes](results/gowin/README.md#untimed-order-codes),
the native flow also checks the uncompressed configuration and device ID. These checks operate on files.
A board measurement is still needed to confirm operation and timing on physical hardware.

For matching initialized registers, the native engine can prove equality of the outputs, clock signals
and next state for every Boolean assignment of the inputs and current state. For supported RAM and DSP
configurations, it also compares the block settings and proves equivalent input wiring for arbitrary shared
block outputs. If this proof cannot establish equivalence, the engine falls back to sequential induction.

Neither shows that a design works: the stimulus is pseudo-random, nothing about timing on silicon is simulated, and hard IP
is represented by stand-ins. What each check proves and what it does not, with measured catch rates for planted errors:
[`docs/checks.md`](docs/checks.md).

## Project layout

- [Website source](website/README.md) for logicrook.dev and the online handbook.
- `gui/`: LogicRook Studio and the native `fpgaflow` command (Rust).
- `bin/fpgaflow`, `lib/fpgaflow/`: the Python command; `lib/devices.tsv`: the device table both enforce.
- `scripts/`: build, check, formal and installer scripts; `scripts/env.sh` names the tools.
- `patches/`: this project's changes to Yosys, nextpnr, IceStorm and Trellis, applied by `scripts/fetch_sources.sh`.
- `tools/`: decompilers, timers and simulation models used by the checks.
- `training/`: the [training kit](training/README.md) with the steps, spoken text and project files of the video lessons.
- `designs/`: benchmarks and test designs; `tests/`: `run_all.sh` and the tests it runs; `results/`: measurements.

## License

The Studio application, command line and build engine use the [Mozilla Public License 2.0](LICENSE). The [100-core IP library](results/ip/README.md) and its exported HDL use the [ISC license](lib/ip/LICENSE). You can use the cores in commercial designs. Keep their notices in copies. Your own HDL stays yours.

See [which license applies to each file](licenses/README.md) and the [third-party notices](THIRD_PARTY_LICENSES.md) for dependencies, examples and exceptions.
