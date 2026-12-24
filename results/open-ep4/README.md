# DE0-Nano · Cyclone IV E EP4CE22F17

Experimental, open software flow for the 1.2 V Cyclone IV E EP4CE22 in the 256-ball FBGA (`F17`) package, built on the DE0-Nano board profile. A build requires Python 3.9+, Yosys with ABC and the pinned [EP4CE22 open mapping and router](https://github.com/AssassinK786/ep4ce22-bitstream/tree/f49270c3d4251d41f90c5db405c020984896fc01). Upstream publishes Apache 2.0 code and CC BY 4.0 mapping data in the fuzz directory. The archive retains the authors' notices. No Quartus installation, vendor database, cloud build or programming step is involved.

Run in PowerShell from the Studio source directory. Download the archive once. The driver checks its SHA-256 before extraction.

~~~powershell
$kit = "$env:LOCALAPPDATA\LogicRook\open-ep4"
New-Item -ItemType Directory -Force $kit
Invoke-WebRequest https://codeload.github.com/AssassinK786/ep4ce22-bitstream/tar.gz/f49270c3d4251d41f90c5db405c020984896fc01 -OutFile "$kit\kit.tgz"
python -I scripts/open_ep4.py --toolchain $kit --device EP4CE22F17C6 --top top --pins results/open-ep4/pins.tsv --source results/open-ep4/top.v --yosys ../../gui/target/release/toolchain/bin/fpgaflow-synth.exe --out new-run
python -I tests/nextpnr/test_open_ep4.py -v
~~~

## Exact ordering codes

Supported exact part codes are stored in [`lib/open_ep4.tsv`](../../lib/open_ep4.tsv) (`device<TAB>part`):

- `EP4CE22F17A7` (1.2 V, Automotive, speed grade 7, F17)
- `EP4CE22F17C6` (1.2 V, Commercial, speed grade 6, F17 — DE0-Nano baseline)
- `EP4CE22F17C7` (1.2 V, Commercial, speed grade 7, F17)
- `EP4CE22F17C8` (1.2 V, Commercial, speed grade 8, F17)
- `EP4CE22F17I7` (1.2 V, Industrial, speed grade 7, F17)

All five share the same EP4CE22 silicon die, 256-ball F17 package pinout, 1.2 V core rail (`VCCINT`) and 718,569-byte uncompressed RBF layout. No static timing analysis is performed: neither the Intel Cyclone IV Device Datasheet (`CYIV-53001`) nor upstream `ep4ce22-bitstream` publishes fixed worst-case internal LUT4 or local/C4/R4 interconnect delays (Intel delegates path timing to Quartus Timing Analyzer), so timing estimates are intentionally omitted rather than invented.

Excluded on purpose:

- **1.0 V low-power (`L`) parts** (`EP4CE22F17C8L`, `EP4CE22F17C9L`, `EP4CE22F17I8L`): different core supply voltage and SEU/error-detection support; unverified against the 1.2 V DE0-Nano baseline.
- **Other EP4CE22 packages** (`EP4CE22E22*` EQFP-144, `EP4CE22U14*` UBGA-256): different ballout and unmeasured pin paths.
- **Other Cyclone IV E densities** (`EP4CE6`–`EP4CE115`): different bitstream frame geometry and routing tables (checked upstream `ep4ce22-bitstream` HEAD `f49270c3`, `14sea/Cyclone_CRAM_Mapper` for EP4CE6 at ~19% LI emittability, `kalj/c10lp` for Cyclone 10 LP, and `prjcombine` — none provide an end-to-end open bitstream database for other Cyclone IV dies yet).

## Supported HDL and pins

Use one or more `--source` files in compilation order. The driver accepts standalone Verilog and the SystemVerilog subset supported by Yosys. Specify the top module with `--top`. Assign each scalar or vector bit once with `port pin` in a TSV, optionally using the `PIN_` prefix. The clock input can have any simple name and must use `R8`. It must clock each register directly on its rising edge.

Example with [eight LEDs](leds.tsv) and a [25-bit counter](counter.v) in the native CLI from the project directory:

~~~powershell
fpgaflow build --native --device EP4CE22F17C6 --top top --constraints results/open-ep4/leds.tsv results/open-ep4/counter.v -o counter-run
~~~

Each pin bundle switches on a complete group of output paths. To avoid enabling unexpected drivers, assign **all** outputs of one row and no others. All supported groups use the `R8` clock. LED0 is `A15`. The eight LEDs in order are `A15 A13 B13 A11 D1 F3 B1 L3`. The four GPIO outputs are `C11 B11 A12 B12`. The four measured GPIO inputs are `D11`, `D12`, `E10`, and `E11`.

| Outputs | Additional inputs | Bundle |
|---|---|---|
| LED0 only | None | `out31` |
| All eight LEDs | None | `out31` |
| LED0 and all four GPIOs | None | `gpio32n` |
| All eight LEDs and all four GPIOs | None | `gpio32` |
| All eight LEDs | One or more of `J15 E1 M1 T8 B9 M15` (keys and switches) | `all` (or `all_lab32` fallback) |
| All eight LEDs and all four GPIOs | One or more of `J15 E1 M1 T8 B9 M15` | `all_gpio` (`io_paths_all` + `gpio32n`, up to 19 pins) |
| LED0 only | One of `D11`, `D12`, `E10`, `E11` | `d11_a15`, `d12_a15`, `e10_a15`, `e11_a15` |
| All eight LEDs | One of `D11`, `D12`, `E10`, `E11` | `d11_out31`, `d12_out31`, `e10_out31`, `e11_out31` |
| LED0 and all four GPIOs | One of `D11`, `D12`, `E10`, `E11` | `d11_gpio32n`, `d12_gpio32n`, `e10_gpio32n`, `e11_gpio32n` |
| All eight LEDs and `C11` | `D11` | `gpioin2` |
| All eight LEDs and all four GPIOs | One of `D11`, `D12`, `E10`, `E11` | `gpioin`, `gpioin_D12`, `gpioin_E10`, `gpioin_E11` |
| All eight LEDs | One or more of `J15..M15` plus one of `D11`, `D12`, `E10`, `E11` | `all_d11`, `all_d12`, `all_e10`, `all_e11` |
| All eight LEDs and all four GPIOs | One or more of `J15..M15` plus one of `D11`, `D12`, `E10`, `E11` | `all_gpio_d11`, `all_gpio_d12`, `all_gpio_e10`, `all_gpio_e11` (up to 20 pins) |

All 21 composite bundles (`all_gpio`, plus `{d11,d12,e10,e11}_{a15,out31,gpio32n}`, `all_{d11,d12,e10,e11}`, `all_gpio_{d11,d12,e10,e11}`) are assembled at runtime in the temporary build directory exclusively from zero-overlap, zero-conflict measured tables already inside the pinned archive (`fuzz/io_paths_all.json`, `fuzz/io_paths_out31.json`, `fuzz/gpio32n.json`, `fuzz/gpioin_D11_pinbits.json`, and `fuzz/gpioin_{D12,E10,E11}.json` minus `fuzz/gpioin_none_resid.json`, which matches `gpioin_D11_pinbits.json` bit-for-bit on `D11` and isolates each pin's own periphery and CRAM route bits).

### Logic and I/O rules (and remaining limitations)

- **Inputs without forced pipeline delay (including unused inputs)**: An input pin feeding a single bare power-up-low `$_DFF_P_` absorbs that register at the input slot. An input pin feeding combinational LUTs, arithmetic carry chains, multiple registers, or directly feeding an output gets a 0-cycle combinational pass-through LE (`ff=None`) at the measured input slot — no hidden input register is inserted. Declared data inputs that have no readers in the synthesized netlist (`mode="unused"`) are now accepted, left unrouted while keeping their bundle slot reserved, and listed in `summary.json` under `unused_inputs`.
- **Registered, inverted, and zero-latency combinational outputs**:
  - A dedicated unshared register on an LED or GPIO absorbs directly into its output slot (and LEDs support power-up-high or explicit `~q` inversion through `fuzz/io_out_invert.json` with 0 added latency).
  - **Arbitrary combinational outputs** (multi-input LUT expressions, arithmetic carry outputs, inverted or power-up-high registers on GPIO pins, shared registers fanning out to multiple outputs, direct input-to-output paths, and constant `1'b0`/`1'b1` outputs) map to a 0-cycle combinational-only LE (`ff=None`) at the measured output slot — absorbing an unshared single-fanout LUT directly or inserting a 0-cycle combinational buffer LUT otherwise. Because the slot has no flip-flop, both of the slot's frame-+8 `C2BUF` bits (`combout -> LE_BUFFER_I<n>` and `I<n+1>`) are set to `1` while `FFUSED` stays `0`.
  - **Pure combinational designs (0 registers)** are supported (with `R8` still assigned as the board clock pin).
- **Still unsupported**: Undriven output nets, aliased or constant input pads, clock-as-data or clock-to-output (tested `BLK_CLK_BUF_I5 -> BLK_CLK_LIM_I5 -> LOCAL_INTERCONNECT_I8 -> LCCOMB`: causes 3 `FEAT`/`LI-OR` conflicts and clears `LABCLKSEL` without a clocked FF), tri-state/bidirectional pins (no decoded OE bits in upstream), multiple GPIO inputs simultaneously (`D11` + `D12` etc., which share `(38, 32, 10)`), and unmeasured pad groups or hard blocks (M9K, multipliers, PLLs).
- **Safety note**: **GPIO pins can drive external equipment.** The examples are for software tests. Do not load them onto a board.

## What was measured

Small designs try the original 1-, 2-, and 3-LAB column-38 vertical-only layouts first (preserving exact bitstreams for the original benchmarks), with tier-ordered fallback across `all` / `all_lab32`. Medium designs expand across the **24 board-proven multi-column clock trees** in `fuzz/proven_trees.json` (columns 34–41, rows 29–33, up to 7 LABs / 112 LEs). Larger designs automatically expand into **Tier 3 measured 8–14 LAB clock trees** (`fuzz/clock_tree_L*.json` + `.clk.json`) strictly inside rows 23–33 (outside JTAG rows 18–21, where clock-tree residuals collide with `PIN`/`ROUTE`/`LUT`/`LEUSED`), up to **192 registers** (`MAX_REGS = 192`). Filtering out 88 lane-wrapping `col_vert_38` chain entries, adding a fallback option-backtracking LAB router (`solve_bt`), and using a folded Hamiltonian-loop initial placement for >7-LAB chains allow **160 registers / 160 LEs across 10 column-38 LABs** (`ring160`, 100% LE density, 0 feed-throughs, 0 emission conflicts). Beyond 160 registers in column 38, 12–14 LAB multi-column trees are currently bounded by column-37 `LABCLK` spine-frame (`1837`) conflicts on rows 23–24, which remain refused fail-closed.

Performance improvements: selective archive extraction (skipping ~1,000 unused files while still hashing the full `kit.tgz`) plus a table-driven CRC-16/MODBUS implementation and 40-frame incremental baseline CRC repair reduced `unpack + prepare` setup time from **1.90 s** to **0.71 s** (`prepare` dropped from 1.21 s to 0.086 s, 14× faster), and fast `$alu` fallback + bounded solver backtracking cut the full test suite from **62.63 s** (19 designs) to **38.58 s** (**27 designs**).

The generic four-input LUT pass establishes a reference size. For large arithmetic designs the adapter tries dedicated carry chains and falls back to LUTs if the chain does not place. The 25-bit counter used 25 LEs including its registers (32 generic LUTs before placement), while the 64-bit counter (`cnt64`) placed 84 generic LUT4s / 85 LEs / 64 registers across 6 board-proven LABs.

The [tests](../../tests/nextpnr/test_open_ep4.py) (with no skips) produced **27 distinct 718,569-byte RBFs** across all five exact `EP4CE22F17` part codes on Windows using Yosys 0.70+post. The [records](builds.csv) contain the hashes and check counts.

| Design | Device | Assignments | LEs | LAB sites |
|---|---|---|---:|---|
| [Original shift register](top.v) | `EP4CE22F17C6` | [Single LED](pins.tsv) | 6 | `38x31` |
| Two-file SystemVerilog and Verilog counter in the test | `EP4CE22F17C6` | [Single LED](pins.tsv) | 3 | `38x31` |
| [Counter with carry chain](counter.v) | `EP4CE22F17C6` | [Eight LEDs](leds.tsv) | 25 | `38x31`, `38x32` |
| [64-bit LUT4 counter (84 generic LUTs)](cnt64.v) | `EP4CE22F17C6` | [Eight LEDs](leds.tsv) | 85 | `37x30`–`37x32`, `38x30`–`38x32` |
| [Six data inputs, eight LEDs](switches.v), top `sw` | `EP4CE22F17C6` | [Key and switch pins](switches.tsv) | 14 | `38x30`, `38x31` |
| [Direct combinational inputs + inverted LEDs](direct_sw.v), top `sw` | `EP4CE22F17C8` | [Key and switch pins](switches.tsv) | 14 | `38x30`, `38x31` |
| [Unused declared data inputs (4 of 6 unused)](unused_in.v), top `sw` | `EP4CE22F17A7` | [Key and switch pins](switches.tsv) | 10 | `38x30`–`38x32` |
| [Pure combinational 0-FF logic + pass-through + constants](comb_out.v), top `sw` | `EP4CE22F17C6` | [Key and switch pins](switches.tsv) | 14 | `38x30`, `38x31` |
| [Pure combinational 0-FF 12-output 3-LAB logic (14 generic LUTs)](comb_wide.v) | `EP4CE22F17C6` | [20-pin `D12` composite](all_gpio_d12.tsv) | 21 | `38x30`–`38x32` |
| [Mixed registered/inverted/combinational LEDs + GPIOs + shared FF](comb_seq.v) | `EP4CE22F17C7` | [LED and GPIO pins](gpio.tsv) | 16 | `38x31`, `38x32` |
| [Twelve outputs](gpio.v) | `EP4CE22F17C6` | [LED and GPIO pins](gpio.tsv) | 12 | `38x31`, `38x32` |
| [`D11` input + combinational LED0 only](d11_led0.v) | `EP4CE22F17A7` | [`D11` + LED0](d11_led0.tsv) | 6 | `38x31`, `38x32` |
| [`D11` input + eight LEDs](d11_leds.v) | `EP4CE22F17I7` | [`D11` + LEDs](d11_leds.tsv) | 9 | `38x31`, `38x32` |
| [`E10` input + eight LEDs](d11_leds.v) | `EP4CE22F17C7` | [`E10` + LEDs](e10_leds.tsv) | 9 | `38x31`, `38x32` |
| [`E11` input + combinational LED0 only](d11_led0.v) | `EP4CE22F17C8` | [`E11` + LED0](e11_led0.tsv) | 6 | `38x31`, `38x32` |
| [19-pin keys/switches + eight LEDs + four combinational GPIOs](all_gpio.v) | `EP4CE22F17C8` | [19-pin composite](all_gpio.tsv) | 19 | `38x30`–`38x32` |
| [20-pin keys/switches + `D11` + eight LEDs + four combinational GPIOs](all_gpio_d11.v) | `EP4CE22F17C6` | [20-pin composite](all_gpio_d11.tsv) | 23 | `38x30`–`38x32` |
| [20-pin keys/switches + `D12` + eight LEDs + four combinational GPIOs](all_gpio_d11.v) | `EP4CE22F17A7` | [20-pin `D12` composite](all_gpio_d12.tsv) | 23 | `38x30`–`38x32` |
| [GPIO input `D12` direct combinational fanout](gpio_rx.v) | `EP4CE22F17A7` | [`D12` group](gpio_d12.tsv) | 13 | `38x31`, `38x32` |
| [GPIO input `E10` direct combinational fanout](gpio_rx.v) | `EP4CE22F17C7` | [`E10` group](gpio_e10.tsv) | 13 | `38x31`, `38x32` |
| [GPIO input `E11` direct combinational fanout](gpio_rx.v) | `EP4CE22F17C8` | [`E11` group](gpio_e11.tsv) | 13 | `38x31`, `38x32` |
| [Forty-register shift](shift.v) | `EP4CE22F17C6` | [Single LED](pins.tsv) | 40 | `38x30`–`38x32` |
| [48-register twisted ring](ring.v) | `EP4CE22F17C6` | [Single LED](pins.tsv) | 48 | `38x30`–`38x32` |
| [56-register LFSR on eight LEDs](wide.v) | `EP4CE22F17I7` | [Eight LEDs](leds.tsv) | 56 | `37x32`, `37x33`, `38x31`, `38x32` |
| [80-register twisted ring](ring80.v) | `EP4CE22F17C7` | [Single LED](pins.tsv) | 80 | `37x30`–`37x32`, `38x30`–`38x32` |
| [152-register twisted ring](ring152.v) | `EP4CE22F17C7` | [Single LED](pins.tsv) | 152 | `38x23`–`38x32` (10 LABs) |
| [160-register twisted ring](ring160.v) | `EP4CE22F17I7` | [Single LED](pins.tsv) | 160 | `38x23`–`38x32` (10 LABs) |

18 of the 19 previous benchmarks kept their exact byte-for-byte SHA-256 hashes; `ring80` improved from 81 LEs across 7 LABs to 80 LEs across 6 LABs (0 feed-throughs, SAT passed) after filtering lane-wrapping `col_vert_38` chains.

## How the board defaults and SAT checks work

The published source omits upstream's three empty-device seeds. The driver reconstructs the fixed DE0-Nano board configuration from three independently routed upstream open designs (`cnt24`, `cnt25_led0`, `lfsr_slow`), replacing column 38 rows 30 through 32 with the unused row 20 pattern, repairing frame CRCs, and requiring all three results to match the pinned 718,569-byte board profile SHA-256 `b3a12f994e09c41a46d04715ab40298fcd2372da7308184aea7c64fa78a544b7`. All other LAB sites in the proven region are already blank in that baseline.

Before exporting `design.rbf`, the driver:

1. Checks exact register, combinational-input, and registered/combinational-output placement inside the selected LAB set and requires zero emission conflicts (`conflicts 0; container OK`).
2. Replays every modeled bit (`prov.json`), measured or zero-conflict composite pin-bundle bit, pad inversion bit, and carry-chain bit onto the reconstructed baseline, recomputes all CRCs, and requires a byte-for-byte match against the emitted RBF.
3. Decodes all 16-bit LUT masks and output-pad inversion bits directly from the emitted RBF, and independently reads back `LEUSED=1`, both frame-+8 `C2BUF=1` bits, and `FFUSED=0` for every combinational output slot.
4. Builds a Yosys SAT miter verifying the next-state `D` of every register and the exact logic/polarity of every registered and combinational output pad for all states and external inputs (`no model found: SUCCESS`). Negative controls in the test suite verify that corrupting a register LUT mask, an output-pad inversion bit, a combinational output LUT mask, or a frame-+8 `C2BUF` bit (even with repaired CRC / forged `prov.json`) is caught.

Connectivity is read from the routing report, so this does not prove physical routing bit encodings, initial synthesis, or board electrical/timing behavior. No hardware was programmed.
