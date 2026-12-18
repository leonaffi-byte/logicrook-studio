# LogicRook Studio 1.0.0-beta.1

This is a software-tested beta for designing and simulating FPGA projects. The desktop app and native CLI share the build engine. No physical FPGA was used for these results. Treat timing as an estimate and check the exact board revision, oscillator, bank voltages and constraints before using a generated image.

The dark theme now separates the editor, files and results with neutral shades of charcoal and slate. Blue highlights the current selection. [Compare the workflows](docs/comparison.md) with other open-source and vendor tools.

Studio and its command line now use [MPL-2.0](LICENSE). The IP library and exported cores remain [ISC](lib/ip/LICENSE). Earlier ISC releases keep their original terms. See [license scope](licenses/README.md).

## Start with the source

Use the [source quick start](README.md#try-it-without-hardware) for the first public beta. The instructions below also cover platform archives produced by the release workflow when available.

## Using a platform archive

1. Choose the full archive for your platform for offline Lattice builds. The smaller archive requires separate chip databases. Verify the archive against `SHA256SUMS.txt` from the release. On Windows use `Get-FileHash -Algorithm SHA256 <file>`. Linux and macOS users can use `shasum -a 256 <file>`.
2. Extract the entire directory. Launch `fpgaflow-studio.exe` on Windows, `fpgaflow-studio` on Linux or the app on macOS. Run `fpgaflow doctor` from a terminal in that folder. Use `.\fpgaflow.exe` in PowerShell or `./fpgaflow` in a POSIX shell.
3. Open **Virtual FPGA**, choose **Basys 3** and click **Step +1**. L0 lights and the rightmost digit reads 1. Simulation needs Icarus Verilog and vvp. VHDL needs GHDL. Check the platform setup instructions if a simulator is missing.
4. Open `Guide.html` in the bundle or `docs/guide/index.html` in a source checkout. The first build walks through a complete project.

## What's included

- 87 named virtual panels and one generic FPGA. All 50 boards in the repository survey have simulations. There are 70 build presets. The 17 simulation-only profiles produce no constraints or bitstreams.
- 100 IP cores, including eight generators, with a shared CLI and Studio catalog. Diagram v1 supports single-clock designs without feedback.
- A live logic analyzer for iCE40 and ECP5. Pick up to 32 internal bits by name, capture, change the trigger and capture again without a new build. It also runs on the virtual board. Routed netlists for three boards reproduced the RTL in simulation. It has not been tested on a physical board.
- A starter project with an eight-probe logic analyzer, serial frame reader and waveform viewer. The stock capture was checked on 33 simulated UART presets, with complete routed packet comparisons on four boards.
- A System builder for the HX8K Breakout and the ULX3S. Combine a RISC-V processor with library blocks and your own Verilog, write the program in C and load a changed program over the serial line without a new build. The virtual board runs it too. C programs need LLVM or a RISC-V GCC, which is not included. It has not been tested on a physical board.
- A PicoRV32 starter for the HX8K Breakout and a separate Zynq register example. Zynq processor boot and DDR initialization are outside this example.
- Four bundled Lattice tool families. AMD/Xilinx 7-series, Gowin, GateMate EVB A1 and the five Cyclone V presets require additional external tools. Preview support is limited to the devices, packages and cell configurations described in the guide.

## Interpreting results

A verified build passed the implementation checks for its modeled logic. It does not establish electrical compatibility, physical operation or a measured clock speed. An unsupported check can produce a bitstream with exit code 3. Inspect the report. Cyclone V routing requires the pin-state exporter for complete checks and its timing model omits speed grades.

Use a fresh installation folder. Keep existing projects and previous releases until you have verified the new version. Database packs are version-specific. Use `fpgaflow db install --file <pack>` for a local file, including on builds without a configured download URL.

For the test records, installation steps and known limits, see the board catalog, IP results and implementation roadmap in the source tree. Report problems with the app version, OS, board preset, minimal design, build command, seed and redacted diagnostic output. Do not attach private designs or proprietary tools.
