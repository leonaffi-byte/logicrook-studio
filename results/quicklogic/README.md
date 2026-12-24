# QuickLogic EOS S3 bitstreams

Studio and the [native bitstream command](../bitstreams/README.md#quicklogic-eos-s3) use the [standalone driver](../../scripts/quicklogic_build.py) to build EOS S3 eFPGA images with Yosys, VPR and quicklogic-fasm. Use **Synthesis and bitstreams…** in the project menu or run `fpgaflow bitstream`. The native command returns **3** on successful export of an unverified image. The script’s own exit codes below apply only when invoked directly.

**Status:** checked in software. No image has been loaded into a chip.

## Set up

You need x86-64 Linux or WSL with `python3` (3.8 or later), `bash` and `make`. The tests also need Icarus Verilog. Setup needs no root access. It downloads about 300 MB, installs 1.2 GB and pre-builds a compact bit-indexed `ql732b.fast.pickle` database for fast assembly and disassembly.

    python3 scripts/setup_quicklogic.py --prefix ~/eos-s3-tools

Everything goes into that one new directory, and deleting it removes the tools. Each of the 55 downloads is pinned by URL and SHA-256 in `lib/quicklogic_lock.tsv`. They come from the F4PGA project's storage, conda-forge, the litex-hub conda channel, GitHub and PyPI. The Anaconda `defaults` channel is not used. LogicRook does not redistribute these files; check their licenses before you do.

From Windows, run the same commands inside WSL and keep the prefix on the Linux disk:

    wsl -d Ubuntu-24.04
    cd PATH_TO_LOGICROOK_STUDIO

## Build

    python3 scripts/quicklogic_build.py --toolchain ~/eos-s3-tools \
      --part EOS3FF512-PDN64 --top counter --clock clk=20 \
      --pcf results/quicklogic/examples/counter.pcf \
      --out ~/counter-out results/quicklogic/examples/counter.v

A standalone build takes about 21–23 seconds for small clocked designs (down from 35–40 seconds before this round, and ~63 seconds with the upstream multi-pass wrapper):

- Yosys synthesis skips the 8,500-line `ram_sim.v`/`ram_map.v` passes on designs without block RAM, skips unused `_synth.v` output, and combines `yosys_fixup_cell_names` + `yosys_split_inouts` into one Python process.
- VPR `--pack` runs without loading the 248 MB Cap'n Proto routing resource graph; place, route, and timing analysis run in one VPR invocation per seed using `--inner_num 2 --incremental_reroute_delay_ripup on` and the pre-built binary routing graph, router lookahead, and placement delay lookup.
- Clocked builds run `--seeds 2` parallel VPR placement seeds by default (configurable from 1 to 8; `--no-clock` uses 1) and keep the highest-Fmax timing-met placement, recovering CRC speed from 79.7 to **91.6 MHz** (above the earlier 83.3 MHz).
- Bitstream assembly, round-trip disassembly/reassembly verification, FASM decoding, and flash/header/debugger export run in one Python process backed by the bit-indexed `ql732b.fast.pickle` cache (lazily built once per toolchain prefix or under `~/.cache/logicrook/`), bypassing textX re-parsing on the ~96k-line readback FASM.

| Part | Package |
|---|---|
| EOS3FF512-PDN64, EOS3FLF512-PDN64, EOS3CF512-PDN64, EOS3CLF512-PDN64, EOS-S3-PD64 | 64-ball BGA |
| EOS3FF512-WRN42, EOS3FLF512-WRN42, EOS3CF512-WRN42, EOS3CLF512-WRN42, EOS-S3-WR42 | 42-ball WLCSP |
| EOS-S3-PU64 | 64-pin QFN, used on QuickFeather |

The pin file takes one `set_io <port> <pin>` per line. Every port bit needs a pin. Pins can be package names or `IO_<n>`, covering both `IO_0`..`IO_31` (`BIDIR`/`CLOCK`) and `IO_32`..`IO_45` (`SDIOMUX`, routed via `ASSP` `FBIO_In`/`FBIO_Out`/`FBIO_Out_En` and verified in the decoded netlist). Input, output, and bidirectional `inout` pads are supported on both `BIDIR` and `SDIOMUX` pins.

Give every clock with `--clock NAME=MHZ`, using the port name or the net name for a clock that comes from the SoC. Use `--no-clock` for a design with none. Add `--extra FILE` for `` `include `` and `$readmemh` files.

For the standalone script, exit code 0 means an image was exported, 1 means the build was refused or failed, and 3 means setup or hold timing was not met. No image is written unless the code is 0.

| Output | Use |
|---|---|
| `<top>.bit` | raw configuration data |
| `<top>.bin` | flash image with the QORC header |
| `<top>_bit.h` | C header for loading from Cortex-M4 firmware |
| `<top>.jlink`, `<top>.openocd` | debugger scripts that load the fabric |
| `<top>_iomux.*` | pin multiplexer settings, needed as well as the image |
| `<top>_ram.mem` | Cortex-M4 BRAM init table (`<32-bit addr>:<18-bit word>`), exported only when initialized block RAM is present |
| `<top>.decoded.v` | Verilog recovered from the finished image (including `BIDIR` `inout`, `SDIOMUX`, `PB-RAM` with `INIT`, and `PB-MULT`) |
| `result.json`, `report_timing.*.rpt`, `tools.log` | settings, hashes, setup/hold timing and logs |

For loading, follow the [QORC SDK](https://github.com/QuickLogic-Corp/qorc-sdk).

### Initialized block RAM (`<top>_ram.mem`)

On EOS S3, block RAM initial contents (`RAM.RAM.INIT` features in FASM) are **not** stored inside `<top>.bit`. Instead, `quicklogic-fasm` writes them to a separate memory-mapped initialization table (`<top>_ram.mem`, lines of `0x<addr>:0x<18-bit-word>` targeting the Cortex-M4 BRAM aperture: `X33Y2 -> 0x40018000`, `X33Y16 -> 0x40019000`, `X1Y30 -> 0x4001A000`, `X18Y30 -> 0x4001B000`). The Cortex-M4 firmware must write `<top>_ram.mem` into those addresses after configuring the eFPGA bitstream and before releasing user reset. The driver independently reads `<top>_ram.mem` back, checks every `RAM.RAM.INIT` bit against the routed FASM, records `ram_init_file`, `ram_init_words`, and `ram_init_note` in `result.json`, and reconstructs `#(.INIT(18432'h...))` on the decoded `ram8k_2x1_cell_macro` for simulation.

## QuickFeather clocks

QuickFeather designs normally take their clock from the SoC. Instantiate `qlal4s3b_cell_macro` and use `Clk_C16` and `Clk_C16_Rst`, as in [quickfeather.v](examples/quickfeather.v). Older QORC examples call these ports `Sys_Clk0` and `Sys_Clk0_Rst`; this Yosys rejects those names. The M4 firmware must enable the clock and release the reset. External clocks on `PU64` clock pins (such as `63` / `IO_7`, as in [mult.v](examples/mult.v)) are also supported.

## What was tested

In clean sequential runs on the same WSL host, `counter` dropped from **39.81 s** to **21.46 s** (122.6 MHz) and `crc` dropped from **35.45 s** to **22.85 s** while its estimated Fmax rose from **79.7 MHz** to **91.6 MHz** (via `--seeds 2`). `bram` also rose from 40.8 to **41.6 MHz**.

| Example | Part | Resources | Estimated speed | Decoded image against source |
|---|---|---|---|---|
| counter | EOS3FF512-PDN64 | 4 logic cells | 122.6 MHz | 2,000 cycles equal |
| crc | EOS3FF512-WRN42 | 8 logic cells | 91.6 MHz | 2,000 cycles equal |
| partial | EOS-S3-PD64 | 2 logic cells | 238.4 MHz | 2,000 cycles equal |
| quickfeather | EOS-S3-PU64 | 38 logic cells, 1 ASSP | 18.8 MHz | 70,000 cycles equal |
| bram | EOS3CLF512-WRN42 | 15 logic cells, 1 RAM | 41.6 MHz | 2,000 cycles equal |
| mult | EOS-S3-PU64 | 35 logic cells, 1 MULT | 29.9 MHz | 2,000 cycles equal |
| lutrom | EOS3CF512-PDN64 | 6 logic cells (`--no-clock`, `--extra`) | combinational | 64 cycles equal |
| reginit | EOS3FF512-PDN64 | 4 logic cells (0/1 init values + sync reset) | 101.6 MHz | 2,000 cycles equal |
| sdiobidir | EOS3FF512-PDN64 | 4 logic cells, 3 `PB-SDIOMUX`, `BIDIR` + `SDIOMUX` `inout` | 179.1 MHz | 2,000 cycles equal |
| negbram | EOS3CLF512-WRN42 | 15 logic cells, 1 RAM (`negedge` BRAM clock inverted in fabric) | 40.6 MHz | 2,000 cycles equal |
| initbram | EOS3CLF512-WRN42 | 13 logic cells, 1 RAM (`initbram_ram.mem`, 512 words) | 52.0 MHz | 2,000 cycles equal |

- Every build disassembles its own image, checks that each routed feature is present, reassembles it to the exact same bytes, and (when present) checks every `RAM.RAM.INIT` feature against `<top>_ram.mem`.
- Register initial values (`0` and `1`) are legalized with `dfflegalize -cell ... 0` (NOT-gate push-back around 0-initialized `logic_cell_macro` flip-flops) before `synth_quicklogic` runs `ffs_map.v`.
- Negative-edge block RAM clocks (`CLK1S_*`/`CLK2S_* == 1`) are rewritten into fabric `inv` cells on `CLK1_*`/`CLK2_*` before `ram_map.v` drops the polarity pins; inverted `ASYNC_FLUSH_S*` and dynamic polarity remain refused fail-closed.
- The bitstream decoder works around upstream `VModule.parse_bels` vector-output pruning, emits `ram8k_2x1_cell_macro` polarity pins and `#(.INIT(...))` from `<top>_ram.mem`, emits `gpio_cell_macro` interface pins for `BIDIR` `inout` pads, and decodes `SDIOMUX` (`IO_32`..`IO_45`) inputs, outputs, and `inout` pads from `ASSP` `FBIO_*` ports.
- The test drops routed features from `counter` and rebuilds the image, to show that the comparison notices faults. An unmodified control must match. The last run caught four of five; the fifth did not affect the outputs.
- Seventeen bad or unsupported inputs are refused fail-closed without exporting an image, including missing/wrong/duplicate pins, bad `--seeds`, unconstrained clocks, failed timing, inferred latches, combinational feedback loops, and inverted/dynamic BRAM flush polarity.

The full output is in [test.txt](test.txt) and the settings and hashes are in [summary.json](summary.json). To repeat it with three parallel builds (each clocked build runs 2 VPR seeds):

    python3 tests/nextpnr/test_quicklogic.py --toolchain ~/eos-s3-tools --work ~/eos-s3-test --jobs 3

## Limits

- **Not tested on hardware.** The assembler and decoder share one bit database, so an error in that database would not show up here.
- **Register initial value power-up assumption:** `logic_cell_macro` in upstream `cells_sim.v` initializes `QZ_r <= 1'b0`, and `dfflegalize -cell ... 0` relies on fabric flip-flops powering up low (or being cleared by the fabric configuration reset) to emulate `init=1` via input/output inversion. Designs targeting hardware should still include an explicit reset if deterministic post-config reset is required.
- **Initialized block RAM firmware step:** `<top>_ram.mem` is NOT embedded in `<top>.bit` and must be loaded by Cortex-M4 firmware into `0x40018000`–`0x4001BFFF` before releasing user logic reset.
- **Inverted BRAM flush (`ASYNC_FLUSH_S*`) and dynamic BRAM clock/flush polarity** remain refused because upstream `ram_map.v` silently ignores those pins.
- **Latches and combinational loops** remain refused fail-closed.
- **Speed figures** are VPR estimates for the slow corner. Paths to and from pins are not constrained. Both setup slack (`worst_setup_slack_ns`) and hold slack (`worst_hold_slack_ns`) must be non-negative to export.
- The `quickfeather` simulation runs 70,000 cycles, so the top bits of its 24-bit counter never toggle in it.
- Only Verilog and SystemVerilog sources are accepted.
- PolarPro 3 (CSSP) and K6N10f parts are not supported here. The published package used here covers only EOS S3 (`PD64`, `PU64`, `WR42`).
