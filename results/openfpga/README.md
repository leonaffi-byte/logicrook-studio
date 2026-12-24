# CoolRunner-II and GreenPAK4 with OpenFPGA

`fpgaflow build --native` and Studio use this route for GreenPAK4. For CoolRunner-II they use the [LogicRook fitter](../open-xc2c/README.md), which needs no Linux tools and supports more of the device. The OpenFPGA route for CoolRunner-II stays available through the script below and serves as a cross-check.

Use standalone Verilog or SystemVerilog and assign every port bit with `set_io port pin` in a PCF. The [CoolRunner-II pin table](../../lib/coolrunner2.tsv) maps each package label to a function block and macrocell or to the dedicated input `IPAD0`. GreenPAK uses `P2` through `P14` on SLG46140V (except P8), or `P2` through `P20` on SLG46620V and SLG46621V (except P11 and, on SLG46621V, P14). GreenPAK P2 accepts inputs only. The adapter rejects unmatched, reserved or duplicate assignments.

## Supported CoolRunner-II targets

The 100 target names consist of 62 existing XC part codes, 16 automotive XA codes and 22 engineering targets. Use the exact tool spelling `model-speed-package`, for example `XA2C32A-7-VQ44`. The [Xilinx automotive selector](https://www.xilinx.com/publications/products/cpld/XA_CPLD_CRII_psm_table.pdf) uses lead-free package spellings such as VQG44. The [Project Combine database](https://prjcombine.org/coolrunner2/index.html) uses VQ44 for that bond.

| Automotive model | Speed grades | Package names |
| --- | --- | --- |
| XA2C32A | 6, 7 | VQ44 |
| XA2C64A | 7, 8 | VQ44, VQ100 |
| XA2C128 | 7, 8 | CP132, VQ100 |
| XA2C256 | 7, 8 | TQ144, VQ100 |
| XA2C384 | 10, 11 | TQ144 |

Engineering targets use the CV64 bonds on XC2C32A and XC2C64A, CV100 on XC2C128, and DI bare-die bonds on all eight XC models. DI labels refer to die pads. These entries are based on the database alone. Commercial availability and the physical form of the CV packages are unconfirmed. The speed grade selects the delays of the timing estimate. The flow does not perform automotive qualification.

## Install

Run these commands from a checkout or the release handbook on Linux or WSL. Use Python 3.10+, Git, a C++ toolchain, CMake, json-c development headers, a recent Rust toolchain with Cargo, and Yosys with `synth_coolrunner2` and `synth_greenpak4`. Ubuntu 24.04's Yosys 0.33 worked here. The installer checks the synthesis passes before building. It requires network access, uses a new prefix and creates a link to the installed Yosys executable.

```sh
python3 scripts/setup_openfpga.py
python3 scripts/openfpga_build.py --device XC2C32A-6-VQ44 --top top --source results/openfpga/xor.v --pcf results/openfpga/coolrunner.pcf --out cool-test
python3 scripts/openfpga_build.py --device SLG46620V --top top --source results/openfpga/xor.v --pcf results/openfpga/greenpak.pcf --out green-test
python3 scripts/openfpga_build.py --device SLG46140V --top top --source results/openfpga/bidirectional.v --pcf results/openfpga/bidirectional.pcf --out green-io
```

The default is `~/.local/share/logicrook/openfpga-r3`. Install r3 for expanded package coverage, dedicated inputs and tri-state support. For a different `--prefix`, pass its absolute Linux path as `--toolchain` to Python or `--tool` to the [native CLI](../native/README.md). On Windows, the CLI starts WSL and stages inputs automatically. No vendor software, hardware programming or system-wide installation of OpenFPGA is required.

## Bidirectional and tri-state I/O

Use a single driver per pad, as in [bidirectional.v](bidirectional.v). The corresponding [example PCF](bidirectional.pcf) works on all three GreenPAKs. CoolRunner-II supports local PTB and shared CTE enables. GreenPAK requires a pin with a routed enable. On SLG46140V these are P3, P4, P5, P7, P9 and P12–P14. On SLG46620V they are P3, P5, P7, P9, P10, P13, P14, P16, P18 and P19. SLG46621V omits P14.

Tri-state images require a full equivalence proof. The decoder compares output enable and the driven value separately. While the pad is released, the proof allows an arbitrary external input, including changes between clock edges. The model assumes no external contention while the part drives the pin. Multiple drivers, open drain, dedicated global output-enable buffers and floating-pad analog effects are outside this check. The build records `tristate_pins` in `summary.json`.

## Timing on CoolRunner-II

`summary.json` has `estimated_mhz` for a design with a path between registers of one clock, and a `timing` object with the slowest register-to-register path of each clock, input setup, clock-to-output and pin-to-pin delay, the critical path and the data sheet behind the numbers. The cells come from the same decoder that proves the logic, so a prefix with `openfpga_verify.py` is needed. The numbers are published worst-case delays, not measurements. Pad delays are the slower of the 2.5 V and 3.3 V figures.

- `--mhz N` on `scripts/openfpga_build.py` asks for a clock rate. A design that misses it leaves no `design.jed`. GreenPAK refuses the option because its delays are not modelled.
- Paths between different clocks are listed and not timed. No hold or board delay is checked.
- xc2par routes the clock as a product term, even from a clock pin, because the netlist has no global buffer. The estimate includes that delay, mainly in clock-to-output.
- [The delay table](../../lib/open_cpld_timing.tsv) covers every grade of the pin table. The XC2C32 and XC2C64 figures come from Project Combine, not from a data sheet.

## What changed

The [installer](../../scripts/setup_openfpga.py) builds [OpenFPGA](https://github.com/azonenberg/openfpga/tree/f9ae535d0372c246075d1bb05a409adaed0135e7) with pinned Rust lockfiles. The upstream matrix source has placeholders on XC2C128, 256, 384 and 512. The [generator](../../scripts/openfpga_tables.py) matches each hardware multiplexer encoding in [Project Combine](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/coolrunner2.txt) against the Rust JEDEC decoder. All 720 existing choices on the two smaller matrices must agree, and every larger matrix must be complete. Setup verifies the database, pin table and resulting Rust source. See the [0BSD notice](LICENSE.combine).

Setup extends the native xc2par and xc2bit part parser, writer and reader from the same grade and bonding records. Each XA target must have the same chip and bond identifiers as its XC counterpart. JEDEC files preserve the exact XA designation. The readback shows both the target name and the underlying die. On 32-macrocell devices, the router represents the dedicated input as a virtual FB3_1 site. The decoder checks the actual IPAD0 selection in the input multiplexer.

Setup also applies [one patch](../../lib/openfpga/slg46140.patch) to the GreenPAK router, based on the SLG46140 datasheet r116:

- SLG46140V gains its six flip-flops and LUT4_0, and its four LUT3 sites are usable as LUT3s. Upstream has no flip-flop sites on this part.
- Upstream sets bit 383 twice and never sets bit 382. That selects the SPI interrupt as the ADC power-down signal instead of VDD.

The adapter works around three more faults. These fixes do not need a new prefix:

- xc2par drops the clock and set/reset terms of a register that takes its data directly from a pad. It crashes on such designs. The adapter routes the data through the logic array.
- `greenpak4_dffinv` in Yosys 0.33 moves an inverter into a flip-flop without inverting its set/reset value. The adapter leaves that pass out, which can cost an extra LUT.
- GreenPAK builds failed on vector ports and on some netlist attributes.

## Equivalence check

Every build with a current prefix runs [a separate decoder](../../scripts/openfpga_verify.py). It turns the finished image back into logic without using OpenFPGA code. CoolRunner-II fuses are named by the Project Combine database, and GreenPAK bits follow the datasheet register tables. Yosys then compares that logic with your source, with registers starting at 0 unless the source sets them. A mismatch stops the build. Otherwise `equivalence` in `summary.json` is one of:

- `proved`: equal for all inputs and all time.
- `bounded: 12 samples`: no difference in the first 12 steps, but no full proof.
- `unproved: ...` identifies the reason a comparison could not finish. GreenPAK hard counters and explicit CoolRunner-II global set/reset buffers can produce this result. Original prefixes without a decoder also return this status.

The product-term and OR array order, and the GreenPAK layout, were written by hand for the decoder. The check covers logic, output enables and the GreenPAK ADC and comparator power-down controls. It does not cover pad electrical settings, or other analog bits such as bandgap and ADC speed.

## Reproduce the tests

```sh
python3 scripts/openfpga_sweep.py --csv xor.csv
python3 scripts/openfpga_sweep.py --registered --csv registered.csv
python3 scripts/openfpga_sweep.py --bidirectional --csv bidirectional.csv
python3 tests/nextpnr/test_openfpga.py
```

Set `OPENFPGA_TOOLCHAIN` to run the last command against another prefix. To test a registered design in Studio or the CLI, use [registered.v](registered.v) and [registered.pcf](registered.pcf) for SLG46140V.

```sh
fpgaflow build --native --device SLG46140V --top top --constraints results/openfpga/registered.pcf results/openfpga/registered.v -o green-register
```

- The [XOR](xor.csv), [registered XOR](registered.csv) and [bidirectional](bidirectional.csv) records each cover 103 targets across 13 CoolRunner-II models (50 model/bond combinations) and three GreenPAK devices. All 309 images are proved equivalent. The bidirectional sweep uses the dedicated input on all 22 targets with that pin. The two XOR sweeps reproduced all 130 prior hashes. The CSV files include every pin assignment, byte length and SHA-256.
- The test suite also proves 12 designs on nine parts, one for each CoolRunner-II logic size plus the three GreenPAKs. They cover reset, preset, falling-edge clocks, initial values, enables, latches, counters, shift registers, ascending bus ranges with nonzero offsets, vector I/O, tri-state outputs, and active-low and registered enables. Fault tests flip used routing and logic bits one at a time and separately change enable polarity, driven values and released-pad readback.
- CoolRunner-II produces `design.jed`. The adapter also checks the device string, speed, package, fuse count, enabled outputs and input paths, and an xc2bit round trip. The JEDEC trailer uses the optional zero checksum.
- GreenPAK produces `design.txt`, an ASCII list of 1,024 or 2,048 configuration bits. The adapter checks the reported pin placement, bit indices, values and length.
- SLG46140V is limited to four LUT2s, four LUT3s, one LUT4 and six flip-flops. The other LUTs share cells with flip-flops, the pipe delay or counters, and are not mapped. Hard counters, the pipe delay and most mixed-signal blocks are unavailable on it.
- GreenPAK has no timing analysis, and neither flow has electrical qualification. Check startup, pin functions, voltage ranges and bank compatibility independently. The examples use arbitrary pins. **Do not program the examples.** No hardware has been tested.
