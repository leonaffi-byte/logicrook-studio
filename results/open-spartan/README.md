# Spartan-3E and Spartan-6 with Silinx

LogicRook generates bitstreams without ISE for [81 exact part codes](../../lib/open_spartan.tsv). The set includes 29 Spartan-3E targets at grade -4 and 26 Spartan-6 device and package combinations at both -2 and -3 (52 Spartan-6 targets, including `XC6SLX4` and `XA6SLX4`).

**Software checks only.** All builds are checked with synthesis, UCF and placement checks, routing, static timing analysis, header and payload checks, IDCODE, startup-clock readback, both configuration CRCs, and independent frame-level decoding against the pinned Project Combine databases (`scripts/open_spartan_decode.py`). None has been tested on hardware.

## Independent Project Combine Bitstream Verification

[`scripts/open_spartan_decode.py`](../../scripts/open_spartan_decode.py) parses finished `.bit` files (UG332 Spartan-3E and UG380 Spartan-6 packets, header, IDCODE, CRC16/CRC22, FDRI main/BRAM/IOB frames, and Spartan-6 BRAM rewrites) and maps every set bit through the pinned Project Combine [`spartan3.txt`](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/spartan3.txt) and [`spartan6.txt`](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/spartan6.txt) databases (0BSD), completely independent of Silinx's bit database.

Across all 8 supported dies (`XC3S100E`, `XC3S250E`, `XC3S500E`, `XC3S1200E`, `XC6SLX4`, `XC6SLX9`, `XC6SLX16`, `XC6SLX45`) and all feature test designs (`DCM_SP` on S3E, dynamic `BUFGCE`/`BUFGCE_1`/`BUFGMUX`/`BUFGMUX_1` on S6, initialized `RAMB16_S9`/`RAMB16BWER`/`RAMB8BWER` with bit-for-bit `INIT_xx`/`INITP_xx` readback, `MULT18X18SIO`, explicit and inferred `DSP48A1`, and previously-unbonded S3E/S6 package pins), the independent decoder explains **100% of set bits with 0 unexplained bits and 0 invalid feature states**.

```sh
python scripts/open_spartan_decode.py path/to/design.bit --db-dir work/xilinx --strict
```

## Additional Packages, `XC6SLX4`/`XA6SLX4`, and Pin Coverage

The [package sweep](packages.csv) covers **69 mapped exact codes** across **47 device and package combinations** (61 existing + 8 new `XC6SLX4`/`XA6SLX4` codes: `XC6SLX4-{CPG196,CSG225,TQG144}-{2,3}` and `XA6SLX4-CSG225-{2,3}`). It checks placement of 11 pin constraints, timing at 50 MHz, die IDCODE (`0x04000093` for `XC6SLX4`/`XA6SLX4`), startup clock, both CRCs, and complete PROM payload equivalence across packages of the same die and grade. There are 36 XC and 33 automotive XA mapped codes. The XA variants use the XC timing estimates; the results do not establish automotive qualification.

The [catalog generator](../../scripts/open_spartan_catalog.py) cross-checks the pinned Project Combine databases against Silinx's routing graphs and measured pad databases (verified 100% against all 650 measured Spartan-6 pads and all 657 measured Spartan-3E pads) and writes [`lib/open_spartan_unbonded.json.gz`](../../lib/open_spartan_unbonded.json.gz) for die I/O pads unbonded in the reference package (`PAD*`/`IPAD*` on Spartan-3E, `PAD*` on Spartan-6):

- **Pin coverage increased from 6,259 / 7,341 (85.3%) to 7,771 / 7,813 (99.46%)** verified routable bonds across 47 mapped packages (**42 / 47 packages at 100.0%**, up from 23 / 42).
- **All 14 previously-partial Spartan-3E packages are now at 100.0% bond coverage** (+524 / +524 bonds across `XC3S100E`, `XC3S250E`, and `XC3S1200E`). Unbonded input-only `IPAD*` sites enforce input-only placement and refuse output buffers.
- **All 5 `XC6SLX45`/`XA6SLX45` large packages** increased from 210–218 to **308/316 (`FGG484`), 312/320 (`CSG484`), and 348/358 (`FGG676`)** (+516 of +558 bonds). The remaining 42 unmapped bonds across those 5 packages map to 10 physical die sites (`BIOB_SINGLE_ALT_X24Y0` and `LIOB`/`RIOB` at `Y16`/`Y32`) whose 0-bit `BIOB_SINGLE_ALT`/`LIOI_BRK`/`RIOI_BRK` PIPs are omitted from Silinx's shipped `chipdb-xc6slx45.bin.gz`; requesting any of those 42 pins is cleanly refused.
- **`XC6SLX4` / `XA6SLX4` (`IDCODE 0x04000093`)** shares the physical `XC6SLX9` die (`CHIP1` in `spartan6.txt`) with strict DS160 capacity checks (600 slices, 300 SLICEL/M, 12 RAMB16, 24 RAMB8, 8 DSP48A1) and post-placement relocation out of disabled columns/regions (`clb X2, X5, X8, X10, X11, X12, X15`; `bram X3 REG0`, `X13 REG0..3`; `dsp X6 REG0, REG3`) before routing and serialization.

The UCF must refer to the requested package. The driver parses the original and translated constraints, verifies placement in the router coordinates, and exports `router.ucf` and `routed.xdl`. The `package_mapping` object in `result.json` shows each requested pin, physical site, and router pin.

Use the [XA6SLX9 example](samples/xa6slx9_csg225.ucf), [XC3S250E-FT256](samples/xc3s250e_ft256.ucf), or [XC6SLX16-FTG256](samples/xc6slx16_ftg256.ucf) for software tests. **Do not program example images onto a board.**

```sh
fpgaflow build --native --device XA6SLX9-CSG225-2 --top top --constraints results/open-spartan/samples/xa6slx9_csg225.ucf results/open-spartan/samples/top.v results/open-spartan/samples/counter_core.v --seeds 1 --prom-bin -o xa6-demo
python scripts/open_spartan_catalog.py --toolchain PATH --source-dir work/xilinx --check
python -m unittest discover -s tests/nextpnr -p test_open_spartan_packages.py
python tests/nextpnr/test_open_spartan_packages.py --toolchain PATH --work NEW_DIR --csv packages.csv --jobs 2
```

## Clocking, Block RAM, and Multipliers / DSP48A1

- **Spartan-3E `DCM_SP`**: Supported end-to-end (`CLK0` feedback + `CLKFX` synthesis), verified 100% (318/318 bits, 0 unexplained, 0 invalid) by Project Combine.
- **Spartan-6 dynamic `BUFGCE`, `BUFGCE_1`, `BUFGMUX` (`SYNC`/`ASYNC`), and `BUFGMUX_1`**: Supported end-to-end using Project Combine-verified `CLKC` bits (`MAIN[28][idx]` select inverter, `MAIN[27][16+idx]` `INIT_OUT`, `MAIN[26][idx]` `CLK_SEL_TYPE`) with post-`nextpnr` conflict-free BFS routing over `knownPipS6` switches plus the 0-bit `CLKC` fixed wires (`CLKC_SEL<idx>_PLL -> S_GCLK_SITE<idx>` and `CLKC_GCLK<j> -> I1_GCLK_SITE<idx>`), verified by `checkRoutingS6` and Project Combine `--strict` decode (0 unexplained, 0 invalid). Unpaired `BUFGMUX` clock pads are refused cleanly.
- **Block RAM (`RAMB16_S*`, `RAMB16BWER`, `RAMB8BWER`)**: Initialized `INIT_xx` and `INITP_xx` contents verified end-to-end on both Spartan-3E and Spartan-6 with bit-for-bit hex readback directly from finished `.bit` frames.
- **Multipliers & DSP (`MULT18X18SIO`, `DSP48A1`)**: Explicit and inferred multipliers verified on both families. Fixed a Spartan-6 `DSP48A1` `TIEOFF` crash when `CARRYIN` or cascade inputs (`PCIN`/`BCIN`/`CARRYCASCIN`) are tied to constants.

## Performance & Caching

`scripts/open_experimental_spartan.py` caches unpacked chipdbs (`chipdb-*.bin`), unpacked device graphs (`devices/*.json`), and Node V8 bytecode (`NODE_COMPILE_CACHE`) under `--cache-dir` (default `<toolchain>/.cache/lr-v1`), automatically uses native Yosys (`fpgaflow-synth` / `yosys`, `--yosys auto`, override with `--yosys wasm` or `--yosys PATH`), and runs multi-seed PnR in parallel via Node `worker_threads` sharing the unpacked chipdb in a `SharedArrayBuffer` (`--jobs`, default auto up to 4). Stage timings are recorded in `result.json` (`timings_ms`, `yosys_backend`, `pnr_workers`).

Measured on `alu_crc_bench.v` (Windows 11, Node.js `v24.13.1`, `--jobs 4`, warm cache vs prior WASM sequential baseline):

| Part | Mode | Before (WASM, 1 worker) | After (Native Yosys + Cache + Parallel PnR) | Speedup | Slices / LUTs | Est. Fmax (Best Seed) |
|---|---|---:|---:|---:|---:|---|
| `XC3S250E-CP132-4` | 1-seed (`normal`) | 58.50 s | 45.81–57.94 s | 1.01–1.28x | 102 / 204 | 65.23 MHz (15.331 ns, seed 1) |
| `XC3S250E-CP132-4` | 4-seed (`normal`) | 134.72 s | 68.16–89.44 s | **1.51–1.98x** | 102 / 204 | **66.60 MHz** (15.016 ns, seed 3; vs 65.71 MHz) |
| `XC3S250E-CP132-4` | 8-seed (`high`) | — | 141.89 s | — | 102 / 204 | **66.60 MHz** (15.016 ns, seed 3) |
| `XC6SLX9-CSG324-2` | 1-seed (`normal`) | 11.99 s | 8.17–12.68 s | 0.95–1.47x | 48 / 187 | **71.62 MHz** (13.963 ns, seed 1; vs 71.16 MHz) |
| `XC6SLX9-CSG324-2` | 4-seed (`normal`) | 23.89 s | 13.17–17.14 s | **1.39–1.81x** | 48 / 187 | 73.28 MHz (13.647 ns, seed 3; vs 74.29 MHz) |
| `XC6SLX9-CSG324-2` | 8-seed (`high`) | — | 22.02 s | — | 48 / 187 | **77.27 MHz** (12.942 ns, seed 2; vs 74.29 MHz) |
| `XC6SLX9-CSG324-3` | 4-seed (`normal`) | 15.97 s | 11.91–18.78 s | up to **1.34x** | 48 / 187 | 84.93 MHz (11.774 ns, seed 4; vs 85.96 MHz) |
| `XC6SLX9-CSG324-3` | 8-seed (`high`) | — | 24.97 s | — | 48 / 187 | **91.19 MHz** (10.966 ns, seed 6; vs 87.08 MHz) |

Per-stage breakdown: unpacked `chipdb` load dropped from ~104–207 ms to ~5–17 ms (~12–20x faster), unpacked device load from ~264 ms to ~115–170 ms, and synthesis from ~27.3 s (WASM) to ~9.2–12.6 s (native Yosys) on `XC3S250E` and ~4 s on `XC6SLX9`. All 12 reference counter targets produce **12/12 byte-identical SHA-256 bitstreams** with native Yosys + parallel workers (`8.6–14.5 s` for 4-seed S3E/LX9/LX16, `44–49 s` for 4-seed LX45).

## Studio and CLI

Install Git, Node.js and npm on the host. From the source checkout or release handbook, run the following commands with the native CLI on your PATH. The installer uses a per-user directory and skips a working installation.

```sh
python scripts/native_tools.py install spartan
python scripts/native_tools.py test spartan --cli PATH_TO_FPGAFLOW
```

Open **Synthesis and bitstreams → Open bitstream tools** in Studio, choose the exact part and attach a UCF file.

| Studio setting | Standalone CLI | Behavior |
|---|---|---|
| Optimize for | `--opt-goal speed\|area\|fast` | Speed is the default. |
| Effort | `--effort normal\|high` | 4 seeds at normal effort, 8 at high effort, 1 for clockless combinational logic. |
| First seed and Route seeds | `--seed N --seeds M` | Start at seed N (default 1) and evaluate M consecutive seeds. |
| Startup clock | `--startup-clk Cclk\|JtagClk\|UserClk` | Default `Cclk`; read back from COR/COR1. |
| PROM output | `--prom-bin` | Also export header-stripped `design.bin`. |
| Synthesis backend | `--yosys auto\|wasm\|PATH` | Default `auto` (uses native `fpgaflow-synth`/`yosys` when found, else `@yowasp/yosys`). |
| Parallel workers | `--jobs N` | Max parallel PnR workers / native Yosys jobs (`0` = auto up to 4). |
| Cache directory | `--cache-dir PATH\|off` | Cache for unpacked chipdbs, devices, and Node V8 compile cache (default `<toolchain>/.cache/lr-v1`). If that folder is read-only, the driver uses a private folder in your user profile. |

## Tool versions

The [setup script](../../scripts/setup_spartan.py) installs these versions under the selected prefix:

- `silinx-fpga@0.6.2` (Apache-2.0) updated via sparse checkout of `packages/silinx-fpga` (Apache-2.0) from `pmnmalo/Silinx@4187f6f454b9585a6951ca68a683fa58296d3dd3`.
- `@yowasp/yosys@0.71.1284` (ISC)
- `@silinx/nextpnr-himbaechel-spartan3e@1.5.2` (ISC)
- `@silinx/nextpnr-himbaechel-spartan6@0.7.2` (ISC) + SHA-256-verified `chipdb-xc6slx9.bin.gz` (`dd1f30b36138007c160e164dd0e747bcb542ecf70efbfa07502572c1cb28ad3a`).
- `@silinx/nextpnr-himbaechel-xc7@0.7.0` (ISC)

## Software checks for the 12 reference parts

Sample multi-file HDL: [`samples/top.v`](samples/top.v) + [`samples/counter_core.v`](samples/counter_core.v) (8-bit synchronous enabled counter, 11 top-level port bits, default `Cclk`, 4 deterministic seeds). Full evidence: [`evidence.json`](evidence.json). All 12 targets reproduced byte-for-byte identical SHA-256 bitstreams and 100% Project Combine explanation (0 unexplained, 0 invalid).

| Device | Exact Part (`lib/open_spartan.tsv`) | Family | Sample UCF | Valid Pads | Bitstream (`design.bit`) | Header `b` | IDCODE | COR/COR1 (`Cclk`) | CRC Checks | Min Period / Fmax | `design.bit` SHA-256 |
|---|---|---|---|---:|---:|---|---|---|---|---|---|
| `XC3S100E` | `XC3S100E-CP132-4` | Spartan-3E | [`xc3s100e_cp132.ucf`](samples/xc3s100e_cp132.ucf) | 83 | 72,738 B | `3s100ecp132` | `0x01c10093` | `0x000031e5` | 2/2 OK | 3.498 ns / 285.88 MHz | `2c1ddcfd5dc6` |
| `XC3S250E` | `XC3S250E-CP132-4` | Spartan-3E | [`xc3s250e_cp132.ucf`](samples/xc3s250e_cp132.ucf) | 92 | 169,286 B | `3s250ecp132` | `0x01c1a093` | `0x000031e5` | 2/2 OK | 3.498 ns / 285.88 MHz | `425f85d7d9f6` |
| `XC3S500E` | `XC3S500E-FG320-4` | Spartan-3E | [`xc3s500e_fg320.ucf`](samples/xc3s500e_fg320.ucf) | 232 | 283,846 B | `3s500efg320` | `0x01c22093` | `0x000031e5` | 2/2 OK | 3.529 ns / 283.37 MHz | `4e63218ea7ac` |
| `XC3S1200E` | `XC3S1200E-FG320-4` | Spartan-3E | [`xc3s1200e_fg320.ucf`](samples/xc3s1200e_fg320.ucf) | 250 | 480,219 B | `3s1200efg320` | `0x01c2e093` | `0x000031e5` | 2/2 OK | 3.558 ns / 281.06 MHz | `cd5c1829306b` |
| `XC6SLX9` | `XC6SLX9-CSG324-2` | Spartan-6 | [`xc6slx9_csg324.ucf`](samples/xc6slx9_csg324.ucf) | 200 | 340,692 B | `6slx9csg324` | `0x04001093` | `0x3d00` | 2/2 OK | 2.092 ns / 478.03 MHz | `a02e92a19555` |
| `XC6SLX9` | `XC6SLX9-CSG324-3` | Spartan-6 | [`xc6slx9_csg324.ucf`](samples/xc6slx9_csg324.ucf) | 200 | 340,692 B | `6slx9csg324` | `0x04001093` | `0x3d00` | 2/2 OK | 1.692 ns / 590.98 MHz | `a02e92a19555` |
| `XC6SLX9` | `XC6SLX9-TQG144-2` | Spartan-6 | [`xc6slx9_tqg144.ucf`](samples/xc6slx9_tqg144.ucf) | 102 | 340,692 B | `6slx9tqg144` | `0x04001093` | `0x3d00` | 2/2 OK | 2.163 ns / 462.36 MHz | `27cd98a76602` |
| `XC6SLX9` | `XC6SLX9-TQG144-3` | Spartan-6 | [`xc6slx9_tqg144.ucf`](samples/xc6slx9_tqg144.ucf) | 102 | 340,692 B | `6slx9tqg144` | `0x04001093` | `0x3d00` | 2/2 OK | 1.767 ns / 566.09 MHz | `27cd98a76602` |
| `XC6SLX16` | `XC6SLX16-CSG324-2` | Spartan-6 | [`xc6slx16_csg324.ucf`](samples/xc6slx16_csg324.ucf) | 232 | 464,285 B | `6slx16csg324` | `0x04002093` | `0x3d00` | 2/2 OK | 2.092 ns / 478.03 MHz | `e6e73f2f7ad4` |
| `XC6SLX16` | `XC6SLX16-CSG324-3` | Spartan-6 | [`xc6slx16_csg324.ucf`](samples/xc6slx16_csg324.ucf) | 232 | 464,285 B | `6slx16csg324` | `0x04002093` | `0x3d00` | 2/2 OK | 1.692 ns / 590.98 MHz | `e6e73f2f7ad4` |
| `XC6SLX45` | `XC6SLX45-CSG324-2` | Spartan-6 | [`xc6slx45_csg324.ucf`](samples/xc6slx45_csg324.ucf) | 218 | 1,484,493 B | `6slx45csg324` | `0x04008093` | `0x3d00` | 2/2 OK | 2.092 ns / 478.03 MHz | `f3f09a1f7879` |
| `XC6SLX45` | `XC6SLX45-CSG324-3` | Spartan-6 | [`xc6slx45_csg324.ucf`](samples/xc6slx45_csg324.ucf) | 218 | 1,484,493 B | `6slx45csg324` | `0x04008093` | `0x3d00` | 2/2 OK | 1.692 ns / 590.98 MHz | `f3f09a1f7879` |

## Verification & Regression Suites

```sh
python scripts/open_spartan_catalog.py --toolchain PATH --source-dir work/xilinx --check
python -m unittest discover -s tests/nextpnr -p test_open_spartan_packages.py
python tests/nextpnr/test_open_experimental_spartan.py --focused
python tests/nextpnr/test_open_spartan_features.py
python tests/nextpnr/test_open_experimental_spartan.py
```

## Known Limitations

- **Hardware verification:** Bitstreams are software-verified only (`verified_on_hardware: false`).
- **Unsupported upstream dies & speed grades:** Upstream `pmnmalo/Silinx` (checked through `silinx-fpga@0.6.2` and GitHub HEAD `eda4aa15a8de`) and `pmnmalo/nextpnr-spartan` ship routing graphs and chipdbs only for `XC3S100E`, `XC3S250E`, `XC3S500E`, `XC3S1200E`, `XC6SLX9` (also backing `XC6SLX4`/`XA6SLX4`), `XC6SLX16`, and `XC6SLX45`. `XC3S1600E` (research-only upstream without routing graph or chipdb), `XC6SLX25`/`LX75`/`LX100`/`LX150`, and `T` transceiver variants have no upstream routing graphs or chipdbs and remain refused. Spartan-3E `-5` has no fitted timing model upstream (`SPEED_4` only) and remains refused.
- **Spartan-6 `DCM_SP` & `PLL_ADV`:** `chipdb-xc6slx*.bin.gz` omits 440 `CMT_DCM` and 236 `CMT_PLL` PIPs, `physS6` lacks `DCM_SP`/`PLL_ADV`/`BUFIO2` packing, and Silinx lacks a Spartan-6 CMT DRP/filter parameter compiler and STA model. Both remain strictly refused without exporting `.bit`.
- **10 unroutable `XC6SLX45` edge sites (42 of 7,813 bonds):** `BIOB_SINGLE_ALT_X24Y0` (2 sites) and `LIOB_X0Y{16,32}`/`RIOB_X37Y{16,32}` (8 sites) have their 0-bit IOB/IOI PIPs absent from Silinx's shipped `chipdb-xc6slx45.bin.gz`. They are excluded from `lib/open_spartan_pins.tsv` and cleanly refused if requested.

## Switched output enables and bidirectional pins

[Tri-state readback results](tristate.csv) cover XC6SLX9-TQG144-2, XC6SLX16-FTG256-2, XC6SLX45-CSG324-2 and XC3S250E-CP132-4. The [sample](samples/tristate.v) puts one output and one bidirectional pin on each edge. Each pair shares a disable signal. The four pairs use a register, an input, its inverse and a two-input XOR. Three extra LX9 runs rotate the assignments so every source drives every edge. The other designs use the original orientation. All results are unverified on hardware.

Run from the repository root with the pinned Silinx kit installed. The optional `--rotate` runs the three extra builds. The driver exports `design.bit`, `result.json` and `routed.xdl` on success.

```powershell
python tests/nextpnr/test_open_spartan_features.py --tristate-only --rotate
python scripts/open_experimental_spartan.py --toolchain "$env:LOCALAPPDATA\LogicRook\silinx" --device XC6SLX9-TQG144-2 --top top --source results/open-spartan/samples/tristate.v --ucf results/open-spartan/samples/tristate_9.ucf --seeds 1 --jobs 1 --out tri-lx9
```

The Spartan-6 router database omits the T pin switches. Placement includes the T sinks. After nextpnr routes the other sinks, the driver extends each enabled net over free nodes in Silinx's device graph. OLOGIC2 can route D1 to OQ and T1 to TQ independently on the same site. The checker permits that pair and retains endpoint, configuration and node ownership checks. The driver adds the missing switches in memory. The kit and its on-disk caches need no patch.

Project Combine maps OLOGIC[0] T1 to IMUX_LOGICIN[45] and OLOGIC[1] T1 to IMUX_LOGICIN[24] on IOI_WE and IOI_SN. In Project Combine coordinates, the direct T path selects MUX_T at MAIN[28][41] or MAIN[28][22] and bypasses the first register rank at MAIN[27][1] or MAIN[27][19], respectively. The D1 path enables the OLOGIC and the output buffer. A high T releases the pin. The input route uses the IOB input buffer and ILOGIC, including the selectable path from the other IOB of the pair.

The standalone decoder reads each finished image and checks both CRCs, every set bit and mux validity. For the six Spartan-6 images it follows the decoded switches and fixed connections back to the pad, LUT or FF, checks the FF data mux and LUT contents and evaluates all 16 combinations of previous data, current data, enable input and external drive. These matched [Icarus RTL simulation](samples/tristate_tb.v) on all six images. Removing a MUX_T bit and repairing both CRCs fails the decoded comparison. This is a functional check of the sample, without timing or clock-tree simulation. The decoder uses Project Combine independently of Silinx and XDL. The new T path encoding and its decoder share Project Combine as the source of bit locations. For Spartan-3E the test checks eight T1 routes in XDL and the corresponding decoded O1 and non-inverted T1 selections. There is no Spartan-3E decoded simulation.

The sample uses LVCMOS33 and bonded output-capable pins. A permanently disabled Spartan-6 output is refused with its name and location before bit generation. Unknown pad features and congested enable routes can still prevent a build. On an alternate CP132 assignment, Silinx lacked output and T1 settings for N3 and refused the image. No package or device was added to the catalog.

### Measurements

On the shared Windows host with native Yosys, one seed and one job, the LX9 register-enable reproducer failed after 5.74 s before the fix and built in 6.26 s on the first successful version (one LUT, one FF, 52 PIPs). The plain-output control took 4.83 s before and 4.07 s after, both with 51 PIPs and SHA-256 `ea22a5eb5f66bfb7f691b479431b0392a95bdd3362150d73eca755210ce45f00`. Later runs under heavier load took 8.68 s and 6.52 s respectively. These are single-run wall times. The CSV records the driver's internal runner time, excluding Python setup and independent decoding. The 12 existing counter images reproduced the published SHA-256 values by replaying their selected seeds.

Indexing set bits by frame lets the decoder skip all-zero items. On the same LX9 control and eight-pin images, one in-process comparison took 7.748 and 8.839 s with the original dense walk, then 0.268 and 0.272 s with the index. Both walks returned identical reports, including the active features.

### Data provenance

All Project Combine files below are from revision `234343d23e737e57f2727630e19008b509d7d522` (0BSD).

| Input | SHA-256 |
| --- | --- |
| [Spartan-6 bits, bonds and routing](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/spartan6.txt) | `013c6f0d3a3b7c1be6a345e522f8e0ad1f23ae1d5627b40c89dfb066358e46d9` |
| [Spartan-3E bits and bonds](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/spartan3.txt) | `40802d9fa2c64a7b30911fe4a8246aaf443c43d5e383cba16dc788ad05983131` |
| [Spartan-3E corner switch boxes](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/public/virtex2/src/expand.rs) | `89ded8b5a57d7173c4def320cf77060e4720d94163ca04a73334d024487be2a1` |
| [Spartan-3E side DCM positions](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/public/virtex2/src/chip.rs) | `9be0d7cebe0c717de6317a9a32df2d5b42aeb67e62795f1a8dee6a1f6d21263c` |
