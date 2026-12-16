# Cyclone V board previews

Only the FPGA fabric, board oscillator and user LEDs are available for physical builds. The virtual buttons and switches have separate mappings. No HPS initialization, SDRAM controller, programming or boot behavior has been tested.

| Preset | Part | Oscillator | Reference |
|---|---|---|---|
| de10nano | 5CSEBA6U23I7 | V11 at 50 MHz | [Terasic DE10-Nano mapping](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de10_nano.py) |
| de1soc | 5CSEMA5F31C6 | AF14 at 50 MHz | [Terasic DE1-SoC mapping](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de1_soc.py) |
| de0cv | 5CEBA4F23C7 | M9 at 50 MHz | [Terasic DE0-CV mapping](https://github.com/amaranth-lang/amaranth-boards/blob/f270d210e36b0787d62db77176c7b0e8032178d3/amaranth_boards/de0_cv.py) |
| de0nanosoc | 5CSEMA4U23C6 | V11 at 50 MHz | [Terasic DE0-Nano-SoC assignments](https://github.com/yuri-panchul/basics-graphics-music/blob/6041234aa99266eb617e78012a7f686048f7a40b/boards/de0_nano_soc_vga666/DE0_NANO_SOC_Default.qsf.for_reference) |
| de10standard | 5CSXFC6D6F31C6 | AF14 at 50 MHz | [Terasic DE10-Standard assignments](https://github.com/MIPSfpga/schoolMIPS/blob/4d0432678cc80d952801fb184c99121355a2f379/board/de10_standard/de10_standard.qsf) |

DE0-CV uses active-high LEDs per [Terasic's manual, page 23](https://pages.hmc.edu/spjut/E85/DSM/DE0_CV_User_Manual_112.pdf#page=24). This differs from the inversion flag in the referenced Amaranth platform. Check your board revision. Use only the location assignments in the supplied QSF format. The router sets I/O behavior. The preview has no QSF voltage, drive strength or current controls.

## Install

Use an external build of [nextpnr-mistral](https://github.com/YosysHQ/nextpnr/tree/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/mistral). LogicRook uses its bundled Yosys with synth_intel_alm. The router links the [Mistral device library](https://github.com/Ravenslofty/mistral/tree/6a97d3e7e89d9830018904f184d4780b7bdae204). Nextpnr uses the [ISC license](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/COPYING) and Mistral uses [BSD-3-Clause](https://github.com/Ravenslofty/mistral/blob/6a97d3e7e89d9830018904f184d4780b7bdae204/LICENSE). The router and its device data are built locally. They are outside the LogicRook release. Review dependencies and notices before redistributing any resulting installation.

Use Python, Git, CMake, Ninja, Boost, Eigen, liblzma and a C++17 compiler. The test installation used Windows with MSYS2 MinGW64 GCC 16.2. Include its bin directory on PATH. Use new directories with ample free space. The script checks out pinned sources, fixes two Windows integer-type expressions and undefines the Windows OUT macro before a conflicting enum.

    python scripts/build_mistral.py --work F:/build/mistral --prefix F:/tools/mistral
    $env:FPGAFLOW_MISTRAL = "F:\tools\mistral"
    fpgaflow boards --create de10nano nano-test counter
    fpgaflow build nano-test --seeds 3 --rebuild -o nano-out

Start Studio from the same shell to use the preset. The virtual board only needs Icarus. For physical builds, keep the exact package and part. A successful simulation and formal proof allow a **Verified** software verdict. The CLI returns code **3** for a built image with incomplete checks. Mistral writes an RBF during routing. LogicRook checks the actual mapped port, pad, placement and QSF location before exporting the selected image. No automatic pin assignments are permitted.

## How routed checks work

The local build script adds an export step after routing. The [Mistral packer](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/mistral/pack.cc) can fold constants and inversions into input settings. The ordinary routed JSON omits those settings. Rebuild the router using the command above to include a FPGAFLOW_PIN_ attribute on every input. Each one records a signal, a folded inversion or a constant. All 15 selected RBF images were byte-identical to the previous router run when compared locally. The [current table](builds.csv) records their SHA-256 digests.

The [routed model](../../gui/src/engine/cyclonev/netlist.rs) reads these attributes independently of the synthesis netlist. It covers the input and output pads, clock buffer, inverters, through wires, constants, flip-flops, two- through six-input LUTs and arithmetic LUTs used here. SDATA may be disconnected when SLOAD is fixed low. The check uses the bundled Yosys intel_alm models. Unknown modes, unexpected wiring, missing pin states or unsupported primitives such as M10K and DSP blocks leave the build unverified. The comparison tests logical connectivity. It does not decode the RBF or verify electrical behavior.

## Reproduce the measurements

    python tests/nextpnr/check_preview_boards.py --family cyclonev --cli gui/target/release/fpgaflow.exe --work cv-run
    python tests/nextpnr/check_preview_boards.py --family cyclonev --cli gui/target/release/fpgaflow.exe --work cv-run --audit

The [records](builds.csv) cover Blinky, counter and PWM for each part. All 15 RTL testbenches passed. Each selected route passed 2,000 cycles of comparison with the RTL and a formal equivalence check against synthesis. The [longer DE10-Standard PWM comparison](pwm.json) checked all ten outputs over 262,656 clocks at the original divider and counted 1,540 transitions on LED 0. All 45 seed runs reported at least 50 MHz. The independent audit checks port locations in routed JSON, timing reports, generated sources and SHA-256 hashes. Timing values are comparative estimates. The [upstream delay model](https://github.com/YosysHQ/nextpnr/blob/2747fb63ac7bdb0e7ff096fe61adf58c92a3baa2/mistral/delay.cc) omits speed grades. No physical measurement is available for this preview.
