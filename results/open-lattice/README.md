# Open Lattice builds

## iCE40 packages and MachXO wafer-level orders

The native CLI and Studio recognize [112 iCE40 orders](../../lib/open_lattice_ice40.tsv) across 55 model and package pairs. The [50 MachXO WLCSP shipping variants](../../lib/open_lattice_wlcsp.tsv) use the corresponding standard package and speed. Shipping options select the same silicon. For example, try ICE40LP384-SG32TR1K or LCMXO3LF-4300E-5UWG81ITR50. The full code stays in the project and build report. A conflicting package or an unrecognized suffix fails.

The [162 order builds](orders.csv) and [46 additional iCE40 model/package builds](ice40-engineering.csv) passed a five-bit counter test using one routing seed, a 50 MHz estimated target, 2,000 simulation cycles and formal comparison. The test verifies the image hash and checks equal bytes by hash for shipping variants. All 101 iCE40 model/package pairs were exercised. Engineering combinations may be absent from current ordering tables. **Trial pins are arbitrary. Never program these images.**

The native planner and automatic pin assignment now read the same 19 additional package maps as the patched router, covering 27 model/package pairs. These maps come from [Project Combine](../ice40-parts.md). UltraLite automatic assignment excludes open-drain LED pads. Assign them explicitly with the corresponding primitive. When nextpnr reports ICESTORM_LC usage, Studio checks it against the published logic-cell limit for all 18 indexed models. HX640 has no entry in these ordering tables. This screening cannot identify disabled sites or enforce all RAM, DSP or other resource limits.

The [generator](../../scripts/open_lattice_orders.py) verifies document revisions and compares all 21 SG32 user pins against the CM49 column of the [LP384 pinout](https://www.latticesemi.com/api/document/download?id=49391) and the IceStorm qn32 and cm49 coordinates. The order sources are the Lattice [LP/HX](https://www.latticesemi.com/api/document/download?id=49312), [LM](https://www.latticesemi.com/api/document/download?id=50152), [Ultra](https://www.latticesemi.com/api/document/download?id=50666), [UltraLite](https://www.latticesemi.com/api/document/download?id=50945), [UltraPlus](https://www.latticesemi.com/api/document/download?id=51968), [MachXO2](https://www.latticesemi.com/api/document/download?id=38834), [MachXO3](https://www.latticesemi.com/api/document/download?id=50121) and [MachXO3D](https://www.latticesemi.com/api/document/download?id=52590) family data sheets. Save the nine documents by numeric ID under docs-orders. Regeneration needs PyMuPDF and openpyxl. Ordinary builds require neither package. Set FPGAFLOW_TOOLCHAIN to the open installation for the CLI replay.

~~~sh
python scripts/open_lattice_orders.py docs-orders toolchain/share/icebox --check
python tests/nextpnr/test_open_lattice_orders.py --cli gui/target/debug/fpgaflow --write-evidence
~~~

## Additional MachXO2 and MachXO3D orders

The [15 additional orders](../../lib/open_lattice_extra.tsv) use the existing MachXO flow and bundled tools. The CLI and Studio keep the requested part number and route through an explicitly listed same-die counterpart at the same speed number. No vendor installation is required.

| Target | Orders | Physical package and routing |
|---|---:|---|
| LAMXO2-256HC and -640HC | 4 | Automotive CSBGA132 and TQFP100 use the corresponding industrial HC packages |
| LCMXO3D-4300HC | 8 | FTBGA256 and QFN72 route on CABGA256 with 176 and 44 checked user pads respectively |
| LAMXO3D-9400ZC | 1 | CABGA484 routes on CABGA400 with 321 checked user pads |
| LAMXO3D-9400HE | 2 | CABGA256 and CABGA484 route on the corresponding HC packages with the HE Verify ID |

The orders come from Lattice's [MachXO2 family data sheet](https://www.latticesemi.com/api/document/download?id=38834) and [MachXO3D family data sheet](https://www.latticesemi.com/api/document/download?id=52590). The [pin generator](../../scripts/open_lattice_extra.py) joins the [4300](https://www.latticesemi.com/api/document/download?id=52641) and [9400](https://www.latticesemi.com/api/document/download?id=52640) pin tables to the [4300 BSDL archive](https://www.latticesemi.com/api/document/download?id=54458), [9400 CABGA484 BSDL](https://www.latticesemi.com/api/document/download?id=52627) and Trellis coordinates and banks. Only shared, checked PIOs are admitted on translated packages. For instance, 16 user sites on FTBGA256 have no CABGA256 bond. Do not substitute the CABGA pinout for FTBGA.

The [counter runs](extra.csv) passed 50 MHz estimated timing, 2,000-cycle post-route simulation and SAT comparison on all 15 orders. The [pin sweeps](extra_pins.csv) exercised all 541 translated sites, with one simultaneous placement per package. These software checks do not qualify a board, a voltage, a temperature grade or silicon behavior. The test pin locations are artificial. Never program these trial images.

The 4300 uses the current BSDL revision ID `0x212e2043`, while the pinned Trellis variant table lists `0x012e2043`. Confirm the physical silicon revision before use. The automotive XO2 orders assume commercial HC IDs. The 9400HE orders use the Trellis HE ID `0x212e1043` and require a 1.2 V core even though the routing proxy uses HC. The CLI checks both the part label and the image Verify ID, including the longer MachXO3D LSCC preamble. The ID override in the order table is needed if repacking manually. The 4300 ZC QFN72 and 9400 HE CABGA484 retain direct routing. Their planner displays the conservative common subset of pins.

To regenerate the tables, download the eight numbered Lattice documents listed in `HASHES` from `https://www.latticesemi.com/api/document/download?id=NUMBER`, naming each file by its number only. The downloaded models are used for validation, with only generated pin and order facts retained.

```sh
python scripts/open_lattice_extra.py docs-bsdl toolchain/share/trellis/database --check
python tests/nextpnr/test_open_lattice_extra.py --cli gui/target/debug/fpgaflow --write-evidence
```

## MachXO3LF package expansion

The built-in CLI and Studio support [59 more exact orders](../../lib/open_lattice_machxo.tsv) using the ordinary MachXO flow. For a trial with arbitrary pins run `fpgaflow build results/quartus/counter.v --top top --device LCMXO3LF-640E-5TG100I --auto-pins --freq 50 -o trial`. Never load the trial on hardware.

| Packages | Commercial and industrial orders | Automotive orders | Routing |
|---|---:|---:|---|
| CSFBGA121 | 4 | 0 | LF640 uses the L640 routing fabric |
| CABGA256, CABGA324 | 0 | 5 | 1.2 V E models use the same bond as the corresponding C models |
| CSFBGA132 | 24 | 6 | Translated physical pad locations |
| TQFP100 | 16 | 4 | Translated physical pad locations |

The [MachXO3 Family Data Sheet](https://www.latticesemi.com/api/document/download?id=50121) lists these orders. For the additional 132-ball and 100-pin packages we joined the Lattice BSDL models for [640](https://www.latticesemi.com/api/document/download?id=54396), [1300](https://www.latticesemi.com/api/document/download?id=54397), [2100](https://www.latticesemi.com/api/document/download?id=54398) and [4300](https://www.latticesemi.com/api/document/download?id=54399) to other packages with the same boundary chain. We require matching PIO name, chain length and boundary cell index, then resolve the router pin through Trellis. [The generated list](../../lib/open_lattice_machxo_pins.tsv) excludes missing matches and configuration, JTAG, SPI and I²C pads. The 1300C MG132 and TG100 models report a 2100 die ID and a 1300 chain length. These orders are excluded.

For translated packages, assign every port bit in an LPF, one statement per line. Use `LOCATE COMP "clk" SITE "38";`, `IOBUF PORT "clk" IO_TYPE=LVCMOS33;` and `FREQUENCY PORT "clk" 50 MHZ;` syntax. These are example values only. The build retains target locations in `pins.lpf` and uses `router.lpf` internally. It checks the location and physical site of every routed I/O before packing. The saved configuration uses the router variant. To recreate the actual image, the packer also needs the target `--idcode` recorded in the table. Each build checks the part label and Verify ID command in the finished image.

The [59 counter trials](machxo.csv) met a 50 MHz estimated target and passed 2,000-cycle routed simulation and formal comparison. The [five package trials](machxo_pins.csv) placed every listed pin simultaneously, 391 placements in total, and checked each routed site. These are software checks of routed logic and image headers. No boards were programmed. Capacity, timing and electrical restrictions of binned and automotive parts are not independently modeled. Automotive mappings assume the same configuration ID as the commercial LF variant on the matching physical die. The 1.2 V E orders need their specified core supply even when the routing database uses a C code.

To regenerate the tables, place the BSDL files and ZIP archives from [Lattice's download list](https://www.latticesemi.com/Products/FPGAandCPLD/MachXO3) in a directory named `docs-bsdl`, each saved under its numeric document ID from `HASHES` in [the generator](../../scripts/open_lattice_machxo.py). The generator checks each file digest. To repeat the CLI checks, use a fresh build of the CLI.

```sh
python scripts/open_lattice_machxo.py docs-bsdl toolchain/share/trellis/database --check
python tests/nextpnr/test_open_lattice_machxo.py --cli gui/target/debug/fpgaflow --output results/open-lattice/machxo.csv --pins-output results/open-lattice/machxo_pins.csv
```

## Automotive orders with identical proxy images

Use the regular Studio build or native CLI for the [18 exact automotive parts](../../lib/open_lattice_auto.tsv). For example, `fpgaflow build results/quartus/counter.v --top top --device LAE5UM-25F-7BG381E --auto-pins --freq 50 -o trial` produces a **software test image with arbitrary pins**. Never load a trial image on hardware.

Each mapping uses a target and industrial proxy with a matching physical chip, package bonding, speed number and logic variant. The device and part recorded by Studio remain the requested names. The router uses the corresponding industrial database. Choosing an unsupported code, missing router entry, conflicting speed or conflicting package fails the build. There is no general suffix substitution.

| Series | Tested orders | Data sheet |
|---|---:|---|
| LAE5U-12F, LAE5UM-25F and -45F | 6 | [ECP5 Automotive, ordering information](https://www.latticesemi.com/api/document/download?id=51754) |
| LAMXO3LF-1300, -2100 and -4300 | 5 | [MachXO3 Family, automotive grades](https://www.latticesemi.com/api/document/download?id=50121) |
| LIFCL-17 and -40 | 4 | [CrossLink-NX Family, automotive grades](https://www.latticesemi.com/api/document/download?id=52780) |
| LFD2NX-40 | 3 | [Certus-NX Family, automotive grades](https://www.latticesemi.com/api/document/download?id=52890) |

The [automotive sweep](automotive.csv) ran the same five-bit counter on each target and its proxy. All 36 builds passed routed simulation and formal comparison, met a 50 MHz estimated target and produced exactly matching bytes within each pair. The [test](../../tests/nextpnr/test_open_lattice_auto.py) also checks the selected MachXO configuration die and variant. The 1300C CABGA256 uses the 2100 die and the 2100C CABGA324 uses the 4300 die. The router exposes the physical die's capacity. Respect the smaller model's limits.

**Industrial timing estimates only.** Matching an image with its proxy is a regression check on part selection. No independent silicon check, automotive temperature qualification, electrical validation or functional safety assessment was performed. The catalog excludes packages without a corresponding documented bond or independently usable router entry.

To repeat the data checks, put the [Project Combine ECP5 and MachXO2 text databases](https://github.com/prjunnamed/prjcombine/tree/234343d23e737e57f2727630e19008b509d7d522/databases) and [Nexus text database](https://codeberg.org/prjunnamed/prjcombine/src/commit/57daaa0e381de7b306f54be8458adb44eab7394b/databases/nexus.txt) in one directory. Pass its path to `--databases`. The tester verifies their hashes. Omit that option to replay only the builds.

```sh
python tests/nextpnr/test_open_lattice_auto.py --cli path/to/fpgaflow --databases path/to/databases --output trial.csv
```

## Experimental shared-die Certus-NX implementation

The [adapter](../../scripts/open_lattice.py) uses Yosys, nextpnr-nexus and Project Oxide for LFD2NX-9, LFD2NX-17 and LFD2NX-28. It needs no Lattice installation or licensed device files. **This is a shared-die implementation tested in software only.** There is no independent silicon result. No hardware was programmed.

## Results

The [counter sweep](counter.csv) compiled [a 24-bit counter](../quartus/counter.v) separately for all 49 order codes at a requested 20 MHz. All produced an uncompressed LSCC image, matched their requested pins after mapping to physical pads, met the estimated setup target and passed a configuration frame round trip. The 49 builds produced 21 distinct SHA-256 hashes. Different temperature suffixes can select the same route. All test pins are artificial. Never program the sweep examples.

| Requested device | Orders | Packages | Oxide routing fabric | Target IDCODE | Image bytes |
|---|---:|---|---|---|---:|
| LFD2NX-9 | 14 | MG121, BG196 | LIFCL-17 | 0x710F0043 | 371996 |
| LFD2NX-17 | 14 | MG121, BG196 | LIFCL-17 | 0x310F0043 | 371996 |
| LFD2NX-28 | 21 | MG121, BG196, BG256 | LFD2NX-40 | 0x710F1043 | 807832 |

## Physical mapping

- The [Certus-NX data sheet](https://www.latticesemi.com/api/document/download?id=52890) groups the -9 and -17 and groups the -28 and -40 in Figures 2.1 and 2.2. Tables B.5 and B.6 of the [Nexus sysCONFIG guide](https://www.latticesemi.com/api/document/download?id=52790#page=135) specify identical frame geometries within the groups above and give the individual IDCODEs. The smaller die uses 7,900 frames of 338 configuration bits and the larger uses 9,172 frames of 662 bits.
- [Project Combine nexus.txt](https://codeberg.org/prjunnamed/prjcombine/src/commit/57daaa0e381de7b306f54be8458adb44eab7394b/databases/nexus.txt) puts the first two devices on the same chip as LIFCL-17, and the third on the same chip as LFD2NX-40. The [table generator](../../scripts/open_lattice_catalog.py) checks the exact revision’s SHA-256 and joins target ball to IOB to routing ball using the chip and bond records. For example, the BG196 package of LFD2NX-17 uses the BG256 routing pin map via this translation. A shared package name alone cannot establish a pin match. The [pad table](../../lib/open_lattice.tsv) excludes configuration and dedicated functions. It is derived from Project Combine (0BSD option) and [Oxide](https://github.com/gatecat/prjoxide-db/tree/8d8174509356fa5bde12db614c230f7c425f9d2b/LIFCL).
- Yosys maps the RTL with `synth_lattice -family lfd2nx`. nextpnr selects the shared fabric, translated package, speed and pins. The adapter checks the assigned balls and I/O types in the routed netlist, checks each timed clock domain on sequential designs and rejects unsupported cells.
- Oxide writes the routing fabric’s uncompressed frame stream. The adapter validates its original IDCODE, first-frame CRC, segment headers, frame counts and Program Done command. Following the [Oxide encoder](https://github.com/gatecat/prjoxide/blob/ea3fe12094dec200afcecdf9ed3306f82e6e3eb2/libprjoxide/prjoxide/src/bitstream.rs), it emits the actual target’s Verify ID command and associated first-frame CRC. No configuration bits are changed. For the round trip, it checks the new CRC and ID, restores the routing database identity in a private copy and requires Oxide unpack and repack to return the original bytes. This tests frame preservation. The stock decoder has no entry for the final target ID, and the test cannot establish functional equivalence or hardware compatibility.

## Use

From the source root with the [open toolchain](../../scripts/fetch_sources.sh) installed, run

```sh
python scripts/open_lattice.py --toolchain toolchain --device LFD2NX-17-8MG121C --top top --source results/quartus/counter.v --pdc results/open-lattice/counter.pdc --out certus-trial
```

Use a new output directory and standalone Verilog or SystemVerilog sources. Repeat `--source` in compilation order. The [trial PDC](counter.pdc) shows the accepted syntax. Give a location and explicit LVCMOS standard for every bit, use the same standard per bank and supply a `create_clock -period` in ns for each primary clock on a PCLKT input. Check `certus.json` for target pins and `router.pdc` for the translated locations. Only `design.bit` carries the requested device identity. The FASM files retain the underlying Oxide fabric name.

For purely combinational logic omit `create_clock` and keep every pin and I/O type assigned. The report then has no estimated clock frequency. Only the internal oscillator example derives its clock without a primary constraint.

The default tries up to three independent seeds if routing fails or misses setup timing. It stops at the first passing result. Append `--seeds 4` to the Python command to compare four routes and keep the fastest. Explicit searches accept one through eight seeds. Failed timing is never exported. Read `selected_seed` and `routes` in `certus.json` for the individual estimates and errors.

The [four-seed comparison](optimization.csv) used the same counter and the 8MG121C rows of the pin sweep. Seed 3 improved the estimated maximum frequency from 587.89 to 602.41 MHz on the -9 and -17, and from 482.86 to 488.04 MHz on the -28. The same three packages passed clockless buffer and inverter builds. A missing clock on the counter and an unattainable 1 ns clock period were both refused. These are small software examples and results depend on the circuit.

To check the table, obtain the pinned Project Combine text linked above. For a full replay set `OPEN_LATTICE_TEST_TOOLS` to the absolute toolchain root before running the tests.

```sh
python scripts/open_lattice_catalog.py nexus.txt toolchain --check
python tests/nextpnr/test_open_lattice.py -v
```

## Certus-NX block RAM, multipliers and bidirectional I/O

[The fifteen full builds](features.csv) exercise [bidirectional data](io.v), [a tri-state output](tri.v), [initialized single-clock RAM](init.v), [two independent memories](multi.v) and [a registered multiplier](dsp.v) for LFD2NX-9, -17 and -28. The [feature test](../../tests/nextpnr/test_open_lattice_features.py) assigns fixed locations for each example. Run `python tests/nextpnr/test_open_lattice_features.py --toolchain toolchain --write-evidence` to reproduce.

The flow checks that dynamic enables survive routing and that the decoded BIDIR mode and standard counts match. It enforces the [Certus-NX family selection table](https://www.latticesemi.com/api/document/download?id=52890) limits of 15/24/58 EBRs and 12/24/40 multipliers for the three densities respectively. The initial cases cover PDPSC16K and MULT18X18. Additional RAM modes are described below. Every 2,560-byte EBR initialization region is checked against the routed INITVAL parameters after unpacking. Oxide currently emits these bytes as IP_UNKNOWN addresses. The test suite also corrupts a byte to confirm rejection.

The adapter combines both physical tiles of each EBR in the uncompressed image. Oxide can label each tile with a different mode when width and mode bits overlap. The adapter compares the combined PDPSC mode, initialization address (WID), read and write widths and output register against the routed site. It also checks each group of four nine-bit initialization lanes in bus order. The two-memory case checked 5,120 bytes per device with distinct contents. Fault tests change mode, address, width, register and initialization bits. See the [Oxide tile and initialization tables](https://github.com/gatecat/prjoxide-db/tree/8d8174509356fa5bde12db614c230f7c425f9d2b/LIFCL). These checks share the Oxide database and do not prove equivalence to RTL or hardware. No new tools are needed.

## Clocks and additional RAM modes

The [extended tests](../../tests/nextpnr/test_open_lattice_clocks.py) build [eight designs on each density](clocks.csv) with one seed. They also compare RTL with mapped Yosys Verilog over 2,400 cycles per design in Icarus. These are separate checks. The simulation uses Yosys cell models and [fixture models](compare.v) for the selected memory modes and ideal clocks. It does not simulate analog lock, clock jitter, memory collisions or delays. The image checks use the routed netlist and Oxide's configuration data. No hardware was programmed.

| Example | Constraints and readback |
|---|---|
| [Independent clocks](dual.v) | Two input counters at 20 and 40 MHz. Each routed DCC must appear at its decoded site. All clocks must be present in the timing report. Placement uses the fastest target because promotion can lose per-clock periods. Seed search maximizes the worst achieved/requested ratio. |
| [Internal oscillator](osc.v) | One OSCA, constant high HFOUTEN, low HFSDSCEN, only HFCLKOUT used. Omit create_clock. Check the oscillator enable and divider at its site. nextpnr estimated 53.50 MHz at divide by eight. This is a nominal value. |
| [Integer PLL](pll.v) | One 50 MHz PCLKT input and the exact listed PLL parameters and connections. CLKOS5 feedback, 1 GHz VCO and 100 MHz CLKOP. The driver explicitly times the output at 100 MHz, verifies the feedback net, tile mode and mux, and checks 110 profile bits in 52 IP register bytes. |
| [Distributed RAM](dist.v) | One DPR16X4 becomes four DPRAM LUTs and a RAMW control. Check the address permutation against the synthesized INITVAL, then the four physical truth tables and write site against unpack. |
| [Single-clock 32-bit RAM](wide.v) | PDPSC16K in X36 mode. Both width selectors and the common-clock bit are checked alongside WID, registration and 2,560 bytes. |
| [Two-clock 16-bit RAM](async16.v) | DP16K X18 with read-only port B and bypassed outputs. WEBMUX.INV shares a mode bit with the pseudo-dual-port selector. |
| [Two-clock 32-bit RAM](async32.v) | PDP16K X36 with separate read and write clocks. The common-clock bit must be clear. |
| [Large RAM](lram.v) | One DPSC512K, byte enables, no output registers. Port address bit 13 must be tied low, limiting use to 8,192 words. Check the physical site, mode settings and initialization bytes. |

For LRAM, the installed Oxide unpacker returns 73,728 of 81,920 IP bytes. Nonzero initialization beyond the decoded range fails. The driver restores only zeros in that tail and requires a byte-for-byte repack against the original stream. The 40K tile database omits the explicit LRAM mode enum available on the 17K donor. Both geometries require the routed LRAM site, matching GSR, byte enable, reset and release modes, and matching IP address and data. The LFD2NX-9 has three published LRAM blocks on a five-site donor. Disabled locations are unknown.

Use the generated PDC syntax shown in the test's `constraints()` function. For example, the 50 MHz PLL reference needs `create_clock -period 20 [get_ports {clk}]`. On MG121 the tests use E7 for clk, F11 for pin and E10 for sample with LVCMOS18H. Omit unused ports. These pins are artificial. Never program the examples.

~~~sh
python tests/nextpnr/test_open_lattice_clocks.py
python tests/nextpnr/test_open_lattice_clocks.py --toolchain toolchain
~~~

The full option runs eight simulations and 24 implementations serially. Use `--write-evidence` to regenerate the CSV. Existing counter image hashes are unchanged. Three four-seed trials of LFD2NX-17-8MG121C at 20 MHz measured median wall time 5.835 s before and 4.805 s after quieting Yosys output. Both selected seed 3 at 602.41 MHz, 24 flip-flops and 28 combinational cells. These small samples include process startup and variable host load. One heavy router was allowed at a time, so seed runs remain serial.

## Device audit and sources

The installed nextpnr-nexus lists 54 LFD2NX-40 variants. The 36 production and ES2 entries are already native. The remaining 18 ES entries lack a distinct verified target identity in Oxide. No LIFCL-33 or LFCPNX part appears in that router. The upstream [Nexus build definition](https://github.com/YosysHQ/nextpnr/blob/08f929de7e5d41a6cf15a51280152d2934596e64/nexus/CMakeLists.txt) still selects LIFCL only. [Oxide devices](https://github.com/gatecat/prjoxide-db/blob/8d8174509356fa5bde12db614c230f7c425f9d2b/devices.json) includes LFCPNX-100 geometry, no LIFCL-33 and just the production variant for LFD2NX-40. No new native orders were admitted.

The [Certus-NX data sheet](https://www.latticesemi.com/api/document/download?id=52890), FPGA-DS-02078-2.6, lists 3, 5 and 2 LRAM blocks for the three densities. The PLL example uses the integer profile from [LiteX NXPLL](https://github.com/enjoy-digital/litex/blob/06029811c770cd3e2ff35d9c7870333b64a22f66/litex/soc/cores/clock/lattice_nx.py) with a 50 MHz reference, reference divider 1, feedback divider 20, output divider 10 and analog calculator bandwidth factor 5. The [pinned nextpnr packer](https://github.com/YosysHQ/nextpnr/blob/9691ce8c43fa49cfa38c68778fdeb14bf7e4ca82/nexus/pack.cc) supplies the distributed RAM permutation. The [IP definitions](https://github.com/gatecat/prjoxide-db/tree/8d8174509356fa5bde12db614c230f7c425f9d2b/LIFCL/iptypes) are read from the installed Oxide database.

| Source | SHA-256 |
|---|---|
| FPGA-DS-02078-2.6 | b798bf4b8fcd3cf527b4289cb819b258484f3908506d303d8ea99b6546d06561 |
| lattice_nx.py | 7e2f8269f461e159dd3eaa6ef1751adbf6b01a793b5d6d006f2776aa4ae39fdd |
| pack.cc | 4ecd864fa7c819ebe0ca9a469365f6f0884635e46d68a68574c835d52a1e3c74 |
| PLL_CORE.ron | e61ba5085ee41e17ffa787063b32313be150f7bc39967eda70a4715f894e6c6c |
| LRAM_INIT.ron | ef8f06a47126b47467ba0dc81c1b1298927da11b7b358b29432cb5e26beea053 |
| devices.json | d39ce142fb65d102e0e9595a1a3122c8f55989d60fd61abe4a0a13147ac76b51 |
| Upstream Nexus CMakeLists.txt | b3024699a8a0ee1ae04ed2d233bcc2118864576caa8684eddf67ec05cdb4f8d2 |

## Limits

- Use primary clocks, the single oscillator or the fixed PLL profile separately. Other PLL settings, external feedback, SERDES, ADC and other hard IP remain unsupported. No clock-domain crossing analysis or external I/O delay analysis is performed.
- The router sees the whole physical die. Conservative screening caps combinational and register counts at 7,000, 13,824 and 22,000 respectively by model. The checks cannot identify individual locations disabled on a binned part or prove usable capacity.
- Timing uses the corresponding fabric speed table. Automotive suffixes use the industrial proxy. The estimates do not establish temperature qualification or signoff. Board wiring, startup and bank voltages must be reviewed independently.
- Other Certus-NX densities and CrossLink-NX-33 have different die or frame organizations. They are refused by this adapter.
