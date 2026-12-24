# Open Intel images beyond Cyclone V

Measured on 24 December 2026 in Ubuntu 24.04 under WSL with Yosys 0.70. Quartus was not used. No hardware was used.

| Script | Parts | Image | Upstream data |
|---|---|---|---|
| [open_intel_max.py](../../scripts/open_intel_max.py) | [419 exact codes](../../lib/open_intel_max_parts.tsv): 42 MAX 3000A, 66 MAX 7000, 57 MAX 7000E, 74 MAX 7000S, 21 MAX 7000A, 83 MAX 7000AE, 76 MAX 7000B | POF | [max-cpld-fusemap](https://github.com/dougg3/max-cpld-fusemap) `e489883`, CC0 |
| [open_intel.py](../../scripts/open_intel.py) | [4 exact codes](../../lib/open_intel_parts.tsv): `10CL016YU256` with A7G, C6G, C8G or I7G | RBF | [c10lp](https://github.com/kalj/c10lp) `2fd701a`, GPL-3.0, with nextpnr `c54af70`, ISC |

Both upstream projects derived their bit meanings by comparing output from Altera tools. This work reuses their published results.

## Setup for the native CLI

On Linux or WSL install Python 3, Git, Yosys and Icarus Verilog (`iverilog` and `vvp`). For Cyclone 10 LP also install CMake, Ninja, Make, a C++ compiler and the development libraries needed by [the driver](../../scripts/open_intel.py) to build nextpnr. Run only the setup commands for the families you need. The two tools can share one folder.

```sh
prefix=$HOME/.local/share/logicrook/open-intel
python3 scripts/open_intel_max.py setup --work "$prefix"
python3 scripts/open_intel.py setup --work "$prefix"
```

For Cyclone 10 LP use Yosys 0.66 or newer on PATH during setup. The [CLI adapter](../../scripts/run_open_intel.py) also checks the tools folder's `bin` directory first at build time. If the system Yosys is older, link a compatible `yosys` there. The [MAX counter](ctr.v) uses [these assignments](ctr.tsv). The [Cyclone 10 LP example](gray.v) uses [these assignments](gray.tsv). See [CLI usage](../native/README.md). The [bidirectional MAX 7000E example](bus.v) uses [these pins](bus.tsv) on EPM7128EQC100-20. It reads two pins while driving or releasing them and has a separate tri-state output. The three examples have only been tested in software.

## What was checked

**MAX.** The [test](../../tests/nextpnr/test_open_intel_max.py) built one 13-output design for each of the 419 codes. It has a counter, a shift register, both clock edges, a derived clock and nonzero reset values. Each POF was read back by two upstream programs. The decoder's Verilog matched the source for about 4,000 input vectors and the pin simulator for the first 600. This is random simulation, not a proof. Five single-fuse faults were all detected on each of three devices. Speed grades share one pinout and fuse layout, so the codes cover 35 devices and 128 package entries.

A second design with two bidirectional pins and one tri-state output was built on all 128 package entries. A weak outside driver in the simulation shows when a pin lets go. Faults in the enable source, polarity and pin cell were detected on three devices.

The MAX fitter also tries larger sums of products using [the documented expander and routing fuses](https://github.com/dougg3/max-cpld-fusemap/blob/e489883/FUSEMAP.md). Up to three adjacent cells in one LAB can lend five terms each to the next cell. When a chain would cross a busy cell or the LAB boundary, a product of inverted shared terms can implement the sum. The [dense example](dense.v) with [these pins](dense.tsv) fills all 28 available macrocells of EPM3032ATC44-10. The original mapping exceeds capacity. Six shared expander rows now let it fit. Both readers agreed with the source, and all seven outputs toggled.

```sh
python3 scripts/open_intel_max.py build --work "$prefix" --device EPM3032ATC44-10 \
    --top dense --pins results/open-intel/dense.tsv --out build/dense.pof \
    results/open-intel/dense.v
```

On devices with two global clock lines the fitter selects the pair of polarities that covers the most registers, preferring registers that use the hardware enable. A product-term clock still uses the enable row. On devices with two-level interconnect the fitter can borrow muxes from the partner LAB.

Tests covered all six global clock combinations on EPM3032ATC44-10, chains of three lenders on MAX 3000A, MAX 7000 and MAX 7000S, links in both directions on EPM7128SLC84-10 and a link on EPM7256BTC144-10. Single-fuse changes to the link, either kind of expander and a clock enable were detected.

`EPM7128BTC48-10` and `EPM7512BTC100-10` are refused because upstream reports conflicting pin data or faulty MAX+PLUS II files for them. `EPM7256SQC160AA` is left out because its suffix was not explained.

**Set, clear and latches.** One macrocell can hold a register with both set and clear, or a latch. Clear wins when both are active. The [latch example](../open-maxv/latch.v) with [these pins](latch.tsv) uses five registers with set and clear and five latches. It was built on one device of each family. On EPM3032ATC44-10 and EPM7032LC44-15 each input of a set and a clear term was dropped in turn. Every change that alters the logic was detected.

**Order codes.** 293 codes are the exact names in the upstream package table. Another [126 codes](max_codes.tsv) are named in Altera's discontinuance notices. They are other speed or temperature grades of a package and die that was already listed, so they use the same pins and fuses. `EPM7064TC44-3` is in a notice but left out, because the data sheet has no such grade. Codes with the lead-free `N` ending are not listed. Use the same code without the `N`.

## MAX timing

The report has `estimated_mhz` and a `timing` section with register to register, setup, clock to output and pin to pin delays, and the slowest path. `--freq MHZ` refuses a design whose estimate is slower.

The [delay table](../../lib/open_intel_max_timing.tsv) holds the internal timing model of the MAX 3000A, 7000, 7000A and 7000B data sheets for each device and grade. Its header names the versions, links and SHA-256 values. The delays are fixed for each block, so no wire is left without a price. Figures assume the turbo bit on, fast slew and the first output load.

The [timing test](../../tests/nextpnr/test_open_intel_timing.py) adds up the internal delays and compares them with 445 published pin-to-pin limits. All agree within 0.1 ns except one. For MAX 7000E grade 12P the sheet prints 12.0 ns from a product-term clock to the output, but its own delays give 10.0. The report never goes below a published limit. One table entry was corrected for this, as its header says.

On EPM3032ATC44-10 the [counter](ctr.v) gives 103.09 MHz and 6.3 ns setup, as in the data sheet. Its slowest output takes 26.8 ns from the clock, because it passes through three macrocells after the register. A register that drives a pin directly takes the published 6.7 ns.

The data sheets have no delays for 17 codes: EPM7032V, EPM7096 grade 3, EPM7256 grade 25 and EPM7256S grade 12. Those still build, and the report says `not analyzed`. Hold time is not checked.

## 10CL016 checks

**10CL016.** The [test](../../tests/nextpnr/test_open_intel.py) builds registers with bus ports, registers that start or reset to 1, a design without start values, a 16-bit memory, a case table and a 2 by 2 multiplier. Each image passed the upstream strict certificate, a full decode, Yosys proofs from image to netlist to source, a 20,000-cycle simulation and 1,966 frame CRCs. A changed LUT bit with a repaired CRC was detected. A 400-register design that does not fit was refused with no image.

Ten random designs from the upstream generator, with 10 to 32 registers, all built. So did a 24-bit counter, a 32-bit counter with enable, 32, 64 and 100-bit shift registers with feedback, a UART transmitter, a PWM generator and a 32-bit memory with write and read enables. Most builds took 15 seconds to 2 minutes with up to three running at once. The memory took nearly 5 minutes. Everything in this paragraph passed with the first area setting except the memory, which failed with the first four and passed with the fifth, where enables are built as logic. A design that cannot fit may take several minutes to be refused.

These runs used an earlier version that waited for the settings in list order. The flow now gives the first setting a 2.5 second head start, runs up to four of its eight settings at once, pauses the others while one is being certified, and keeps the first that is certified. The three designs below gave the same image as before:

| Design | Before | Now |
|---|---|---|
| [gray](gray.v) | 15.2 s | 13.5 s |
| 24-bit counter | 23.2 s | 15.9 s |
| 32-bit counter with enable | 27.9 s | 20.6 s |

If a design fits with more than one setting, the winner can depend on the load of the computer. The report gives its number as `attempt`, and `--attempt N` builds that one again.

In an earlier check of the five upstream examples, `pins` matched the recorded image hash. The other four were certified but differed from the recorded hashes. The cause was not established. A different Yosys version is one possibility.

**10CL016 speed grades.** Upstream measured only `10CL016YU256C8G`. The A7G, C6G and I7G codes are on [Intel's ordering list](https://www.intel.com/content/www/us/en/products/sku/210435/intel-cyclone-10-10cl016-fpga/ordering.html) and share its density, package and 1.2 V core. The script writes the same file for all four. Altera's [guidance on programming files across speed grades](https://community.altera.com/kb/knowledge-base/are-programming-and-configuration-files-compatible-across-speed-grades/348205) confirms that the configuration can be shared. Timing can still differ, including minimum path delays. No vendor image or hardware comparison was performed for the other three grades.

Other codes are refused. The 1.0 V `10CL016Z` and the E144, M164, U484 and F484 packages have no measured pad data. The 10CL006 and 10CL010 use a smaller die that upstream has no placer data for.

## Limits

- No image has been loaded into a chip by this project.
- The 10CL016 flow has no timing analysis.
- MAX: a chip has six output-enable lines, or ten at 512 macrocells. The original MAX 7000 and the EPM7032V have only an active-low enable on the OE1 or OE2 pin. An `inout` port must change direction.
- The original MAX 7000, the EPM7032V and the MAX 7000E have no JTAG. They need a device programmer. The upstream maps for them come from MAX+PLUS II output only, with no chip measured. The EPM7032V also has a power-down pin that the board must hold inactive.
- MAX reserves JTAG pins and uses dedicated parallel lenders. The search for placement and paired routes is bounded, so some feasible designs can fail. MAX 7000B inputs use the LVTTL setting only.
- MAX output is POF only. An open programming path from POF was not tested.
- 10CL016 pins: one output on T2, inputs on N3, P3, R3 and T3, and one clock on E2. Upstream has pull-up and drive bits for 138 pins, but routes and output select bits only for these. More outputs or pins need new measurements. On 24 December 2026 the newest upstream revision, `c572754`, had no more of them.
- 10CL016 logic: every register uses the rising edge of E2. There must be at least one register. Block memory, hardware multipliers, carry chains, latches and tri-state outputs are not used. Writable memory up to 128 bits becomes registers, read-only memory up to 4,096 bits becomes logic, and multiplication becomes logic. These limits do not promise a fit. `$readmem` is refused.
- 10CL016 start values: a register without one starts at its reset value, or at 0. The source simulation cannot check such a register until it is known. The report gives that count as `source_known_cycles`.
- The 10CL016 setup steps were run by hand. The `setup` command has not been run from an empty folder. Decoder generation used about 10 GB of memory with 8 jobs.

## Other sources examined

| Source | Finding |
|---|---|
| [max-v-fuse-map](https://github.com/emtenet/max-v-fuse-map), [max-ii-fuse-map](https://github.com/emtenet/max-ii-fuse-map) | LogicRook uses these ISC tables in its [separate MAX II and MAX V flow](../open-maxv/README.md). |
| [ep4ce22-bitstream](https://github.com/AssassinK786/ep4ce22-bitstream) | Apache-2.0. The [separate EP4CE22 flow](../open-ep4/README.md) uses up to seven LABs, a rising-edge clock and fixed DE0-Nano pin groups. |
| [Cyclone_CRAM_Mapper](https://github.com/14sea/Cyclone_CRAM_Mapper) | EP4CE6. Its README calls the open flow partial. Not run here. |
| [altera-max-db](https://github.com/programmable-logic-tools/altera-max-db) | AGPL-3.0. Covers fewer MAX 7000 devices than the map used here. |
| MAX 10 | No open bit database was found. |
