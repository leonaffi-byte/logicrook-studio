# LogicRook Studio 1.0.0-beta.5

This is a software-tested beta for designing and simulating FPGA projects. The desktop app and native CLI share the build engine. No physical FPGA was used for these results. Treat timing as an estimate and check the exact board revision, oscillator, bank voltages and constraints before using a generated image.

## Security: update from 1.0.0-beta.4 and earlier

**A downloaded folder could run programs.** The `fpgaflow` command also looked for its device table and tools in the folder where you started it, and in the folders above. A folder prepared by an attacker could use this to run any program as you when you ran a command such as `fpgaflow build .` inside it. Studio had the same fault only when it was started from such a folder. This version uses only the data and tools of its own installation.

If you stay on an earlier version, do not run `fpgaflow` or start Studio from a terminal inside a folder that you downloaded.

**The Python command in the source tree could delete your folders.** On Linux and macOS, `bin/fpgaflow build ... --out .` deleted folders named `sim`, `design`, `check` and `formal` in the output folder, even if they were yours. It now stops when the output folder holds files of another kind or the sources of the build. The platform archives do not contain this command.

These protections are new too:

- `design.cfg` is read as plain `KEY=VALUE` lines. Shell code in it is refused, and so are options that run a script or write other files. Unknown keys are ignored with a note.
- `SRCS` in `design.cfg` accepts only HDL files. The simulators would run or compile some other files, such as `.vpi` and `.cpp`.
- `fpgaflow formal` takes environment settings and script options of a run from your `PORTFOLIO` setting only, not from a build folder.
- A project can no longer use links to make a build write or delete files outside of its folder.
- On Linux and macOS each user has a private folder for temporary builds.
- Chip databases come only from `https://` addresses, local folders or a server on your own computer.

Still build only projects you trust. The checks simulate the HDL, and HDL can write files.

## Changed since 1.0.0-beta.4

- **Bank voltages.** Native 7-series builds stop when two ports of a bank need different voltages, following AMD UG471. CoolRunner-II builds do the same.
- **Block RAM on iCE40HX4K.** A design that needs more than the 20 block RAMs of this part is refused. The message names a part that fits.
- **Stopping a build.** Ctrl+C in the terminal also stops the synthesis, routing and simulation programs.
- **Project folders** may have spaces, `;` or `#` in their names. Copy a project from a network share first, or give the share a drive letter.
- **Paths.** `--tb` and `--post` accept relative paths.
- **Waveforms.** Studio opens files with up to 5 million signals. It leaves out signals wider than 1,048,576 bits and says so.
- **Export.** Studio lists the files from outside the project that it adds and the files that it leaves out.
- **Virtual FPGA** shows the result of the first **Step +1** at once.

The first build of each project after the update starts from the beginning. Each version keeps its own chip databases, so the first build for a device family offers to download them again. The full archives include them.

## Rebuild designs with pins that float

In 1.0.0-beta.1 a pin could drive 0 or 1 where the source lets it float. This happened when the `z` came from a nested choice, a `case`, part of a word, a constant or a register. The report did not always show it and could say **Verified**. A plain `assign y = enable ? value : 1'bz;` was not affected. Rebuild any image with such an output before you use it. This release builds these forms correctly and stops with a message for the few that it does not support. See [Let a pin float](docs/guide/design.md#let-a-pin-float).

## New since 1.0.0-beta.1

- **Archives for each platform.** Windows x64, Linux x86-64 and macOS archives now contain Studio, the `fpgaflow` command and the native Lattice tools.
- **More devices.** `build --native` covers 4,846 targets across 533 models without vendor tools. They range from small PAL and GAL parts to the Spartan and Virtex families up to Virtex-7. These images are always marked Unverified. The new FPGA routes do not check timing. See the [device list and limits](results/native/README.md).
- **Block RAM and multipliers** on Spartan-3, the larger Spartan-6 parts, Virtex-II and Virtex-4 to Virtex-7.
- **Vendor tools as an option.** The `synth` and `bitstream` commands map a design for further families or run a vendor flow you have installed.
- **Live logic analyzer** for iCE40 and ECP5, and a **System builder** for small RISC-V computers. Neither has been tested on a physical board.
- **Faster builds.** The summed build time of eight regular targets fell by 22% compared with the development build of December 24, mostly on Cyclone V, Gowin and GateMate. Images stayed the same. See the [measurements](results/build-performance/README.md).

[Compare the workflows](docs/comparison.md) with other open-source and vendor tools.

Studio and its command line now use [MPL-2.0](LICENSE). The IP library and exported cores remain [ISC](lib/ip/LICENSE). Earlier ISC releases keep their original terms. See [license scope](licenses/README.md).

## Using a platform archive

1. Choose the full archive for your platform for offline Lattice builds. The smaller archive requires separate chip databases. Verify the archive against `SHA256SUMS.txt` from the release. On Windows use `Get-FileHash -Algorithm SHA256 <file>`. Linux and macOS users can use `shasum -a 256 <file>`.
2. Extract the entire directory. Launch `fpgaflow-studio.exe` on Windows, `fpgaflow-studio` on Linux or the app on macOS. The files are not signed by a publisher, so Windows SmartScreen or macOS may ask you to confirm the first start. Run `fpgaflow doctor` from a terminal in that folder. Use `.\fpgaflow.exe` in PowerShell or `./fpgaflow` in a POSIX shell.
3. Open **Virtual FPGA**, choose **Basys 3** and click **Step +1**. L0 lights and the rightmost digit reads 1. Simulation needs Icarus Verilog and vvp. VHDL needs GHDL. The Windows archive includes them, the Linux and macOS archives do not. Icarus Verilog 13, as in the Windows archive, requires that a signal is declared before it is used. Otherwise the build reports that the simulation check did not run.
4. Open `Guide.html` in the bundle or `docs/guide/index.html` in a source checkout. The first build walks through a complete project.

## What's included

- 87 named virtual panels and one generic FPGA. All 50 boards in the repository survey have simulations. There are 70 build presets. The 17 simulation-only profiles produce no constraints or bitstreams.
- 100 IP cores, including eight generators, with a shared CLI and Studio catalog. Diagram v1 supports single-clock designs without feedback.
- A live logic analyzer for iCE40 and ECP5. Pick up to 32 internal bits by name, capture, change the trigger and capture again without a new build. It also runs on the virtual board. Routed netlists for three boards reproduced the RTL in simulation. It has not been tested on a physical board.
- A starter project with an eight-probe logic analyzer, serial frame reader and waveform viewer. The stock capture was checked on 33 simulated UART presets, with complete routed packet comparisons on four boards.
- A System builder for the HX8K Breakout and the ULX3S. Combine a RISC-V processor with library blocks and your own Verilog, write the program in C and load a changed program over the serial line without a new build. The virtual board runs it too. C programs need LLVM or a RISC-V GCC, which is not included. It has not been tested on a physical board.
- A PicoRV32 starter for the HX8K Breakout and a separate Zynq register example. Zynq processor boot and DDR initialization are outside this example.
- Four bundled Lattice tool families. AMD/Xilinx 7-series, Gowin, GateMate A1 and A2 and 417 Cyclone V parts (including five board presets) require additional external tools. The native `synth` command maps 416 additional targets. Separate [external bitstream drivers](results/bitstreams/README.md) cover 409 of them. Of those external drivers, Quartus and EOS-S3 have produced images in software tests. The separate [open routes](results/native/README.md) cover 4,846 targets across 533 models, from small PAL and GAL parts to the Spartan and Virtex families up to Virtex-7. Use `build --native` with an exact part. GateMate A2 uses the regular build command. External builds require separate tools and remain unverified. Preview support is limited to the devices, packages and cell configurations described in the guide.

## Interpreting results

A verified build passed the implementation checks for its modeled logic. It does not establish electrical compatibility, physical operation or a measured clock speed. An unsupported check can produce a bitstream with exit code 3. Inspect the report. Cyclone V routing requires the pin-state exporter for complete checks and its timing model omits speed grades.

Only build projects you trust. The checks simulate the HDL, and HDL can write files anywhere you can, for example with `$fopen`. In the source tree's `bin/fpgaflow` a check can use Verilator, and there `$c` in the HDL can also run programs.

Use a fresh installation folder. Keep existing projects and previous releases until you have verified the new version. Database packs are version-specific. Use `fpgaflow db install --file <pack>` for a local file, including on builds without a configured download URL.

For the test records, installation steps and known limits, see the board catalog, IP results and implementation roadmap in the source tree. Report problems with the app version, OS, board preset, minimal design, build command, seed and redacted diagnostic output. Do not attach private designs or proprietary tools.
