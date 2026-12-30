# Export and programming

For a software-only workflow, finish by saving the implementation report and recording which design produced it. You can inspect the bitstream without connecting a device.

## Save a build
<!-- topics: export reports projects cli -->

1. In **Reports → Summary**, confirm the device, clock and checks. Open **Build folder** to view the working files.
2. Choose **Export → HTML report** for a readable snapshot, **Markdown report** for version control or **Project archive (.zip)** to collect project files, reports and the available image. Use **Save bitstream** to copy the image by itself.
3. Open the exported copy and verify its contents. The archive collector skips dot-prefixed entries and directories such as `build` and `target` and limits traversal. Include external dependencies separately. Inspect archives and logs for private paths, proprietary IP, keys or unrelated files before sharing.
4. Keep the tool versions, project revision, target, constraints, settings, verdict and SHA-256 with the image. Native CLI `-o` is convenient for machine-readable results.

| File, when present | What it tells you |
|---|---|
| `design.bin` or `design.bit` | The primary configuration image for the selected flow |
| `design.asc`, `design.config` or `design.fasm` | Intermediate device configuration data |
| `synth.json` and `synth.log` | Mapped circuit and synthesis diagnostics |
| `best.log` and `post_pnr.json` | Selected route, timing and physical layout data |
| `post_pnr.v` | Routed Verilog model when available in the working directory |
| `check.log` and `formal.log` | Comparison and proof evidence |
| `flow.json` | Native CLI report and result metadata |

Exported subsets can differ from the working directory. Treat build directories as temporary and save what you need elsewhere.

## Inspect the image without a board
<!-- topics: program export verification -->

![Program device view displaying the example bitstream, target, SHA-256 and Detect control](images/program.png)

*The FIR exercise ends on this screen. Compare the image and target with the saved report. No cable detection or write was used to capture it.*

The **Bitstream** card shows the result of the build. **Not fully verified** comes with the reasons, such as a skipped check. A hash helps identify the exact file. It cannot establish electrical compatibility. If you changed the device or package, rebuild. If you changed HDL, pin assignments or constraints after the build, the previous image is stale even when its target still matches.

## Hardware workflow and limits
<!-- topics: program pins devices -->

This section describes the controls. Hardware operation remains untested in this project. Use a board-specific reviewed design, its actual schematic and the appropriate cable and tool documentation. Stop if the target, oscillator, I/O standards, bank voltage or pinout is uncertain. Never program the trial counter or tutorial benchmark.

- **Detect** looks for tools and available cable information. Tool choices depend on the family. Studio can use `iceprog` for iCE40, `ecpprog` for ECP5 or `openFPGALoader` where supported (programming is disabled in Studio for Xilinx 7-series, Gowin, GateMate and Cyclone V). Check that the selected tool supports the specific board, connection and image type.
- **SRAM (until power-off)** is temporary. **Flash (permanent)** requests a persistent write and may overwrite an existing boot image. MachXO flash is unavailable in this flow because it needs a JEDEC file. Verify recovery and preserve any existing image before a persistent change.
- Review the proposed tool, arguments, target, file and checksum in the confirmation dialog. Cancel on any mismatch. Read the programmer log afterward. Tool success alone does not establish correct circuit behavior.

### USB drivers and serial ports

Studio does not bundle USB programmers or OS drivers. Install `openFPGALoader`, `iceprog` or `ecpprog` separately and place it on `PATH` (or inside `toolchain/bin`). The general OS notes below apply to external programmer tools and USB serial ports used by **Analyzer** and **System**:

| Platform | Programmer and USB serial notes |
|---|---|
| Windows | FTDI JTAG programmers (`openFPGALoader`, `iceprog`, `ecpprog`) commonly need a WinUSB driver (for example via Zadig) on the JTAG interface, while UART features (**Analyzer** and **System**) need the standard COM port driver (`COMx`). On dual-channel FT2232H boards, only replace the JTAG interface driver so the UART channel keeps its COM port. |
| Linux | USB programmers usually require udev rules (shipped with `openFPGALoader` or IceStorm) and group membership such as `plugdev`. Serial ports (`/dev/ttyUSB*`, `/dev/ttyACM*`) usually require adding your user to `dialout` (Debian/Ubuntu) or `uucp` (Arch), then logging out and back in. |
| macOS | Install `openFPGALoader` via Homebrew if needed. USB serial ports appear under `/dev/cu.usb*`. Close any other serial terminal holding the port before connecting in **Analyzer** or **System**. |
