# Native Vendor-Free FPGA Bitstream Research

Date: **2026-12-24**

Scope: Actionable opportunities for **100% vendor-free** RTL-to-bitstream flows among synthesis-only families in `lib/synth_other.tsv` and non-7-series Xilinx families in `lib/synth_xilinx.tsv`.
Out of scope (covered elsewhere): Intel/Altera, Gowin, Xilinx 7-series, Lattice Nexus, and QuickLogic EOS-S3 (already supported via `scripts/quicklogic_build.py`).

## Bottom Line

1. **Actionable complete vendor-free route found and verified in software: Xilinx Spartan-3E and Spartan-6** via **`silinx-fpga` v0.6.2** (updated to pinned Apache-2.0 `packages/silinx-fpga` at `pmnmalo/Silinx@4187f6f454b9`) + **`@silinx/nextpnr-himbaechel-spartan3e@1.5.2` / `-spartan6@0.7.2`** (ISC, plus `chipdb-xc6slx9.bin.gz` from `spartan6-v0.7.2`) + **`@yowasp/yosys@0.71.1284`** (ISC).
   - Tested end-to-end on Windows (Node.js `v24.13.1`, flag `--experimental-wasm-exnref`) with **zero Xilinx ISE installation**.
   - The first sweep built `design.bit` images for **eight exact parts** (4 Spartan-3E + 4 Spartan-6, including both `XC6SLX9-CSG324-2` and `XC6SLX9-TQG144-2`), all passing strict UCF pin/period validation, timing, Xilinx `.bit` header + sync word, Spartan-6 IDCODE, and 2/2 CRC checks.
   - The [latest CLI sweep](../native/spartan.csv) includes four more Spartan-6 speed-grade combinations, giving 12 exact parts.
   - Reproducible setup, catalog, driver, tests, and evidence added:
     - `scripts/setup_spartan.py`
     - `scripts/open_experimental_spartan.py`
     - `lib/open_spartan.tsv`
     - `tests/nextpnr/test_open_experimental_spartan.py`
     - `results/open-spartan/README.md` (with sample HDL/UCFs and `evidence.json`)
2. **All other in-scope families have NO complete vendor-free bitstream route today** (either bitstream reverse-engineering is incomplete, prebuilt databases are not published without running vendor tools, or final bitstream packing still requires a licensed vendor tool).

---

## Family-by-Family Assessment

### Xilinx (`lib/synth_xilinx.tsv`, excluding 7-series)

| Family | Upstream Project(s) | Latest Upstream Activity | Vendor-Free Bitstream Today? | Key Facts & Blockers |
|---|---|---|---|---|
| **Spartan-3E** (`XC3S100E`, `XC3S250E`, `XC3S500E`, `XC3S1200E`) | [`pmnmalo/Silinx`](https://github.com/pmnmalo/Silinx) (`packages/silinx-fpga`, Apache-2.0); [`pmnmalo/nextpnr-spartan`](https://github.com/pmnmalo/nextpnr-spartan) (ISC) | `silinx-fpga@0.6.2`, repo pushed **2026-12-23** | **Yes (4 parts/packages)** | Shipped device graphs + bitdbs in npm package (`xc3s100e-cp132-4`, `xc3s250e-cp132-4`, `xc3s500e-fg320-4`, `xc3s1200e-fg320-4`). Yosys WASM -> nextpnr-himbaechel -> timing -> bitgen `.bit`. Verified in software (`xc3s250e-cp132-4`: 169,289 B, CRC OK). `XC3S1600E` and other packages are not shipped. |
| **Spartan-6** (`XC6SLX16`, `XC6SLX45`; `XC6SLX9` on `main`) | [`pmnmalo/Silinx`](https://github.com/pmnmalo/Silinx) (`packages/silinx-fpga`, Apache-2.0); `@silinx/nextpnr-himbaechel-spartan6@0.7.2` (ISC) | Repo pushed **2026-12-23** | **Yes (2 parts in 0.6.2; LX9 on `main`)** | `silinx-fpga@0.6.2` ships `xc6slx16-csg324-3` and `xc6slx45-csg324-3` graphs + `bitdb/s6` (repo `main` also adds `xc6slx9-csg324-3` and `xc6slx9-tqg144-3`). Verified in software (`xc6slx16-csg324-3`: 464,282 B, sync/header OK). Other Spartan-6 dies/packages (`LX4`, `LX25`, `LX75`, `LX100`, `LX150`, `T` variants) are not shipped. |
| **Virtex / Virtex-E / Spartan-II / IIE / Virtex-II / II Pro / Spartan-3 / 3A / 3AN / 3A DSP / 3L / Virtex-4 / 5 / 6** | [`prjunnamed/prjcombine`](https://codeberg.org/prjunnamed/prjcombine) (0BSD / Apache-2.0; GitHub mirror [`prjunnamed/prjcombine`](https://github.com/prjunnamed/prjcombine); docs at [`prjcombine.org`](https://prjcombine.org/)) | Updated **2026-12-07** | **No** | Prebuilt `databases/*.zstd` files **are** published in the GitHub mirror (`spartan3.zstd`, `spartan6.zstd`, `virtex.zstd`, `virtex2.zstd`, `virtex4.zstd`, `virtex5.zstd`, `virtex6.zstd`, `virtex7.zstd`, `ultrascale.zstd`, `ultrascaleplus.zstd`, etc.), and README status marks Geometry ✅ and Bitstream ✅ for these families. However, `prjcombine` provides **no vendor-free PnR-to-bitstream route by itself**: Timing ❌ and Test ❌ remain incomplete, `public/cli` only provides inspection utilities (`dumpdb` / `dump_pof`), and there is no bitstream assembler or `nextpnr` PnR backend wired to `prjcombine` yet. |
| **UltraScale & UltraScale+** (`xcu`, `xcup`) | [`f4pga/prjuray`](https://github.com/f4pga/prjuray) (Apache-2.0), [`f4pga/prjuray-db`](https://github.com/f4pga/prjuray-db) (CC0-1.0), [`prjunnamed/prjcombine`](https://codeberg.org/prjunnamed/prjcombine), [`chipsalliance/fpga-interchange-schema`](https://github.com/chipsalliance/fpga-interchange-schema), [`chipsalliance/python-fpga-interchange`](https://github.com/chipsalliance/python-fpga-interchange), [`YosysHQ/nextpnr`](https://github.com/YosysHQ/nextpnr) | `prjuray`/`prjuray-db`: **2022-02**; `fpga-interchange`: **2022-07 / 2022-10**; `prjcombine`: **2026-12-07** | **No** | `prjuray-db` only contains partial `zynqusp` (`xczu3eg`) segbits from 2022 with no complete open PnR-to-bitstream pipeline. `prjcombine` has UltraScale/US+ Geometry ✅ but Bitstream ❌ and Timing ❌. Upstream `nextpnr/himbaechel/uarch/xilinx` only supports 7-series (`xc7a/k/s/z`) from `prjxray-db`. RapidWright + FPGA Interchange flows still depend on Vivado for device data and final `write_bitstream`. |

### Other Vendors (`lib/synth_other.tsv`, excluding Nexus & EOS-S3)

| Family | Upstream Project(s) | Latest Upstream Activity | Vendor-Free Bitstream Today? | Key Facts & Blockers |
|---|---|---|---|---|
| **QuickLogic PolarPro 3** (`CSSP-CDWDN`, `CSSP-CRWDN`) | [`QuickLogic-Corp/quicklogic-fasm`](https://github.com/QuickLogic-Corp/quicklogic-fasm) (Apache-2.0), [`QuickLogic-Corp/symbiflow-arch-defs`](https://github.com/QuickLogic-Corp/symbiflow-arch-defs) (ISC) | `quicklogic-fasm`: **2022-10-19**; `symbiflow-arch-defs`: **2023-03-06** | **No (partial DB only)** | `quicklogic-fasm` ships `ql725a` (`ql-pp3`) and `ql732b` (`ql-eos-s3`, plus `FIXME` alias for `ql-pp3e`) bit tables and `QL725AAssembler`. However, `symbiflow-arch-defs` only wired `ql-eos-s3` and `ql-pp3e` (`jimbob4` WD30), and F4PGA/QuickLogic only published prebuilt VPR device packages for **EOS-S3** (`ql-eos-s3`), not `CSSP-CDWDN` or `CSSP-CRWDN`. Generating VPR routing graphs for standalone PP3 requires proprietary QuickLogic device inputs not publicly shipped. |
| **QuickLogic K6N10f** (`QLF_K6N10F`) | [`QuickLogic-Corp/symbiflow-arch-defs`](https://github.com/QuickLogic-Corp/symbiflow-arch-defs) (`quicklogic/qlf_k6n10`), [`QuickLogic-Corp/FOEDAG`](https://github.com/QuickLogic-Corp/FOEDAG), [`QuickLogic-Corp/qlcrypt`](https://github.com/QuickLogic-Corp/qlcrypt) | `FOEDAG`: **2026-12-23**; `qlcrypt`: **2026-07-15**; `symbiflow-arch-defs`: **2023-03-06** | **No** | Yosys has `synth_quicklogic -family qlf_k6n10f` and `symbiflow-arch-defs` has partial `qlf_k6n10/devices/gf12` VPR files, but there is **no open bitstream database or FASM-to-bitstream packer** (`quicklogic-fasm` only handles `pp3`/`eos-s3`). QuickLogic's current Aurora2 stack encrypts device-data IP at rest using AES-256-GCM (`qlcrypt`). |
| **NanoXplore** (`NG-Medium`, `NG-Large`, `NG-Ultra`) | [`YosysHQ/nextpnr`](https://github.com/YosysHQ/nextpnr) (`himbaechel/uarch/ng-ultra`, ISC), [`YosysHQ-GmbH/prjbeyond-db`](https://github.com/YosysHQ-GmbH/prjbeyond-db) (ISC, ESA Contract 4000141380) | `nextpnr`: **2026-12-23**; `prjbeyond-db`: **2025-06-11** | **No (PnR only)** | Open Yosys + `nextpnr-himbaechel` PnR exists for **NG-Ultra**, but `prjbeyond-db/README.md` explicitly states that generating the final binary bitstream still requires NanoXplore's proprietary licensed **Impulse** (>= 24.2.0.0). No open databases exist for `NG-Medium` or `NG-Large`. |
| **Anlogic Eagle 4** (`EG4A15`, `EG4D20`, `EG4S20`, `EG4X15`, `EG4X20`) | [`mmicko/prjtang`](https://github.com/mmicko/prjtang) (ISC) | Pushed **2026-11-20** (3 commits after 2022 pause) | **No** | Contains C++ `tangbit`/`tangpack`/`tangunpack` tools and fuzzer scripts, plus a new `led` minitest (Nov 2026), but **no prebuilt `database/` or `prjtang-db` repo is published**—building the chip database requires installing Anlogic's proprietary Tang Dynasty (`TD_HOME`). Upstream `YosysHQ/nextpnr` has no Anlogic backend. |
| **Achronix Speedster22i** (`HD680`, `HD1000`, `HD1500`) | None | — | **No** | Synthesis-only in Yosys; proprietary ACE required for PnR and bitstreams. |
| **Analog Devices eFPGA** (`T40LP`, `T16FFC`) | None (Flex Logix EFLX-based eFPGA IP) | — | **No** | Synthesis-only in Yosys (`synth_analogdevices`); proprietary eFPGA IP toolchain required for PnR and bitstreams. |
| **Efinix** (`Trion`, `Titanium`, `Topaz`) | None | — | **No** | Synthesis-only in Yosys; proprietary Efinity required for PnR and bitstreams. |
| **Microchip** (`IGLOO2`, `SmartFusion2`, `PolarFire` / SoC / RT) | None | — | **No** | Synthesis-only in Yosys; proprietary Libero SoC required for PnR and bitstreams. |

---

## Verified Experimental Flow: Spartan-3E & Spartan-6 (`silinx-fpga`)

### Setup (no vendor tools, isolated prefix)

```sh
npm --prefix /tmp/silinx-tools install silinx-fpga@0.6.2
```

License note: Although the parent Silinx IDE repo is AGPL-3.0, the published `packages/silinx-fpga` package (`silinx-fpga@0.6.2`) is explicitly **Apache-2.0** (code and shipped `devices/` + `bitdb/`), with **ISC** WASM dependencies (`@silinx/nextpnr-himbaechel-spartan3e@1.5.2`, `@silinx/nextpnr-himbaechel-spartan6@0.7.2`, `@yowasp/yosys@0.71.1284`). Check `THIRD-PARTY-NOTICES.md` before any redistribution.

### Run & Test

```sh
python3 tests/nextpnr/test_open_experimental_spartan.py --toolchain /tmp/silinx-tools
```

### Measured Results (2026-12-24, Windows 11, Node.js `v24.13.1` with `--experimental-wasm-exnref`)

| Target | Design | Nextpnr Result | Bitstream | Verification |
|---|---|---|---|---|
| `xc3s250e-cp132-4` (Spartan-3E) | 8-bit counter (`blinky.v`, 20 ns clock) | 4 slices, 8 FFs, 17 nets / 112 PIPs, min period 3.498 ns (285.9 MHz) | `169,289` bytes | Xilinx `.bit` TLV header `3s250ecp132`, sync `AA995566`, `readBit` 2/2 CRCs match (`22305`, `24407`) |
| `xc6slx16-csg324-3` (Spartan-6) | 8-bit counter (`blinky.v`, 10 ns clock) | 2 slices, 8 FFs, 15 nets / 185 PIPs, min period 1.692 ns (591.0 MHz) | `464,282` bytes | Xilinx `.bit` TLV header `6slx16`, sync `AA995566`, `every feature in the bit database` |

### Limitations & Risks

- **Software-verified only (no hardware test here).** Keep outputs marked experimental / **Unverified** until validated on physical boards.
- **Spartan-6 CRC readback:** Verified via `silinx-fpga`'s Spartan-6 `readBit6()` (22-bit auto-CRC and final CRC checks: 2/2 matched across all 4 Spartan-6 parts, plus IDCODE verification).
- **Node.js 24 WASM flag:** `@yowasp/yosys` WASM uses WebAssembly exception-handling (`exnref`), requiring `--experimental-wasm-exnref` on Node 24 (`scripts/open_experimental_spartan.py` probes and supplies it automatically).
- **Part coverage:** Only specific popular board parts/packages are shipped (4 Spartan-3E parts, 2 Spartan-6 parts in `0.6.2`, plus `xc6slx9` in `main`). Upstream bit databases were reverse-engineered by Silinx via black-box ISE XDL/`bitgen` observation; no ISE is needed at runtime.
- **No independent bitstream-to-RTL netlist simulation** was run yet for Spartan-3E/6 (unlike `tests/nextpnr/test_quicklogic.py`); adding independent bitstream decoding using `prjcombine`'s published `databases/spartan3.zstd` and `databases/spartan6.zstd` from the GitHub mirror would be a strong next verification step.
