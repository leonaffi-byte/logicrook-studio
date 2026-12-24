# Limits per family

The native `fpgaflow devices` command combines `lib/devices.tsv` with the additional catalogs below. This page says what the table's columns cannot. Each statement comes from the file named with it; if the two disagree, trust the results file. Nothing here has run on hardware.

## Additional open targets

The [open implementation guide](../results/native/README.md) lists 4,846 targets across 533 base models. Use `fpgaflow devices --status native --long` for those models and EOS-S3. Some also have vendor drivers. The open builds never fall back to those drivers. [GateMate A2](../results/gatemate/README.md) adds a dual-die target to the regular build command.

## Optional native families

The native CLI and Studio also load [Artix-7](../lib/artix7.tsv), [Spartan-7, Kintex-7 and Zynq-7000 PL](../lib/series7.tsv) and [Gowin](../lib/gowin.tsv). Check each exact device and package before starting a project. A model can have both routable packages and packages with pin information only. See the [handbook](guide/setup.md), [Artix-7 tests](../results/artix7/README.md), [other Xilinx tests](../results/series7/README.md) and [Gowin tests](../results/gowin/README.md). No hardware programming is enabled for these experimental families.

[Cyclone V](../results/cyclonev/README.md) supports 417 order codes with external nextpnr-mistral. The five Terasic presets restrict pins to the clock and LEDs. Other parts require explicit QSF locations for each port bit. The router fixes outputs to 3.3 V LVTTL at 16 mA and does not check bank voltages or model speed grades. [GateMate](../results/gatemate/README.md) covers EVB A1 with CCF constraints. Neither preview supports hardware programming in Studio.

## Family-level synthesis

Run `fpgaflow devices --family synth` for 416 additional targets. See the [synthesis guide](../results/synthesis/README.md) for usage and evidence. A mapped netlist carries no guarantee of device fit, timing or pin compatibility. Run `fpgaflow devices --status external` for 409 entries with [external implementation drivers](../results/bitstreams/README.md). The [Intel sweep](../results/quartus/README.md) and [QuickLogic experiments](../results/quicklogic/README.md) produced programming files. Nine other drivers have offline tests only.

## Lattice order codes

The [native index](../results/lattice-parts/README.md) resolves 810 MachXO2 and MachXO3 order codes, 174 Nexus order codes and 95 ECP5 die, package and speed combinations. This adds 76 previously unresolved MachXO codes. For variants sharing a larger die, check capacity separately. The router may expose more resources than the ordered part provides. Nexus ES2 names select production IDCODEs. ES names without a matching IDCODE are refused.

## iCE40

LP384, LP640, LP1K, LP4K, LP8K, HX640, HX1K, HX4K, HX8K, LM1K, LM2K, LM4K, iCE5LP1K/2K/4K, UP3K, UP5K, UL640, UL1K. fmax, build time and checks on 19 benchmarks: `results/ice40-flow.md`. Every device and package pair: `results/ice40-parts.md`.

- All 101 device and package pairs build and pass check and formal with every usable pin in use. 86 have the same IO configuration bits as an iCEcube2 build; iCEcube2's licence refuses the other 15, so their pin tables are not confirmed by a vendor tool. 27 package tables IceStorm lacks come from Project Combine (0BSD).
- LM1K, LM2K, LM4K: timing from Project Combine's open database (the LM parts' own speed class), converted to IceStorm's format by `tools/pc2ice.py` (`patches/icestorm/0001`, `patches/nextpnr/0026`). The converter rebuilds all eight existing IceStorm timing files from the same database (0.00 % error on every value it maps); the LM figures are not checked against iCEcube2 or hardware. LM is much slower than the LP8K stand-in used before (0.59-0.77x its fmax on the two designs compared). LM I2C, SPI and oscillators are not available.
- Parts without a die of their own are built as their die: LP640 and HX640 as 1K, LM1K and LM2K as LM4K, iCE5LP1K/2K as iCE5LP4K, UL640 as UL1K, UP3K as UP5K. `fpgaflow build` enforces the smaller part's LUT capacity unless `--allow-overcap` is passed.
- Hard IP (PLL, oscillators, I2C, SPI, LED and IR drivers, SPRAM, DSP, warm boot): all 251 designs build and pass formal, 197 of 200 compared have the same IP bits as iCEcube2 (`results/ice40-hardip.md`). The check has stand-ins for these blocks, not models. `SB_IR_DRV` on iCE5LP builds (CM36 only, the only package bonding its pad). `SB_I2C` with `SDA_INPUT_DELAYED=0`: the open flow honours it, iCEcube2 keeps 1; which one the silicon wants is unknown.
- Tristate pads and `SB_IO_OD`: see [checks.md](checks.md).

## ECP5

All 10 dies the open tools know (LFE5U-12F/25F/45F/85F, LFE5UM, LFE5UM5G), 95 die, package and speed grade combinations: `results/ecp5-coverage.md`.

- Check and formal ran at the first speed grade of each package; other grades are built and timed only. 12k, 25k and um-25k share one fabric (nextpnr offers the 12k part all of it), as do 45k/um-45k and 85k/um-85k.
- Primitives: 51 of 54 cases pass both checks (DCSC, DLLDELD, SEDGA, PCSCLKDIV with the `patches/nextpnr-ecp5/fix-*.patch` fixes; EXTREFB into the fabric has no path in the database); `LUT2`, `INV`, `DPR16X4C` and `TRELLIS_RAM16X2` are mapped to cells nextpnr has (`lib/ecp5/libcells_map.v`). The half order of x36 block RAM and the tristate gearbox `TSHX2DQA`/`TSHX2DQSA` (DDR3) were settled by an internal cross-check with the vendor tool and are modelled. SERDES (DCU) has no model: wiring and settings only. 9 primitives are refused by Yosys or nextpnr.
- IO types: 35 of 35 build and pass (BLVDS25E with `patches/nextpnr-ecp5/fix-blvds25e-vccio.patch`, applied by default).
- Planted errors: 111; the check misses everything electrical (pad types, pulls, VCCIO, delays, PLL phase), formal catches those by comparing settings.
- Speed: `scripts/install_deps.sh` applies the shared SoA router1 and fast placement/timing patches (`patches/nextpnr-ecp5/0005` and `0006`, bit-exact speedups). Opt-in timing-gain patches for +8 to 11 % fmax exist for 12k and 25k parts (`results/ecp5-speed.md`, `ECP5PATCH=1`).

## MachXO2, MachXO3L/LF, MachXO3D

All 13 dies: `results/machxo-coverage.md`.

- Check 48 of 48, formal 48 of 48 pass (patches 0009-0010, 2026-11-16); 301 planted errors caught by formal. Patches 0011-0030 add VREF1 pads, x2/x4/7:1 gearing, edge clocks, `FIFO8KB`, `PLLREFCS`, `DLLDELC`, `EFB` (`0x72` init), `SYSCONFIG`, SPI port pads, `EBR.ID`, and full LCMXO2-256/640 support (global clocks, pads on all sides, IO registers, 640 block RAM, oscillator, GSR, config cells); `p0030` regression passed (2026-11-29: 33 of 33 check, 26 of 26 formal, 33 of 33 `design.jed` across all dies including 256/640, EBR, FIFO, DDR, gearing, PLL, OSC, GSR, DCM, latch, tristate, UART, FIR and RV32I, with shared `0005`/`0006` engine speedups).
- Timer: `tools/machxo_time.py`, equal to nextpnr on 17 of 17 designs (same database).
- Builds only, no check model yet: `DELAYE`, `START`, `TSALL`, `PCNTR`, `SEDFA`, `JTAGF`, `DQSDLLC`.
- Still open: secondary clock network (`G_VSRX`, `G_HSBX`, `G_VSTX` in `libtrellis`), die-edge U-turn routing in `tools/machxo_vlog.py`, and `cf_sgsr`/`cf_tcrst` on 256/640.
- Flash programming: `build.sh` writes `design.jed` via `tools/machxo_jed.py` for all 13 dies (including MachXO3D via `xo3d_jed`, round-trip verified with `--to-bit` and `ecpunpack`, untested on hardware); `fpgaflow program --flash` prints the command.

## MachXO (LCMXO256, 640, 1200, 2280)

Blocked. The Trellis database has grids and IO for them and no configuration bits at all.

## CrossLink-NX, Certus-NX

Nine additional [Certus-NX, CrossLink-NX and CrossLinkU-NX models](../results/synthesis/other.md) accept family-level synthesis and have an experimental [Radiant driver](../results/radiant/README.md). Built-in physical builds are available for LIFCL-17, LIFCL-40 and LFD2NX-40. See [Nexus coverage](../results/nexus-coverage.md) and [primitive and bank tests](../results/nexus_probes.md).

- Check passes on all 15 designs; formal uses FF-cutpoint combinational equivalence (`scripts/equiv_cec.sh` + `yosys-abc`) across ECP5, MachXO2/3/3D and Nexus, proving even full RISC-V CPUs in seconds (automatic fallback to Yosys `equiv_induct` for latches). Timer `tools/nexus_time.py` equals nextpnr on every bitstream it times (same database).
- The default nextpnr carries `patches/nextpnr-nexus`: upstream writes LUT RAM start contents in the wrong order (0002) and builds a DSP macro instantiated without register parameters with those registers bypassed (0004); it ignored a large RAM's reset-release setting (0005), wrote an INITVAL given as a Verilog number bit-reversed (0006), and gave a large RAM (0007) or a clock switch (0008) left without parameters other defaults than the primitive declares. Yosys carries `patches/yosys`: upstream's `lattice_dsp_nexus` deletes registers that have other loads (0001) or that feed themselves, as a shift register does (0002), and its pre-adder, multiply-add and dot-product rules gave wrong netlists (0003; `tests/yosys_dsp`). The installed binary lacked patch 0003 until 2026-11-03, so any PLL ended in an assertion failure; rebuilt from 0001-0003 as `scripts/install_deps.sh` builds it, same bitstreams on all 38 designs (old one kept as `nextpnr-nexus-patched.pre-0003`).
- Full regression 2026-11-03 (`results/nexus_reg5.txt`, `nexus_reg5_formal.txt`): 61 of 63 designs pass the check, the 2 others are refused as they must be; formal passes on 55, the 6 processor builds skipped (hours each). Build but refused (no model): SP16K (mode ambiguous in the database), the DCS's dynamic modes, IOLOGIC, a DPHY in use, the 108-bit accumulator MULTADDSUB36X36, large RAM with ECC or GSR on. Checked since 2026-11-03: PLL and oscillator (stand-ins in simulation; formal compares pins and every setting), DCC clock gates with a live enable, the DCS's static modes, EBR output registers (their simulation behaviour inferred), large RAM (inferred DPSC512K, SP512K and PDPSC512K by hand), bidirectional and tristate pads (BB, OBZ; the formal check cuts the pad cell), 18 x 36, 36 x 36 and 9 x 9 multipliers, the pre-adder, the accumulator (multiply-add MULTADDSUB18X18, dot product MULTADDSUB9X9WIDE).
- Not supported by nextpnr: GSR, FIFO16K, IFD/OFD, ADC, PCIe and other hard blocks. 42 ES part names have no IDCODE in the Oxide database.
- New options for +11 % fmax (`results/nexus-coverage.md` section 10): all 15 kept bitstreams pass check and formal; opt-in via `NEXUSPATCH=1 scripts/install_deps.sh` (which applies `patches/nextpnr-ecp5` 0003-0006; the bit-exact `0005` and `0006` router1/placement speedups are always applied by `scripts/install_deps.sh`).
- High-performance banks 3, 4 and 5 need `LVCMOS18H`, not `LVCMOS18`.

## Everything else

CertusPro-NX, MachXO5-NX, MachXO4, LatticeXP2, LatticeECP2, CrossLink, Certus-N2, Avant, ECP3 and the older families are blocked: no open database or a start of one, no nextpnr or Yosys family. Reasons per family: `fpgaflow devices --long`; the notes: `results/feasibility.md`. New fuzzing with a vendor tool would be needed, and whether its licence allows that is an open question.
