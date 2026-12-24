# Build with external tools

For vendor-free builds use [the open tool guide](../native/README.md) and `fpgaflow build --native`. The external driver counts below overlap with those targets.

The native CLI and Studio can send designs to separate FPGA implementation tools. Of 416 [family mapping targets](../synthesis/README.md), 409 have a driver. **Real tool runs have produced images for 58 models.** The other 351 models are candidates for nine experimental integrations. No programming or board tests were performed. Each count refers to base models, even when the catalog also recognizes package or grade aliases.

## Choose a tool

| Driver and evidence | Models | Inputs in addition to HDL | Image | Tests |
|---|---:|---|---|---|
| [Quartus Prime](../quartus/README.md) | 57 | MAX 10, Cyclone IV E/GX or Cyclone 10 LP order code, location-only QSF, clock and I/O standard | SOF | 71 exact codes built out of 578 listed |
| [QuickLogic F4PGA](../quicklogic/README.md) | 1 | EOS-S3 PD64, PU64 or WR42, PCF and clock settings | BIT and BIN | Routed examples and bitstream readback |
| [Vivado](../vivado/README.md) | 106 | Virtex-7, UltraScale or UltraScale+ part and XDC | BIT | Offline only |
| [ISE 14.7](../ise/README.md) | 101 | Spartan-3 through Spartan-6 or Virtex-4 through Virtex-6 part and UCF | BIT | Offline only |
| [ISE 10.1](../ise10/README.md) | 57 | Original Virtex, Virtex-E, Virtex-II/Pro or Spartan-II/E part and UCF | BIT | Offline only |
| [Radiant](../radiant/README.md) | 9 | Exact Certus-NX, CrossLink-NX or CrossLinkU-NX part and PDC | BIT | Offline only |
| [Libero SoC](../libero/README.md) | 38 | Exact die, package, speed, range, voltage, PDC and SDC | Fabric DAT | Offline only |
| [Efinity](../efinity/README.md) | 29 | Trion, Titanium or Topaz packaged part and trusted XML project defining HDL and constraints | HEX | Offline only |
| [Tang Dynasty](../anlogic/README.md) | 5 | Eagle 4 part, ADC and SDC. Seven of eight package aliases require matching project metadata | BIT | Offline only |
| [Achronix ACE](../ace/README.md) | 3 | Speedster22i part recognized by ACE, fixed-ball PDC and SDC. HD1500 availability is unconfirmed | STAPL JAM | Offline only |
| [NXmap or Impulse](../nanoxplore/README.md) | 3 | NX1H35AS, NX1H140ATSP or NX2H540TSC and pad, bank and clock JSON | NXB | Offline only |

The installed edition, license, device database and package determine which targets work. Offline tests exercise scripts and failure handling with simulated tool responses. They cannot confirm that the vendor tool accepts each command, report format or part. Every external image is **Unverified**. There is no automatic equivalence check or hardware validation.

The seven remaining entries are two Analog Devices process profiles, NX1H35S, NX2H300TSA, two PolarPro 3 CSSP devices and the QuickLogic K6N10f architecture. They lack a confirmed implementation flow or an unambiguous target mapping here. No nearby die is substituted.

## Use Studio or the native CLI

Open a project, then choose **Synthesis and bitstreams…**. Filter to external tools, select a device and click **Build with** for that tool. Confirm the part and board constraints. **Build bitstream** runs separately from the project’s usual build. **Export image and reports…** copies a successful result into an empty directory. A change to the form clears the old result.

Use Python 3.10 or later for the standalone drivers. The native tools carry their own driver scripts. Set `FPGAFLOW_PYTHON` to select a host interpreter. Use `--tool` for the implementation executable, the ISE bin folder, the Efinity launcher or the Linux QuickLogic installation prefix. Only use trusted sources and constraints. Some tools execute project code and Tcl with your account’s permissions.

```sh
fpgaflow devices --family synth
fpgaflow devices --status external
fpgaflow devices --status synth-only
fpgaflow devices --device 10M50DAF484C7G
fpgaflow help bitstream
```

Run the following examples from the checkout or the release handbook directory. Use a new or empty output directory for each build.

### Intel counter

Install Quartus Prime with MAX 10 device support. The [example pin file](../quartus/de10lite.qsf) uses DE10-Lite locations. Check these against the board schematic before use.

```sh
fpgaflow bitstream results/quartus/counter.v --device 10M50DAF484C7G --top top --constraints results/quartus/de10lite.qsf --clock clk --freq 50 --io-standard "3.3-V LVTTL" -o counter-run
```

Inspect `logic.fit.rpt`, `logic.pin`, `logic.sta.rpt` and `quartus.log`. Seventeen single-supply MAX 10 builds in the [sweep](../quartus/counter.csv) raised critical warning 16562. Review power use with Quartus Power Analyzer. Only the primary clock is constrained. Check board-level I/O delays, startup, unused pins and bank voltages independently.

### QuickLogic EOS-S3

Install the [pinned toolchain](../../scripts/setup_quicklogic.py) on x86-64 Linux or in WSL. Pass an absolute Linux path even from Windows. On Windows the native program runs WSL in `Ubuntu-24.04` by default. Set `FPGAFLOW_WSL_DISTRO` to choose another installed distribution. The example uses the [counter PCF](../quicklogic/examples/counter.pcf) for PD64.

```sh
python3 scripts/setup_quicklogic.py --prefix ~/quicklogic
fpgaflow bitstream results/quicklogic/examples/counter.v --top counter --device EOS-S3 --part EOS-S3-PD64 --constraints results/quicklogic/examples/counter.pcf --clock clk --freq 20 --tool /opt/quicklogic -o eos-run
```

Omit `--tool` for the default `~/.local/share/logicrook/quicklogic` or set `FPGAFLOW_QUICKLOGIC`. Use `--no-clock` only for combinational designs. Repeat `--extra FILE` for local include files or memory tables. For multiple clocks use the [standalone driver](../../scripts/quicklogic_build.py). Check `result.json`, setup and hold reports, decoded logic and I/O mux outputs. Some designs depend on the SoC firmware to supply clocks and reset.

### Other toolchains

```sh
fpgaflow bitstream top.v --top top --device XC6SLX9 --part xc6slx9-2-tqg144 --constraints pins.ucf -o spartan-run
fpgaflow bitstream top.v --top top --device XCZU7EV --part xczu7ev-ffvc1156-2-e --constraints board.xdc -o zynq-run
fpgaflow bitstream top.v --top top --device MPF100T --package FCG484 --speed=-1 --range EXT --voltage 1.0 --constraints board.pdc --sdc clocks.sdc -o libero-run
fpgaflow bitstream board/blinky.xml --device Ti60 --part Ti60F225 -o efinity-run
```

Supply your own inputs for these examples. Consult the linked driver notes for supported languages, constraints and exclusions. In place of HDL files you may pass a LogicRook project folder. The native command uses `DEVICE`, `TOP`, `SRCS`, `CLK` and `FREQ` from `design.cfg` unless overridden. Supply external constraints explicitly. A project does not opt into tool execution on its own.

## Interpret results

`fpgaflow build --external` accepts the same arguments as `fpgaflow bitstream`. The native command returns **3** on a successful unverified image, **2** for an invalid request, **4** for a failed implementation or export and **130** on cancellation. Standalone scripts use their own exit codes. The normal build and programmer do not consume these artifacts.

Read `bitstream.json` for the requested part, tool, image name, byte count, SHA-256, settings and notices. Keep the reports with the image. A matching hash identifies the file but cannot establish logic correctness or electrical safety. Without `-o` the result stays in a temporary run directory, which later builds can clean up.

The [native integration test](../../tests/nextpnr/check_vendor_cli.py) checks driver selection, simulated Vivado runs, corrupt images and export protection. Add `--quartus` to compile one counter per Intel family with an installed Quartus. Use `--quicklogic /path/to/tools` to reproduce seven EOS-S3 designs and compare their BIT and BIN hashes with the recorded results.

```sh
python tests/nextpnr/check_vendor_cli.py --cli gui/target/debug/fpgaflow
```
