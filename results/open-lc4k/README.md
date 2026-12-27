# Lattice ispMACH 4000

The [catalog](../../lib/open_lc4k.tsv) has 404 commercial, industrial and extended-temperature orders. LC4032, LC4064 and LC4128 each have V, B, C, ZC and ZE variants. The entries select 27 physical package and fuse layouts. Speed, temperature, core voltage and lead finish variants can share an image. The speed grade in the order code selects the delays of the timing estimate. Nothing is measured on a chip, and temperature is not qualified.

Orders come from the ordering tables in Lattice's [ispMACH 4000V/B/C/Z data sheet](https://www.latticesemi.com/api/document/download?id=3646) and [ispMACH 4000ZE DS1022](https://atta.szlcsc.com/upload/public/pdf/source/20240311/FF87867564251677765156F674738C99.pdf). Only packages present in [Zig-LC4k](https://github.com/bcrist/Zig-LC4k/tree/1e32e187ec9946e7dd012370211fd5bce6d30c5b) are included. That library uses [RE4k](https://github.com/bcrist/re4k) fuse maps. LC4256 and larger parts, automotive variants and custom adapters are excluded.

## Build

From the source or release handbook with the native CLI on PATH, run

```sh
python scripts/native_tools.py install lc4k --cli PATH_TO_FPGAFLOW
fpgaflow build --native --device LC4032V-5TN44C --top top --constraints results/open-lc4k/t44.pcf results/open-lc4k/top.v -o counter-4000
```

The [installer](../../scripts/setup_lc4k.py) uses Python 3, Git and Zig 0.17.1. If Zig is missing it downloads the matching ziglang wheel with pip into a temporary directory. Only the compiled fitter, pad data, version manifest and upstream notices stay in the kit. Use `--tool DIR` or `FPGAFLOW_LC4K` for a custom kit. The LogicRook toolchain supplies Yosys. No Diamond, ispLEVER or vendor database is needed.

Use one `set_io PORT PAD` per bit. Use physical numbers like `39` on TQFP and ball names like `A4` on BGA packages. The installed `pads.json` lists usable pins for each layout. Only `clk` pads can clock registers. `io` and `oe` pads can drive outputs. The [example constraints](t44.pcf) are arbitrary software test assignments. Check your board's pinout and supplies before use.

## Timing

`summary.json` has `estimated_mhz` for a design with a path between registers of one clock, and a `timing` object with the slowest register-to-register path of each clock, input setup, clock-to-output and pin-to-pin delay, the critical path and the data sheet behind the numbers. They are the published worst case for the readback equations, with 3.3 V LVCMOS pads and the slow slew rate that the image selects.

- `--mhz N` on `scripts/open_lc4k.py` asks for a clock rate. A design that misses it leaves no `design.jed`. Without it, timing never stops a build.
- Paths between different clocks are listed and not timed. No hold or board delay is checked. The fast paths that bypass the macrocell or the output routing pool are not used by the images, so tPD follows the macrocell figure of the sheet.
- A signal is slower for each further logic block that it feeds. The readback does not name the blocks, so the estimate assumes one block per macrocell fed, up to all blocks of the device.
- [The delay table](../../lib/open_cpld_timing.tsv) covers every speed grade in the catalog, by series. The ZC sheet publishes tCO without the 0.4 ns output routing delay; the estimate includes it.
- The example `top.v` reaches 165.28 MHz on LC4064V-75T44C.

## Image checks and limits

The [front end](../../scripts/open_lc4k.py) flattens standalone Verilog or SystemVerilog, finds both polarities of each logic cover, and places registers and combinational functions on the requested macrocells. Buried registers occupy spare bonded sites with output drivers disabled. The [compiled bridge](../../scripts/open_lc4k.zig) routes the block inputs and product terms, writes a JEDEC file, parses it again and decodes control fuses and physical equations. Only a clean assembly, matching geometry, both checksums and exhaustive agreement on data, next state and enables can export `design.jed`. The CLI labels these images Unverified and returns 3 when the software checks pass. Hardware behavior is unverified.

- Up to four independent rising-edge clocks on the package's dedicated pads. Each macrocell can depend on up to 22 input and register variables, including its enable. A tri-state enable must fit one product term. A bidirectional pad's input level is treated separately from output data. No latches, explicit initial state, asynchronous control, internal tri-states, oscillator or power management.
- [Four clock domains](wide.v) on [LC4064V-5TN100C](wide.pcf) exercise 32 registers with 37 input and state variables. The fitter checks groups of functions that share the same inputs. For this design it checked all 72 local combinations across 32 groups and verified each clock selection from the 35,600-fuse JEDEC. This checks one-step transitions without simulating crossings between clock domains.
- [All 404 builds](sweep.csv) used [two registers, feedback and tri-state output](top.v). All 27 layouts also built [a bidirectional bus](bus.v). The checks cover 64 combinations per design. The [test](../../tests/nextpnr/test_open_lc4k.py) generates physical assignments from each layout and checks corrupt readbacks. To repeat it run `python tests/nextpnr/test_open_lc4k.py --toolchain KIT --yosys EXE --sweep run.csv`.
- The assembler and disassembler share the upstream fuse map. A shared mapping error could survive readback. No electrical analysis, no device programming and no silicon validation. Check clock, supply, bus keeper, slew and drive settings separately. Avoid automotive or safety-critical use.
