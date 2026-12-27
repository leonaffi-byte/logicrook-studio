# Command line

Use the command line for repeatable builds, regression tests and artifacts that other tools can read. You can use the same project folder in Studio and the native CLI.

## Choose the executable
<!-- topics: cli setup databases -->

The examples use the **native** `fpgaflow` executable on PATH. In Windows PowerShell, substitute `.\fpgaflow.exe` when working from the bundle directory or use the full path with the call operator `&`. On Linux and macOS use `./fpgaflow` when it is in the current directory. Start with `fpgaflow version` and `fpgaflow help build`.

The repository's `bin/fpgaflow` is the Linux/WSL entry point with a different option set and verification flow. Follow its [getting started guide](../getting-started.md), [constraints](../constraints.md) and [checks](../checks.md). Check `Get-Command fpgaflow` in PowerShell or `command -v fpgaflow` in a shell if a flag is refused.

| Native command | Typical use |
|---|---|
| `fpgaflow help` or `fpgaflow help sim` | List commands or show one command's options |
| `fpgaflow doctor` | Inspect tool and database availability |
| `fpgaflow devices --device GW1NR-9C --pins QFN88P` | Inspect [Gowin](setup.md#gowin-with-oss-cad-suite) package pins and reserved functions. Omit `--pins` to see all order codes for a model. |
| `fpgaflow devices --device GW1NZ-ZV1FN32I2 --pins` | Copy the pin table for this exact grade. Omit `--pins` to confirm [untimed build support](setup.md#gowin-builds-without-timing) and `timer no`. |
| `fpgaflow devices --device GW1NR-9C:GW1NR-LV9QN88PC6/I5 --pins` | Select the exact Gowin revision if the same printed code describes several dies. An explicit package must agree with the part. |
| `fpgaflow devices --device XC7Z020 --pins CLG400` | List the [Zynq programmable logic](setup.md#spartan-7-kintex-7-and-zynq-7000) pins. Spartan-7 and Kintex-7 use the same syntax. |
| `fpgaflow devices --device XC7A12T --pins CPG238` | List user I/O pins and bank numbers as tab-separated columns. The lookup works offline. With a full part number use `fpgaflow devices --device XC7A12TCPG238-1 --pins`. Builds for XC7A12T, XC7A15T, XC7A25T and XC7A75T require the [LogicRook router](setup.md#artix-7-with-openxc7). |
| `fpgaflow devices --device 5CEBA4F23C8 --pins` | List the allowed fabric pins for a [Cyclone V](../../results/cyclonev/README.md) part. |
| `fpgaflow devices --device LCMXO3L-640E-6MG121I` | Check the exact [Lattice order code](../../results/lattice-parts/README.md) before building. |
| `fpgaflow devices --family ecp5 --long` | Inspect supported targets. Use `--device LFE5U-25F` or `--status checked` for a narrower search. |
| `fpgaflow db list` and `fpgaflow db path` | Inspect data availability and per-user location |
| `fpgaflow db install ecp5` | Install one pack. Accepts additional families or `all`. For offline use see [setup](setup.md#install-chip-data). |
| `fpgaflow db remove ecp5` | Remove a user-installed pack. Projects depending on it may need a reinstall. |
| `fpgaflow lint fir_ecp5/fir.v` | Check named HDL files with the installed frontend |
| `fpgaflow constraints fir_ecp5/pins.lpf --to pcf -o copy.pcf` | Translate to a separate file. Use `--from` to override input format detection. |

## Synthesize for a device
<!-- topics: cli devices projects -->

Choose **Synthesis and bitstreams…** from Studio’s project menu to try a different family without changing your build target. In the native CLI, pass HDL files or a project directory. For example, to try Spartan-6 on an existing project named `lab-basys`, run

```sh
fpgaflow devices --family synth
fpgaflow synth lab-basys --device XC6SLX9 -o mapped-basys
```

Choose a new or empty output directory. Open `synth.json` for the mapped netlist, `synthesis.json` for top-level cell counts and `synth.log` for tool messages. Mapping does not check pin assignments, timing, capacity or equivalence. See the [synthesis guide](../../results/synthesis/README.md) for the supported families and limits.

## Build with open tools
<!-- topics: cli devices projects -->

Choose **Synthesis and bitstreams…** and select **Open bitstream tools**. Pick a target, click **Build with** for its open toolchain and confirm the exact part and pins. The [open implementation guide](../../results/native/README.md) lists required software and checks for each family. Some builds use WSL on Windows. These routes require no vendor installation.

```sh
python scripts/native_tools.py check --cli PATH_TO_FPGAFLOW
python scripts/native_tools.py install lc4k --cli PATH_TO_FPGAFLOW
fpgaflow devices --status native --long
fpgaflow build --native --device XC9572XL-VQ44 --top top --constraints results/open-pld/xc9572xl-vq44.pcf results/open-pld/top.v -o xc9500-test
fpgaflow build --native --device LC4032V-5TN44C --top top --constraints results/open-lc4k/t44.pcf results/open-lc4k/top.v -o lc4k-test
fpgaflow build --native --device ATF1502AS-10JU44 --top top --constraints results/open-atf15/plcc44.pcf results/open-atf15/top.v -o atf-test
fpgaflow build --native --device 5M240ZT100C5 --top counter --constraints results/open-maxv/counter.pins results/open-maxv/counter.v -o maxv-test
fpgaflow build --native --device XC2S50-TQ144 --top top --constraints results/open-virtex/xc2s50-tq144.pcf results/open-virtex/top.v -o spartan2-test
fpgaflow devices --device XC6SLX9
fpgaflow build --native --device LFD2NX-17-8MG121C --top top --constraints results/open-lattice/counter.pdc results/quartus/counter.v -o certus-run
```

Choose up to eight seeds with `--seeds` on Certus-NX, Spartan and EOS-S3. Spartan also accepts `--opt-goal speed`, `area` or `fast` and `--effort normal` or `high`. To repeat placement seed 3, use `--seed 3 --seeds 1` with the original synthesis settings. The default startup clock is `Cclk`. Use `--startup-clk JtagClk` or `--startup-clk UserClk` when required by your board. Add `--prom-bin` to export the raw configuration payload alongside `design.bit`. See the [Spartan setup guide](../../results/open-spartan/README.md) for examples.

CPLD targets with data sheet timing accept `--freq MHz` as a clock target. The build stops without an image when the estimate misses it. This covers XC9500, XPLA3, ispMACH 4000, CoolRunner-II, MAX, MAX II and MAX V.

Some families accept an I/O standard in the PCF, for example `set_io -io_std LVCMOS33 led 40`. CoolRunner-II and Virtex-7 pads use LVCMOS18 without it, Virtex-4, Virtex-5 and Virtex-6 use LVCMOS25, Spartan-3, the larger Spartan-6 parts and Virtex-II use LVCMOS33. Choose the standard that matches the bank voltage of your board. The [family pages](../../results/native/README.md) list the choices.

File names in `` `include ``, `$readmemh` and `$readmemb` count from the folder of the source that contains them, then from the folders of the other sources. This works for all open routes that run natively on Windows. The [open implementation guide](../../results/native/README.md) names the exceptions.

Use `--extra FILE` for an EOS-S3 memory file or local include. If a design initializes block RAM, the build also writes `<top>_ram.mem`. The image does not contain that data, so your Cortex-M4 firmware has to load it.

Only build sources you trust. Most builds simulate your HDL as a check, and HDL can write files anywhere you can, for example with `$fopen`. In the Linux flow a check can use Verilator, and there `$c` in the HDL can also run programs.

The example uses arbitrary pins for a software test. Do not load it on a board. A successful export returns code 3 and labels the image **Unverified**. Use the ordinary build command for standard project targets including GateMate A2 and Gowin.

## Build a bitstream with external tools
<!-- topics: cli devices projects -->

Open a project and choose **Synthesis and bitstreams…**. Select **External bitstream tools**, search by model or order code, then select **Build with** for the tool you have installed. Choose an exact part, check the top module and attach the constraints for your board. Only open trusted inputs. Vendor projects and constraints can execute Tcl.

In the native CLI, try the [Intel counter](../../results/quartus/counter.v) and [example pin assignments](../../results/quartus/de10lite.qsf) with Quartus Prime and Python installed. Run from a checkout or the release’s handbook directory.

```sh
fpgaflow devices --status external
fpgaflow help bitstream
fpgaflow bitstream results/quartus/counter.v --device 10M50DAF484C7G --top top --constraints results/quartus/de10lite.qsf --clock clk --freq 50 --io-standard "3.3-V LVTTL" -o counter-run
```

Exit code **3** means an unverified image was produced. Check `bitstream.json`, pin assignments, timing reports and warnings before using it. Export to a new or empty directory. This operation leaves the normal build and programmer unchanged. The [driver guide](../../results/bitstreams/README.md) lists the required tools, limitations and tests for each family. Only Quartus and QuickLogic EOS-S3 have real image results. All other external drivers are experimental.

## List boards and create a project
<!-- topics: boards cli processors -->

Run the following with the CLI on your path. Replace the directory with an unused location.

```text
fpgaflow boards --popular
fpgaflow boards --virtual
fpgaflow boards
fpgaflow boards --create basys3 lab-basys counter
fpgaflow boards --create kc705 lab-kc705 uart vhdl
fpgaflow boards --create icestick lab-scope scope
fpgaflow boards --create ice40hx8k lab-rv riscv
fpgaflow build lab-basys --seeds 1
```

The popular list shows repository counts for 50 board lines. Use **boards --virtual** for every named panel and the generic FPGA. The hardware column distinguishes presets, previews and simulation-only models. Open **Virtual FPGA** in Studio and search for the same ID. Use the Top 50 tab to get there from New project. The plain list contains usable preset IDs. Choose blinky, counter, pwm, uart or empty. Optionally add verilog (default), systemverilog or vhdl after the template. UART needs a mapped transmit pin. The additional scope template also requires that pin and generates Verilog only. The [riscv template](projects.md#run-firmware-without-a-board) targets ice40hx8k and generates Verilog with C firmware. Open the folder in Studio to edit the generated files. You can also [run demo.v on a virtual board](simulation.md#try-a-virtual-board).

## Build a block diagram
<!-- topics: ip cli -->

Use new output filenames. The CLI and [Studio Diagram tab](design.md#wire-a-block-diagram) share validation rules and the same exporter.

```text
fpgaflow graph --example counter.json
fpgaflow graph --check counter.json
fpgaflow graph --export counter.json graph_top.v
```

The Verilog contains graph_top and its dependencies. Use a board wrapper for physical clocks, resets and pins. The [integration test](../../tests/ip/check_graph.py) compares the example with a reference and builds a Basys 3 wrapper.

## Export IP from the library
<!-- topics: ip cli -->

```text
fpgaflow ip
fpgaflow ip decoder
fpgaflow ip --export quadrature_decoder my-decoder
fpgaflow ip --export-pipelined fir_smoother fast-filter
fpgaflow ip --export-all my-library
```

Exports create new directories. Each file contains one editable Verilog module. Defaults match the Studio Library preview. The pipelined export works for population_count, fir_smoother and signed_product. It adds one clock of latency. Bulk export uses the defaults. Use [IP cores](design.md#add-a-core-or-a-memory-image) for parameter changes, then simulate the configured instance with your own clock and inputs.

## Repeat the FIR build
<!-- topics: cli build objectives cache export verification -->

Run from the parent of the copied `fir_ecp5` folder or from `designs` in the source tree. Choose a fresh output directory. A subsequent export to the same directory can update files.

```sh
fpgaflow lint fir_ecp5/fir.v
fpgaflow sim fir_ecp5 --vcd fir.vcd
fpgaflow build fir_ecp5 --objective balanced --effort default -o out
```

Open `fir.vcd` in Studio. For the implementation check `out/flow.json`, `out/design.bit`, `out/best.log`, `out/check.log` and `out/formal.log`. Inspect the verdict. Rerun the same build to check reuse, then add `--rebuild` to require a fresh run. To sweep objectives use separate output folders and identical seeds and clock constraints.

| Build options | Effect |
|---|---|
| `--device`, `--package`, `--top`, `--freq` | Supply target details or override project values. Frequency is in MHz. With a source list specify a device. |
| `--constraints FILE` | Supply additional physical or timing constraints. Can be repeated. Avoid duplicate assignments. |
| `--objective MODE` | Native optimization setting for [ECP5](build.md#choose-an-ecp5-objective), [Xilinx 7-series](build.md#choose-an-artix-7-objective) or [Gowin](build.md#choose-a-gowin-objective). Xilinx 7-series and Gowin support `fast-build`. |
| `--effort fast`, `default`, `high` or `--seeds N` | Set the trial budget. A manual count overrides effort. |
| `--auto-pins` or `--allow-unconstrained` | Permit a trial without a complete reviewed physical pinout. Keep the image off hardware. |
| `--no-formal` or `--no-check` | Skip formal only or both checks. A successful implementation with skipped checks is unverified. |
| `--out DIR` or `-o DIR`, `--quiet` or `-q` | Export the available results, or reduce terminal output to the summary. |

## Run a specific simulation
<!-- topics: cli simulation waveforms -->

For [the counter exercise](projects.md#write-a-self-checking-test) use `fpgaflow sim counter --vcd count.vcd` from the parent folder. Automatic discovery finds the single testbench. Check for `PASS` and that the VCD exists. A generated-stimulus run can exit successfully without validating any expected value.

When using `--tb`, pass the design source files separately and give an absolute path to a testbench outside that list. In this version a relative explicit testbench can fail in the simulation working directory. Naming a directory and also naming a testbench it contains can compile the same module twice.

For VHDL use `--vhdl --top-tb ENTITY --stop 100us`. For a routed Verilog model use `--post BUILD_DIR` with a working directory containing `post_pnr.v`. `--timeout S` limits wall time, default 600 seconds. Zero removes that limit. `--vcd FILE` copies a waveform when available. Verify the destination independently in automation.

## Capture with the live analyzer
<!-- topics: analyzer cli -->

List the signals, describe the probes in [scope.json](simulation.md#edit-the-settings-as-text) and make a debug build. Replace COM5 with your port. The analyzer has not been tested on a physical board.

```text
fpgaflow scope signals lab-rv
fpgaflow build lab-rv --scope -o lab-rv-debug
fpgaflow scope ports
fpgaflow scope capture lab-rv --port COM5 -o first.vcd
fpgaflow scope capture lab-rv --port COM5 --trigger core.mem_valid=f --pre 100 -o second.ffs
```

Load the image from the output folder before the first capture. **capture** starts with the trigger in scope.json, and **--trigger** and **--pre** replace parts of it without a build. **--now** does not wait for the trigger. The output ends in .vcd or .ffs, and an existing file is never replaced. **--raw** decodes bytes that another program recorded from the analyzer.

| Code of scope capture | Meaning |
|---|---|
| 0 | The capture was saved. |
| 1 | No capture before the timeout, or a problem with the port or the board. |
| 2 | Refused, for example because of unknown probes or an existing output file. |
| 130 | Cancelled with Ctrl+C. |

## Build and load a system
<!-- topics: system cli -->

These commands do the same work as the [System page](system.md). Replace COM5 with your port. No physical board has been used to test them.

```text
fpgaflow system new ice40hx8k lab-system
fpgaflow sim lab-system
fpgaflow build lab-system -o lab-system-out
fpgaflow system compile lab-system
fpgaflow system load lab-system --port COM5 --console
```

Load the image from the output folder into the FPGA before the first **load**. After that, a changed program needs only **load**. It compiles the program first. With **--console** it shows what the program prints and sends each line that you type. **--timeout** ends it after that many seconds. **fpgaflow scope ports** lists the ports.

Run **generate** after a change in [system.json](system.md#describe-a-system-as-text). It writes the Verilog, the C header and the pins again. **sim** and **build** stop if you forget it. A generated file that you changed stops **generate** and **build**. Add **--replace-edited** to **generate** if you do not need your changes. **new** with **--empty** creates a system with one GPIO for the LEDs.

**compile** uses the first C compiler for RISC-V that it finds. **--cc** names another one.

| Code of system commands | Meaning |
|---|---|
| 0 | Done, or the program ended with code 0. |
| 1 | The program ended with another code, stopped at an error or did not end in time, or the board failed. |
| 2 | Refused, or there is no compiler. |
| 4 | The program has errors. |
| 130 | Cancelled with Ctrl+C. |

## Interpret build exit codes
<!-- topics: cli verification reports -->

| Code | Build outcome | Action in automation |
|---|---|---|
| 0 | Verified | Retain the report and confirm expected output files. |
| 1 | Check failure or timing miss | Fail the regression. Preserve diagnostics. |
| 2 | Request refused | Check arguments, project, device and prerequisites. |
| 3 | Built with incomplete verification or timing | Keep separate from verified artifacts. |
| 4 | Build or export failed | Check the first tool error, output permissions and available space. |

Read the code immediately after the process returns using `$LASTEXITCODE` in PowerShell or `$?` in a POSIX shell. This table is for **build**. Simulation, lint and doctor have their own success conditions.
