# Build with open tools

In Studio, open **Synthesis and bitstreams** and select **Open bitstream tools**. Search by model or exact code, choose the open implementation, and confirm the part and pins. The normal project target stays unchanged. These extra routes use open tools and never fall back to a vendor installation.

In the native CLI, list models with `fpgaflow devices --status native`. Add `--long` for exact targets, or use `fpgaflow devices --device XC6SLX9` to see the open and optional vendor routes side by side. Run `build --native` or `bitstream --native` with an exact device code, or give a base model and `--part CODE`. The list is an additional view of the catalog. Some devices also have synthesis and external drivers. The default listing assigns 384 models to the native category and keeps 150 in the external category, including EOS-S3. The native filter shows all 534 models. The 4,846 targets cover 533 of these models, excluding the existing EOS-S3 aliases.

| Route and setup | Parts with software builds | Image | Scope |
|---|---|---|---|
| [Altera MAX](../open-intel/README.md) | 419 MAX 3000A and 7000 series codes | POF | Shared and parallel expanders, clock enables, two readback models and bidirectional simulation, data sheet timing estimates for 402 codes |
| [Altera MAX II and MAX V](../open-maxv/README.md) | 60 MAX II and 78 MAX V targets | POF | Register chains, carry chains and shared clock enables, decoded logic proof and simulation, handbook timing estimates |
| [Lattice ispMACH 4000](../open-lc4k/README.md) | 404 orders across 27 layouts | JEDEC | Four independent clocks, local truth tables, buried registers and bidirectional pads, data sheet timing estimates |
| [Xilinx XC9500, XL and XV](../open-pld/README.md) | 19 original, 22 XL and 14 XV model and package pairs | JEDEC | Global enables, control and product-term sharing, decoded logic, data sheet timing estimates |
| [Xilinx XPLA3](../open-xpla/README.md) | 22 CoolRunner model and package pairs | JEDEC | Physical pad constraints, local macrocell checks, data sheet timing estimates |
| [Fixed-output PAL16 and PAL20](../open-pal/README.md) | 302 orders across eight layouts | JEDEC | Active-low outputs, fixed register banks, independent sample decode, data sheet timing where the grade is listed |
| [Microchip ATF15xx](../open-atf15/README.md) | 114 ATF1502 and ATF1504, 55 ATF1508 | JEDEC | Asynchronous controls, multiple clocks, buried logic and bidirectional pads, data sheet timing where the grade is listed |
| [Lattice GAL, AMD PALCE and Microchip ATF](../open-gal/README.md) | 707 codes across nine GAL-compatible layouts and 14 packages | JEDEC | Physical pins, tri-state enables and exhaustive logic readback, data sheet timing where the grade is listed |
| [CoolRunner-II](../open-xc2c/README.md) | 100 targets including 16 automotive and 22 CV or bare-die variants | JEDEC | Own fitter without WSL. Clock enables, latches, dual-edge registers, clock divider, pad options per pin, decoded logic, data sheet timing estimates. Commercial availability of the CV and bare-die targets is unconfirmed |
| [Certus-NX](../open-lattice/README.md) | 49 LFD2NX-9, -17 and -28 codes | BIT | Bidirectional I/O, multiple initialized single-clock RAMs, 18×18 multipliers and frame checks, estimated timing |
| [Spartan-3E up to XC3S1200E, and Spartan-6 LX4, LX9, LX16 and LX45](../open-spartan/README.md) | 81 codes | BIT, optional BIN | All user pins on 42 of 47 packages. XC timing estimates and two CRCs per image |
| [Spartan-II, Spartan-IIE and Virtex](../open-virtex/README.md) | 60 device and package pairs across 16 devices | BIT | Logic, carry chains, four global clocks and LVTTL pads. Readback proof. No block RAM, DLL or timing |
| [Spartan-3, 3A, 3AN, 3A DSP and XC3S1600E](../open-spartan3/README.md) | 91 device and package pairs across 36 devices, 25 pairs automotive | BIT | Logic, carry chains, block RAM, multipliers, eight global clocks and LVCMOS33 or LVCMOS25 pads. Readback proof. No timing |
| [Other Spartan-6](../open-spartan6/README.md) | 91 device and package pairs across 29 models: LX25 to LX150, T and low-power L models, 11 pairs automotive and 22 defense grade | BIT | Carry chains, block RAM, multipliers, up to 16 clocks, LVCMOS33 or LVCMOS25 pads. CRC and readback. No timing |
| [Virtex-II and Virtex-II Pro](../open-virtex2/README.md) | 57 device and package pairs across 20 devices | BIT | Logic, carry chains, block RAM, multipliers, global clocks and LVCMOS33 or LVCMOS25 pads. Readback proof. No processor, transceiver or timing |
| [XC2000, XC3000, XC4000, XC5200 and Spartan](../open-xc4k/README.md) | 489 device and package pairs, 1,052 order codes | Raw serial stream | Multiple clocks, tri-state pads, and carry chains and 16x1 RAM on XC4000 and Spartan. Logic delays only, for some speed grades |
| [PAL10 to PAL20, PEEL and Signetics FPLA](../open-spld/README.md) | 284 orders across 25 layouts | JEDEC | Polarity, XOR and asynchronous registers, exhaustive logic readback, published delays where a data book lists them |
| [Virtex-5](../open-virtex5/README.md) and [Virtex-4](../open-virtex4/README.md) | 41 Virtex-5 and 29 Virtex-4 device and package pairs, all 43 commercial models of the database | BIT | Carry chains, block RAM, multipliers, up to two clocks, LVCMOS25 or LVCMOS33 pads. Frame ECC, CRC and readback. No timing |
| [Virtex-6](../open-virtex6/README.md) | 84 device and package pairs across 36 models, 28 pairs defense grade | BIT | Carry chains, block RAM, multipliers, optional wide multiplexers, up to two clocks, LVCMOS25 pads. Frame ECC, CRC and readback. No timing |
| [Virtex-7 without XC7VX485T](../open-virtex7/README.md) | 32 device and package pairs across 10 models, 9 pairs defense grade | BIT | Carry chains, block RAM, multipliers, optional wide multiplexers, two clocks, LVCMOS18 pads, or LVCMOS25 and LVCMOS33 on HR banks. Frame ECC, CRC and readback. No timing |
| [iCE65](../open-ice65/README.md) | 50 codes across four devices | Raw SRAM image | Logic, carry chains, registered and bidirectional pads and block RAM. No timing |
| [GreenPAK4](../openfpga/README.md) | SLG46140V, SLG46620V and SLG46621V | Indexed ASCII | All three have D flip-flops and a separate logic decoder |
| [Cyclone IV E](../open-ep4/README.md) | 5 EP4CE22F17 codes | RBF | Up to 160 registers in ten LABs, measured DE0-Nano groups of up to 20 pins, combinational and registered outputs, no timing |
| [Cyclone 10 LP](../open-intel/README.md) | 4 10CL016YU256 codes | RBF | Small logic on fixed Vidor pins, CRCs, simulation and equivalence |
| [XC7VX485T with OpenXC7](../open-xc7/README.md) | 20 XC7VX485T and 8 XQ7VX485T targets | BIT | Up to two independent differential IBUFDS clocks or combinational logic. All grades use the -2 timing model |
| [QuickLogic EOS-S3](../quicklogic/README.md) | F4PGA route for PD64, PU64 and WR42 | BIT | Block RAM, multipliers, register initial values and bidirectional pads, setup and hold checks, or `--no-clock` for combinational designs. Firmware must load initial RAM contents from a separate file |

The regular build command handles these additional catalogs separately.

- MachXO has 939 orders including [59 MachXO3LF orders](../open-lattice/machxo.csv), [15 MachXO2 and MachXO3D orders](../open-lattice/extra.csv) and [50 WLCSP shipping codes](../open-lattice/orders.csv). ECP5, MachXO and Nexus together have 1,316 orders.
- iCE40 accepts [112 published order codes](../open-lattice/orders.csv). The [package sweep](../open-lattice/ice40-engineering.csv) also covers engineering names.
- The 728 regular 7-series targets include [191 XA/XQ and 96 industrial variants](../open-xc7/qualified.md). Gowin supports [460 revision-specific targets](../gowin/README.md) across 363 printed codes.

Package, temperature, shipping and speed variants can use the same die and image. These totals count selectable targets.

The [18 additional automotive codes](../open-lattice/automotive.csv) for LAE5U, LAE5UM, LAMXO3LF, LIFCL and LFD2NX use the regular build path. They passed routed checks on matched industrial dies. Timing remains an industrial estimate.

For regular project targets including [GateMate A1 and A2](../gatemate/README.md), [Gowin](../gowin/README.md) and [Cyclone V](../cyclonev/README.md), use `fpgaflow build` directly. These have separate routed checks. Gowin can use locally generated graphs with `FPGAFLOW_GOWIN_NATIVE=1`. GateMate requires open OSS CAD Suite tools and an explicit CCF for A2.

## Check and install the software

Run [native_tools.py](../../scripts/native_tools.py) from the checkout or release handbook. Python 3.12 or 3.13 is recommended on the host. Use the installed CLI path so the helper can locate the bundled toolchain. On Windows the last five kits use Linux under WSL. The Virtex-7 kit uses both Windows and WSL. Install the system prerequisites in the relevant environment first.

```sh
python scripts/native_tools.py check --cli PATH_TO_FPGAFLOW
python scripts/native_tools.py install spartan cyclone4 --cli PATH_TO_FPGAFLOW
python scripts/native_tools.py test spartan cyclone4 --cli PATH_TO_FPGAFLOW
```

Omit the kit names to select all thirteen. The installer skips ready kits. It downloads the pinned external tools or builds them locally. The check command inspects the files and tool versions without downloading anything. The test command compiles actual examples, including a MAX 7000E bidirectional bus and EOS-S3 hard RAM, multiplier and LUT ROM designs. Studio and the CLI compare the part number and image checksum with the driver report before offering an export. Use `fpgaflow doctor` as well for the regular device families, including Gowin, Cyclone V and GateMate.

| Kit | Software needed before setup |
|---|---|
| `lc4k` | Native Yosys, Git, Python and Zig 0.17.1. Setup can use pip to obtain a temporary compiler |
| `gal`, `nexus` | Native LogicRook toolchain with Yosys. `gal` covers the PLDs, ATF1502 and ATF1504, XC9500, XPLA3, CoolRunner-II, iCE65, XC2000 to XC5200, Spartan, Spartan-II, Spartan-3, Spartan-6 LX25 to LX150 and Virtex to Virtex-7. `nexus` adds the Nexus router and Oxide packer for Certus-NX |
| `maxv` | Native Yosys, Icarus Verilog and vvp for MAX II and MAX V |
| `atf1508` | Linux Git, Make, C compiler, Yosys and Icarus Verilog. The `gal` kit covers ATF1502 and ATF1504 directly |
| `xc7` | [Regular OpenXC7](../../scripts/install_openxc7.py) on a supported host. The helper installs the pinned distribution |
| `cyclone4` | Bundled Yosys with ABC. The helper downloads the exact DE0-Nano archive and checks its digest |
| `virtex7` | Python zstandard, CMake, Ninja, C++ compiler, Boost and Eigen as covered by the [Virtex-7 instructions](../open-xc7/README.md) |
| `spartan` | Git, Node.js and npm for the [Silinx setup](../open-spartan/README.md) |
| `openfpga` | Linux Git, C++, CMake, Rust, Cargo, json-c headers and a Yosys with the legacy GreenPAK and CoolRunner passes. Ubuntu 24.04 Yosys 0.33 worked |
| `max`, `cyclone10` | Linux Git, Yosys and Icarus Verilog. Cyclone 10 also needs a C++ build environment, CMake, Ninja, Make and Yosys 0.66 or newer. Put a recent Yosys in the Intel prefix's `bin` to keep the legacy version for OpenFPGA |
| `quicklogic` | Linux x86-64, Python 3 and the [F4PGA installer prerequisites](../quicklogic/README.md) |

## Family-specific options

- On Certus-NX, Spartan and EOS-S3, `--seeds 1` through `--seeds 8` try multiple placements and keep the best timing result. Automatic mode retries Certus-NX timing misses. Clockless Certus-NX designs are accepted when no sequential logic is present.
- On Spartan, select `--opt-goal speed`, `area` or `fast` in the CLI or choose the corresponding Studio option. Use `--effort high` for the higher effort search. Choose the configuration startup clock with `--startup-clk` and select `--prom-bin` for the raw binary. See the [Spartan guide](../open-spartan/README.md) for all options and the [multi-seed benchmark](../open-spartan/optimization_benchmark.csv) for measured timing estimates. The [single-seed CLI sweep](spartan.csv) used [top.v](../open-spartan/samples/top.v) and [counter_core.v](../open-spartan/samples/counter_core.v) with each listed UCF, `--top top --seeds 1` and default speed optimization. All 12 images matched both configuration CRCs. For each of the four Spartan-6 package pairs, the -2 and -3 grades produced identical bytes and different estimated clock rates.
- On Spartan-6 LX4 to LX16 and LX45, the packer handles dynamic carry-in conflicts and supports additional clock sources. Area mode combines LUTs where possible. In the [focused Spartan tests](../open-spartan/README.md), the ALU and CRC example used 44 slices with this option and 48 at the speed setting. Spartan-3E also supports gated global clocks.
- On Cyclone 10 LP, the mapper tries up to eight placements. Small memories and multipliers use logic resources. Three added grades share the C8G image geometry, with no timing estimate.
- On EOS-S3, add local headers or memory tables with repeated `--extra FILE`. In Studio use **Include and memory files**. Base names must be unique. The files are available by name in the private Linux workspace. When a design initializes block RAM, the build also writes `<top>_ram.mem` and a note, because the image has no RAM contents. Cortex-M4 firmware has to load that file.
- The MAX II and V fitter compares regular LUTs with dedicated carry and clock-enable implementations. The [arithmetic example](../open-maxv/README.md) used 77 cells with the new mapping and 135 with regular logic. Timing estimates use the handbook tables.
- Spartan-3, the larger Spartan-6 parts, Virtex-II, Virtex-4 to Virtex-7 and CoolRunner-II accept `set_io -io_std STANDARD PORT PIN` in the PCF. CoolRunner-II pads use LVCMOS18 without it, so a board with 2.5 V or 3.3 V pads must set the standard. The family pages list the choices. For a Spartan-3A or 3A DSP board with 3.3 V on VCCAUX, add the line `set_vccaux 3.3`.
- On Spartan-3, the larger Spartan-6 parts, Virtex-II and Virtex-4 to Virtex-7, memories and products use block RAM and multipliers as far as the device has them. The rest becomes logic. A memory reads its start contents from an `initial` block or from a file with `$readmemh` or `$readmemb`.
- File names in `` `include ``, `$readmemh` and `$readmemb` count from the folder of the source that contains them, then from the folders of the other sources. The Linux routes do not support them, except EOS-S3 with `--extra`.
- The GAL fitter tries both polarities and minimizes products and literals separately for each output. The Cyclone IV fitter uses dedicated carry chains for compatible arithmetic. Virtex-7 uses LUT arithmetic for the tested clock path.

Windows builds give every Yosys run its own temporary folder. Two runs that share one can pick the same file names and mix their logic. If you call Yosys yourself, set `TEMP` and `TMP` to a separate folder for each parallel run.

The [70 native examples](smoke.csv) cover the twelve kits with open bitstream drivers. On 2026-12-25 they were built from the staged handbook with the release CLI. Every image matched the part and SHA-256 in its report. The recorded hash prefixes identify that run. Some image formats embed build metadata, so a rebuild can have a different hash. The two XC7VX485T images contain the time of the build.

The [CLI JEDEC regression](../../tests/nextpnr/test_open_jedec_cli.py) rebuilds all 55 XC9500, 22 XPLA3, 302 fixed-output PAL, 707 GAL-compatible, 114 ATF1502/1504, 284 small PAL, PEEL and FPLA, and 100 CoolRunner-II examples through the embedded drivers and compares the images with the published SHA-256 values. Run `python tests/nextpnr/test_open_jedec_cli.py --cli PATH_TO_FPGAFLOW` to repeat it. Include `--lc4k PATH_TO_KIT` to compare the 404 ispMACH examples too.

The [feature regression](../../tests/nextpnr/test_open_features_cli.py) checks 33 builds through the embedded drivers. On 13 more parts it writes one tri-state function in several ways and requires equal images. It also rejects conflicting drivers, unsupported forms of `z`, a wrong PAL clock and an assignment to a dedicated power-down pin. It covers PAL, PALCE, XPLA3, buried registers, asynchronous controls, multiple clocks, a bidirectional bus, all three XC9500 families, combinational Cyclone IV outputs, and Certus-NX I/O, initialized RAM and multiplication. Run `python tests/nextpnr/test_open_features_cli.py --cli PATH_TO_FPGAFLOW` after installing the `gal`, `lc4k`, `cyclone4` and `nexus` kits.

## High-impedance values

The routes on this page share one rule for `z`: a pin floats exactly where the source says so. The `z` may come through a choice, a nested choice, a `case`, a default, part of a word, a constant, a latch, a register or several drivers on one net. A register that can hold a `z` becomes two, one for the value and one for the enable. A tri-state bus inside the design becomes ordinary logic, and its value is undefined while nothing drives it.

**Rebuild older images of such designs.** Until 2026-12-24 a `z` in one of these forms could end up as a driven 0 without a message, so the pin drove where it should float. A plain `assign y = enable ? value : 1'bz` was not affected.

These are refused:

- `notif0`, because Yosys inverts its enable. Write `bufif0` with an inverted input.
- A `z` that goes through a shift, an index or a memory.
- A `z` driver next to a driver that is always on.
- A register that can hold a `z` on an `inout` that the design reads back.
- Tri-state pins on Cyclone IV E and Cyclone 10 LP, whose routes have none. Buses inside the design still work there.
- On ATF1508ASV and ASVL, an output enable that comes from logic. AS and ASL accept it.
- On EOS-S3, a constant `z` on a net with other drivers, because its toolchain has an older Yosys.

The [unit tests](../../tests/nextpnr/test_open_tristate.py) and [600 random designs](../../tests/nextpnr/fuzz_open_tristate.py) compare the result with the source in simulation, including every floating value.

## Setup and examples

Use Python 3 and install only the open tools for the target you need. Follow the linked family pages for exact versions. Run these examples from the checkout or the release handbook with the native CLI on PATH. Use trusted sources and constraints, and a fresh output directory. The examples are for software tests only.

```sh
fpgaflow build --native --device LFD2NX-17-8MG121C --top top --constraints results/open-lattice/counter.pdc results/quartus/counter.v -o certus-test
fpgaflow build --native --device XC2C32A-6-VQ44 --top top --constraints results/openfpga/coolrunner.pcf results/openfpga/xor.v -o cpld-test
fpgaflow build --native --device XC9572XL-VQ44 --top top --constraints results/open-pld/xc9572xl-vq44.pcf results/open-pld/top.v -o xc9500-test
fpgaflow build --native --device LC4032V-5TN44C --top top --constraints results/open-lc4k/t44.pcf results/open-lc4k/top.v -o lc4k-test
fpgaflow build --native --device ATF1502AS-10JU44 --top top --constraints results/open-atf15/plcc44.pcf results/open-atf15/top.v -o atf-test
fpgaflow build --native --device 5M240ZT100C5 --top counter --constraints results/open-maxv/counter.pins results/open-maxv/counter.v -o maxv-test
fpgaflow build --native --device EPM3064ATC44-10 --top ctr --constraints results/open-intel/ctr.tsv results/open-intel/ctr.v -o max-test
```

- Cyclone IV E uses `kit.tgz` in `%LOCALAPPDATA%\LogicRook\open-ep4` on Windows. Specify its directory with `--tool` or `FPGAFLOW_OPEN_EP4` elsewhere.
- Certus-NX uses the native Nexus toolchain. Spartan uses Node.js and the Silinx installation. Virtex-7 uses OpenXC7 with a Linux router. On Windows the default installation folders for the latter two are `%LOCALAPPDATA%\LogicRook\silinx` and `%LOCALAPPDATA%\LogicRook\open-v7`. Override them with `--tool`, `FPGAFLOW_SILINX` or `FPGAFLOW_OPEN_V7`.
- For OpenFPGA, ATF1508, MAX 3000 and 7000, Cyclone 10 LP and EOS-S3 the CLI runs Linux tools, using WSL on Windows. The default distribution is `Ubuntu-24.04`. Set `FPGAFLOW_WSL_DISTRO` to change it. Use an absolute Linux path for `--tool`. OpenFPGA defaults to `~/.local/share/logicrook/openfpga-r3`, ATF1508 to `~/.local/share/logicrook/atf1508`, MAX 3000 and 7000 and Cyclone 10 LP to `~/.local/share/logicrook/open-intel`. Override with `FPGAFLOW_OPENFPGA`, `FPGAFLOW_ATF1508` or `FPGAFLOW_OPEN_INTEL`. EOS-S3 defaults to `~/.local/share/logicrook/quicklogic`. Set `FPGAFLOW_QUICKLOGIC` for another location.
- For each additional route, exit code **3** with `Unverified image` means an image was generated. `bitstream.json` records the part, file name, size, SHA-256 and limitations. Tests differ by family. No board was programmed, and Studio will not program these exports. Check clocks, voltage, pin assignments and startup behavior separately. Never load the sample images onto hardware.
- After installing all the tools, run [the CLI smoke test](../../tests/nextpnr/check_native_cli.py) with `--cli PATH`. Use `--only CODE` to test one installation.
