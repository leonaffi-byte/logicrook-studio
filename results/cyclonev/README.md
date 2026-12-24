# Cyclone V preview

LogicRook builds for all 417 production Cyclone V order codes in Mistral, covering E, GX, GT, SE, SX and ST. No image has been loaded on hardware. No HPS initialization, SDRAM controller, transceiver, programming or boot behavior has been tested.

## Parts and pins

| Evidence | Scope | Result |
|---|---|---|
| [Verified builds](parts.csv) | One order code for each of the 55 image ID and package pairs | Each passed 2,000 cycles of routed simulation and a formal proof. The design has 10 inputs and 10 outputs. |
| [Board builds](builds.csv) | The five board parts, three templates each | See the measurements below |
| [Images](images.csv) | All 417 order codes, one counter each | 55 distinct images. Parts of a pair are byte-identical. |
| [Pins](pins.csv) | All 28 die and package layouts, using every permitted pin at once | 6,725 pins reached 6,725 separate pads |

[mistral_catalog.py](../../scripts/mistral_catalog.py) generates the [part](../../lib/cyclonev_parts.tsv), [pin](../../lib/cyclonev_io.tsv) and [device](../../lib/cyclonev.tsv) tables from the pinned Mistral source. The first two record its revision and file digests. In the device table, `yes` means the full flow passed on that exact part. `same` means it passed on a part with the same image ID and package. The eight engineering samples (ES) are left out.

Use the exact order code. For a part without a board preset, assign every port bit once to a fabric I/O pin. LogicRook refuses these pins before routing and names the reason:

- Configuration pins, including dual-purpose ones, and JTAG pins.
- Pins of the hard processor in SE, SX and ST parts.
- Transceiver pins.

The pinned router also stopped on all 28 of these pins sampled as outputs on 5CGXFC4C6F23C7 and 5CSEBA6U23C8.

The five preset parts default to the oscillator and LEDs. For a custom board with one of those order codes, set BOARD=custom in design.cfg. All reserved-pin checks still apply.

Several smaller parts share a larger die. The router allows the whole die, so LogicRook counts ALMs and M10K blocks after routing and stops when the ordered part has fewer. The utilization report still shows the totals of the die.

**Every output is 3.3 V LVTTL at 16 mA.** The router fixes this setting and ignores I/O standards in the QSF, so LogicRook refuses them. It does not check bank voltages. Use only banks powered at 3.3 V. PLLs, DSP blocks, transceivers and the HPS remain unsupported.

## Boards

| Preset | Part | Oscillator | Reference |
|---|---|---|---|
| de10nano | 5CSEBA6U23I7 | V11 at 50 MHz | [Terasic DE10-Nano mapping](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de10_nano.py) |
| de1soc | 5CSEMA5F31C6 | AF14 at 50 MHz | [Terasic DE1-SoC mapping](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de1_soc.py) |
| de0cv | 5CEBA4F23C7 | M9 at 50 MHz | [Terasic DE0-CV mapping](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de0_cv.py) |
| de0nanosoc | 5CSEMA4U23C6 | V11 at 50 MHz | [Terasic DE0-Nano-SoC assignments](https://github.com/yuri-panchul/basics-graphics-music/blob/6041234aa99266eb617e78012a7f686048f7a40b/boards/de0_nano_soc_vga666/DE0_NANO_SOC_Default.qsf.for_reference) |
| de10standard | 5CSXFC6D6F31C6 | AF14 at 50 MHz | [Terasic DE10-Standard assignments](https://github.com/MIPSfpga/schoolMIPS/blob/4d0432678cc80d952801fb184c99121355a2f379/board/de10_standard/de10_standard.qsf) |

DE0-CV uses active-high LEDs per [Terasic's manual, page 23](https://pages.hmc.edu/spjut/E85/DSM/DE0_CV_User_Manual_112.pdf#page=24). This differs from the inversion flag in the referenced Amaranth platform. Check your board revision. Use only the location assignments in the supplied QSF format. The router sets I/O behavior. `-to` may come before or after the pin, port names may be quoted and comments may follow. Any other command is refused.

## Install

Use an external build of [nextpnr-mistral](https://github.com/YosysHQ/nextpnr/tree/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/mistral). LogicRook uses its bundled Yosys with synth_intel_alm. The router links the [Mistral device library](https://github.com/Ravenslofty/mistral/tree/6a97d3e7e89d9830018904f184d4780b7bdae204). Nextpnr uses the [ISC license](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/COPYING) and Mistral uses [BSD-3-Clause](https://github.com/Ravenslofty/mistral/blob/6a97d3e7e89d9830018904f184d4780b7bdae204/LICENSE). The router and its device data are built locally. They are outside the LogicRook release, except for the generated part and pin tables. Review dependencies and notices before redistributing any resulting installation.

Use Python, Git, CMake, Ninja, Boost, Eigen, liblzma and a C++17 compiler. The test installation used Windows with MSYS2 MinGW64 GCC 16.2. Include its bin directory on PATH. Use new directories with ample free space. The script checks out pinned sources, fixes two Windows integer-type expressions and undefines the Windows OUT macro before a conflicting enum.

    python scripts/build_mistral.py --work F:/build/mistral --prefix F:/tools/mistral
    $env:FPGAFLOW_MISTRAL = "F:\tools\mistral"
    fpgaflow boards --create de10nano nano-test counter
    fpgaflow build nano-test --seeds 3 --rebuild -o nano-out

Start Studio from the same shell to use the preset. Alternatively, install the router under `toolchain/mistral/bin` alongside the native tools. Studio and the CLI look there when `FPGAFLOW_MISTRAL` is unset. Run `fpgaflow doctor` to confirm the location. The virtual board only needs Icarus. For physical builds, keep the exact package and part. A successful simulation and formal proof allow a **Verified** software verdict. The CLI returns code **3** for a built image with incomplete checks. Mistral writes an RBF during routing. LogicRook checks the actual mapped port, pad, placement and QSF location before exporting the selected image. No automatic pin assignments are permitted.

## How routed checks work

The local build script adds an export step after routing. The [Mistral packer](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/mistral/pack.cc) can fold constants and inversions into input settings. The ordinary routed JSON omits those settings. Rebuild the router using the command above to include a FPGAFLOW_PIN_ attribute on every input. Each one records a signal, a folded inversion or a constant. All 15 selected RBF images were byte-identical to the previous router run when compared locally. The [current table](builds.csv) records their SHA-256 digests.

The [routed model](../../gui/src/engine/cyclonev/netlist.rs) reads these attributes independently of the synthesis netlist. It covers the input and output pads, clock buffer, inverters, through wires, constants, flip-flops, two- through six-input LUTs and arithmetic LUTs used here. SDATA may be disconnected when SLOAD is fixed low. The check uses the bundled Yosys intel_alm models. Unknown modes, unexpected wiring, missing pin states or unsupported primitives such as DSP blocks leave the build unverified. The comparison tests logical connectivity. It does not decode the RBF or verify electrical behavior.

## Extended designs

The [regular CLI examples](features.csv) use 5CEBA2F17C6. They cover an initialized synchronous 1024 by 10 M10K, asynchronous reads from eight 32 by 1 MLABs, two fabric clock inputs, a 9 by 9 product in logic, tri-state outputs and bidirectional pads. The second clock receives random transitions in simulation. Formal checks compare the two clock paths. Clock domain crossing safety and independent per-clock timing constraints are outside this check.

The [memory models](../../gui/src/engine/cyclonev/ram.v) use the routed pin attributes and parameters, including folded constants, inversions and M10K initialization. The MLAB example uses the default zero startup model. The [proof](../../gui/src/engine/cyclonev/ram_proof.rs) requires equal block types, parameters and contents. It compares every block input for arbitrary common read data. With equal initial state, identical controls, clocks, addresses and write data preserve equality on each update. The pad check gives each side a common arbitrary read value and compares output data and enable independently. Simulation drives each resolved bus weakly high, low and floating. The MLAB and bidirectional examples each excluded 1% of output samples where the reference RTL was unknown. These are routed logic checks. They cannot verify memory contents or pad settings in the RBF.

The pinned Mistral architecture provides no placement sites or bitstream writer for MISTRAL_MUL9X9, MISTRAL_MUL18X18 or MISTRAL_MUL27X27. The regular flow uses synth_intel_alm -nodsp and logs logic mapping. This costs ALMs. The [18 by 18](mul18/demo.v) and [27 by 27](mul27/demo.v) projects also passed. Each drives eight selected product bits from a shift register. The [newer nextpnr revision](https://github.com/YosysHQ/nextpnr/tree/08f929de7e5d41a6cf15a51280152d2934596e64/mistral) had the same SHA-256 values as the pinned architecture sources below. The [Mistral library revision](https://github.com/Ravenslofty/mistral/commit/de01f8ed2fc654c8035c9c36c4672fe071ed0045) changed timing data handling and supplied no new nextpnr placement sites. No router replacement is needed.

- arch.cc 88099F5BDBF6669EE6AD82175248CED9D8C17135F803C3BE9449B8F63D8B99C4
- pack.cc 5A4206FFD72C8AEFA2BA29E63C34D34F0B4120575FFCDEC57CA1325071CD20C9
- bitstream.cc C42868A5137FA6D494B133BEFB8CC0156C64B32548549712859655268869660D

Use one fresh directory for both families. The final command replays the exported routes after changing initialization bits, addresses, clocks, pad enables or output connections. It also checks rejection of changed GateMate PLL dividers and CCF settings.

    python tests/nextpnr/check_gatemate.py --cli gui/target/release/fpgaflow.exe --features feature-run
    python tests/nextpnr/test_cyclonev.py --cli gui/target/release/fpgaflow.exe --features feature-run
    $env:FPGAFLOW_FEATURE_WORK = (Resolve-Path feature-run).Path
    cargo test --manifest-path gui/Cargo.toml -j4 --lib routed_feature_faults -- --ignored --nocapture

The [wider product checks](products.csv) can run separately from the short suite.

    fpgaflow build results/cyclonev/mul18 --seeds 1 --rebuild -o product18
    fpgaflow build results/cyclonev/mul27 --seeds 1 --rebuild -o product27

## Reproduce the measurements

    python tests/nextpnr/check_preview_boards.py --family cyclonev --cli gui/target/release/fpgaflow.exe --work cv-run
    python tests/nextpnr/check_preview_boards.py --family cyclonev --cli gui/target/release/fpgaflow.exe --work cv-run --audit

The [records](builds.csv) cover Blinky, counter and PWM for each part. All 15 RTL testbenches passed. Each selected route passed 2,000 cycles of comparison with the RTL and a formal equivalence check against synthesis. The [longer DE10-Standard PWM comparison](pwm.json) checked all ten outputs over 262,656 clocks at the original divider and counted 1,540 transitions on LED 0. All 45 seed runs reported at least 50 MHz. The independent audit checks port locations in routed JSON, timing reports, generated sources and SHA-256 hashes. Timing values are comparative estimates. The [upstream delay model](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/mistral/delay.cc) omits speed grades. No physical measurement is available for this preview.

Repeat the part and pin sweeps with the router and Yosys. The verify run also needs `FPGAFLOW_MISTRAL`. Large dies need about 25 seconds for each route.

    python scripts/mistral_catalog.py --mistral F:/build/mistral/mistral --check
    python scripts/mistral_sweep.py images --router F:/tools/mistral/bin/nextpnr-mistral.exe --synth YOSYS --work cv-images --out images.csv
    python scripts/mistral_sweep.py pins --router F:/tools/mistral/bin/nextpnr-mistral.exe --synth YOSYS --work cv-pins --out pins.csv
    python scripts/mistral_sweep.py verify --cli gui/target/release/fpgaflow.exe --work cv-verify --out parts.csv
    python tests/nextpnr/test_cyclonev.py
