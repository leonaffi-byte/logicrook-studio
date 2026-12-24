# Virtex-7 with open tools

The [driver](../../scripts/open_xc7.py) builds unverified bitstreams for **28 exact VX485T targets**. The five XC7VX485T packages support `-1`, `-2`, `-2L` and `-3`. The XQ7VX485T packages RF1761 and RF1930 support `-1I`, `-1M`, `-2I` and `-2L`. See [qualified 7-series builds](qualified.md) for 287 additional Artix, Spartan, Kintex and Zynq targets in the regular CLI. The [OpenXC7 database](https://github.com/openXC7/database-virtex7/releases/tag/device-db-2026-07-14) provides the XC7VX485T die, IDCODE 0x03687093, and the FFG1761-2 routing reference. No Vivado, vendor IP or proprietary router is required. Other Virtex-7 dies remain outside this flow.

**All grades use the same routing and timing data.** The bitstream identifies the requested part. A passing frequency estimate does not establish timing closure on that speed grade.

| Package | Fabric bonds | Differential clock pairs | Example clock + / − | Enable | LED |
| --- | ---: | ---: | --- | --- | --- |
| [FFG1157](counter-ffg1157.xdc) | 600 | 24 | AJ22 / AK22 | AK28 | AL31 |
| [FFG1158](counter-ffg1158.xdc) | 350 | 12 | AL10 / AM10 | J24 | F24 |
| [FFG1761](counter-ffg1761.xdc) | 700 | 28 | J25 / J26 | AJ32 | AJ33 |
| [FFG1927](counter-ffg1927.xdc) | 600 | 24 | AU13 / AV13 | AU30 | AW30 |
| [FFG1930](counter-ffg1930.xdc) | 700 | 28 | E3 / E2 | AR21 | AR23 |
| [RF1761](counter-rf1761.xdc) | 700 | 28 | J25 / J26 | AJ32 | AJ33 |
| [RF1930](counter-rf1930.xdc) | 700 | 28 | E3 / E2 | AR21 | AR23 |

The table counts bonded sites. Some routes or I/O settings still lack configuration data. The package examples use the same die sites for the [counter](counter.v). **Use these arbitrary assignments only in software. Do not program the examples onto a board.**

## Package translation and checks

The [catalog generator](../../scripts/open_xc7_catalog.py) cross-checks package and speed combinations against the pinned [Project Combine database](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/virtex7.txt) and OpenXC7's commercial part mapping. Project Combine lists the qualified RF packages separately. The generator checks the XQ and XC chip, interposer, IDCODE and bond IDs before admitting any XQ combination. RF1761 and RF1930 share BOND30 and BOND32 with FFG1761 and FFG1930 respectively. It checks all 700 FFG1761 fabric bonds for matching ball, bank and position within the bank, then joins each other bond to its physical site by bank and position. The derived [part list](../../lib/open_xc7.tsv) and [4,350 pin mappings](../../lib/open_xc7_pins.tsv) have content hashes in the driver.

The driver validates each XDC ball against the requested package and translates its site to the corresponding reference ball for the router. Review `pins.xdc` for your requested assignment, `router.xdc` for the reference assignment and `readback.json` for physical sites. The driver checks router site confirmations, validates the exact target header, payload length, sync and IDCODE, then compares the decoded image with the generated frames. Unbonded balls, unknown grades and failed checks prevent export.

## Install the kit

Use Python 3.12 or 3.13 with the `zstandard` package, on x86-64 Windows with WSL or x86-64 Linux. Install CMake, Ninja, GCC/G++, Eigen 3 and the Boost filesystem, thread, program-options and iostreams development packages in Linux. The default WSL distribution is Ubuntu-24.04. Set `FPGAFLOW_WSL_DISTRO` to select another. Keep the installation on a local disk accessible to Linux.

```powershell
python -m pip install zstandard
$env:FPGAFLOW_OPEN_V7 = Join-Path $env:LOCALAPPDATA 'LogicRook\open-v7'
python scripts/open_xc7_setup.py --prefix $env:FPGAFLOW_OPEN_V7
```

Choose a fresh directory. The [installer](../../scripts/open_xc7_setup.py) checks the archive hashes before extraction. It builds the [specific router revision](https://github.com/openXC7/nextpnr-xilinx/tree/b649145a8d9edec68d7d15dac1762c3a32d2adc7) matching the database. The newer router from the [December distribution](https://github.com/openXC7/distribution/releases/tag/2026-12-23) rejected that database format. We use its Project X-Ray conversion, frame writer and bitstream reader. This separate setup preserves the normal Artix, Spartan, Kintex and Zynq toolchain.

## Reproduce the software test

```powershell
python scripts/open_xc7.py --device XC7VX485TFFG1761-2 --top top --source results/open-xc7/top.v --xdc results/open-xc7/pins.xdc --out virtex-run --yosys toolchain/bin/fpgaflow-synth.exe
```

The [XOR design](top.v) uses the [test constraints](pins.xdc) for two inputs and one output. The input named `clk` is a combinational input. **The example pins are arbitrary test assignments. Never program the example onto a board.**

A Windows build using the bundled Yosys, the pinned router under Ubuntu 24.04 in WSL and native Windows X-Ray tools produced a 20,273,543-byte image. Three package sites matched the pin table. The driver compared all **88 set configuration bits** in the decoded bitstream to the generated frames, including their frame address, word number and bit index. None were missing or extra. The run used seed 1. There was no clock in the design and no timing claim. The [tests](../../tests/nextpnr/test_open_xc7.py) include an optional real build when `FPGAFLOW_OPEN_V7` is set. Set `OPEN_XC7_YOSYS` to the Yosys executable if needed.

## Use a dedicated differential clock

The [8-bit enabled counter](counter.v) instantiates an LVDS `IBUFDS` with `DIFF_TERM` and `IBUF_LOW_PWR` both set to `FALSE`. The [clock constraints](counter.xdc) put its positive input on E19 and negative input on E18. The enable and LED remain on AV34 and AY34. These assignments are software examples only. Do not program them onto a board.

```powershell
fpgaflow build --native --device XC7VX485TFFG1761-2 --top top --constraints results/open-xc7/counter.xdc results/open-xc7/counter.v -o counter-test
```

For the standalone script use the same arguments as the XOR example with `--source results/open-xc7/counter.v --xdc results/open-xc7/counter.xdc --out counter-test`. The default target is 20 MHz. A `create_clock -period` constraint on the positive input sets the target in nanoseconds. You may supply a plain clock name with `-name`. The script uses the stricter frequency if `--mhz` is also specified. The [100 MHz XQ example](counter-100mhz.xdc) shows a property dictionary and a 10 ns period. The driver expands the pin settings and passes the frequency to the router without executing Tcl.

```powershell
fpgaflow build --native --device XQ7VX485TRF1761-1I --top top --constraints results/open-xc7/counter-100mhz.xdc results/open-xc7/counter.v -o xq-counter
```

The XQ build used GCLK0 and matched 616 set bits at the requested 100 MHz. The standalone and embedded drivers produced the same payload after the synchronization word. A successful CLI export returns 3 and remains **Unverified**.

On the same Windows and WSL toolchain the counter routed with seed 1, passed the router's post-route estimate at 20 MHz, and produced a 20,273,543-byte image. All **629 set configuration bits** matched the generated frames. The export includes `readback.json` with the applied clock, frequency estimate and set-bit count. Run the [test suite](../../tests/nextpnr/test_open_xc7.py) with the environment variables above to rebuild both designs.

An additional 16-bit probe changed `[7:0]` to `[15:0]` and the LED tap from `count[7]` to `count[15]`. It passed at the same target, with **1,179 set bits** matched.

## Two independent differential clocks

The [two-counter example](dual.v) drives separate registers from E19/E18 and J25/J26 on FFG1761. The [constraints](dual.xdc) request periods of 10 and 20 ns. The router has a single frequency target, so both clocks must pass at 100 MHz. Give one period per positive input, or omit both to use a common frequency. The driver checks each named timing report, two distinct dedicated FASM paths and both input pass-throughs. It rejects paths between registers on different clocks, including transfers through enable and reset logic. This subset accepts flip-flops, LUTs, inverters, MUXF7/8 and ordinary data and clock buffers.

~~~powershell
fpgaflow build --native --device XC7VX485TFFG1761-2 --top top --constraints results/open-xc7/dual.xdc results/open-xc7/dual.v -o dual-test
~~~

The [recorded run](dual.csv) used GCLK16 and GCLK0 and matched all 1,201 set bits. Inspect the clock_paths array in readback.json for the corresponding ports. The clock inputs are arbitrary software test assignments. **Do not program the example onto a board.** Only this dual placement has been exercised. Other clock pairs may contend for routing resources.

## Reproduce the package and clock sweep

```powershell
python scripts/open_xc7_catalog.py --toolchain $env:FPGAFLOW_OPEN_V7 --check
$env:OPEN_XC7_YOSYS = (Resolve-Path toolchain/bin/fpgaflow-synth.exe).Path
python tests/nextpnr/test_open_xc7.py -v
python tests/nextpnr/test_open_xc7_sweep.py --csv sweep.csv
```

The [sweep](../../tests/nextpnr/test_open_xc7_sweep.py) builds each code at fixed physical I/O sites, then moves the differential input across the other right-bank clock pairs on FFG1761. The [recorded builds](parts.csv) include all image hashes. The full file hash covers the timestamp and requested target. The payload hash starts at the synchronization word and allows comparison across packages. All 55 clocked builds passed frame readback with 566 to 610 set bits per image. The 28 common-site counters had the same payload and matched all 609 set bits. Moving the clock across the 28 differential pairs produced 28 distinct configuration payloads. Each clock position was tested on FFG1761. The other packages were tested on the one common pair shown in the table.

## Why these settings matter

- The single-ended AW32 test failed dedicated clock routing. It tried a fabric path into the global buffer. Right-bank MRCC and SRCC pairs use CCIO0 through CCIO3 and the corresponding HROW cascades toward the top or bottom global buffer bank. For the original E19/E18 example the clock runs from the right-bank differential receiver through CCIO0, the two HROW cascade stages and BUFGCTRL_X0Y16 onto GCLK16. The driver checks the input pair, connectivity to the register clocks, clock-path FASM features, dedicated routing result and final timing report. It rejects missing or failed checks.
- The original carry-chain placement left a counter LUT input unreachable. This driver uses Yosys `-nocarry` for this die. Clocked builds use the first router and the pinned router's `NEXTPNR_BUFG_CONST_DISCONNECT` option. It encodes constant control inputs in the global buffer configuration instead of routing them across the fabric. This trades carry-chain density for routability. Larger designs may exceed capacity or fail routing.
- The [upstream correction notes](https://github.com/openXC7/database-virtex7/blob/cf39b5a32c803b29544df62129c4eacd515757fc/FIXES.md#2026-06-17-kintex7-transplant-removal--ioi-ilogic--iserdes-re-fuzzed) describe the RIOI input pass-through as always on with no frame bit. The July files omit its pseudo-pip entry. The driver checks the exact RIOI segment and pseudo-pip file hashes, then consumes only the exact pass-through at the validated differential input tile, such as `RIOI_X311Y287.ILOGIC_Y0.ZINV_D` for E19/E18. The unmodified router output is preserved in `routed.fasm`. The assembler gets `design.fasm`. Every other feature must assemble normally.

This experimental path accepts standalone Verilog and SystemVerilog with `PACKAGE_PIN` and `IOSTANDARD` for every port bit. Use separate `set_property` lines or combine the two properties in a `set_property -dict { ... }` line. Use LVCMOS18 for data pins. Clocked designs must use one or two explicit differential inputs as above. Right-bank single-ended probes emitted unresolved RIOB18 features. Left-bank single-ended probes could not bind dedicated clock routes. Single-ended clocks, clock-domain crossings, more than two clocks, inouts, IP cores and transceivers are outside the supported profile. Readback checks the exported frames against their source data. It cannot independently validate the database, electrical setup, RTL equivalence, physical clock behavior or timing on hardware.

The upstream database is derived from open X-Ray fuzzing data and carries the ISC license in the installation under `db/virtex7/LICENSE`. Tools are installed separately. The kit does not use RapidWright or an external wire oracle.
