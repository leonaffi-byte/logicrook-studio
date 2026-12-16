# iCE40 parts in the open flow

**Result: all 101 device and package pairs build, pass the functional check and pass formal equivalence with every usable pin in use.** 86 of them also have the same IO configuration as an iCEcube2 build of the same design, compared bit by bit. iCEcube2's licence refuses the other 15, so their pin tables are not confirmed by a vendor tool. iCE40LM4K, LM2K and LM1K work in nextpnr; since 2026-11-02 their timing is the LM parts' own, from Project Combine's open database (`online-sources.md`), not checked against iCEcube2 or hardware. The 22 LM matrix designs were built again with it: all pass check and formal, IO bits unchanged. LM I2C, SPI and oscillators are not available in the open flow. Nothing here ran on a device.

| Question | Answer |
|---|---|
| Pairs tested | 101, in 201 designs (variants a, b and, on iCE5LP and UltraPlus, c) |
| Build, check and formal | 101 of 101 pass |
| Planted faults | 27 pin designs: LUT inversion and pin swaps all caught. LM designs: one miss by the check, see [LM4K](#lm4k) |
| Same IO bits as iCEcube2 | 86 pairs (150 builds, none differ). 15 pairs refused by the licence |
| Tables added | 27 package tables IceStorm lacks, 67 IE/REN entries, all from Project Combine |
| IceStorm errors found and fixed | LM4K: WARMBOOT inputs in the wrong order, PLL SDO wire, RAM PowerUp bit in the decompiler. LM4K, iCE5LP, UP5K: two false global pads each |
| Default binary `/opt/ice40opt/bin` | Not changed. Until the swap, the flow takes `/opt/par/ice40-parts/bin/nextpnr-ice40` for LM parts and added packages, and says so |
| One binary | `/opt/par/merged/bin/nextpnr-ice40`, all patches, proved below and ready for the swap. Not installed |
| Hardware | None. "Works" means the checks below, not a device |

iCE65 (L01, L04, L08, P04) and bare die (DI) are out: iCE65 is another family with no open flow, and a bare die has no package to test.

## Matrix

"Pins" is the number of pads used, one of them the clock. `22+4` means 22 in variants a and b and 4 more LED pads as plain `SB_IO` in variant c, which only the open flow builds (iCEcube2 takes those pads only as `SB_IO_OD`). "On part list" means the pair is in Project Combine's device table; a pair that only IceStorm's tables allow has variant a only. "Refused" is iCEcube2's licence message, `Can't find the license for <part>`.

Check runs 2000 cycles here, with every input changing every cycle. Planted faults ran on the designs in `tests/parts/faults.txt`, one package of each part and a few more; `-` means none were planted on that pair.

| Part | Package | On part list | Pins | Build | Check | Formal | Planted faults | IO bits vs iCEcube2 (a / b) | Timing file |
|---|---|---|---|---|---|---|---|---|---|
| lp384 | cm36 | yes | 25 | pass | pass | pass | caught | match / match | lp384 |
| lp384 | cm49 | yes | 37 | pass | pass | pass | - | match / match | lp384 |
| lp384 | cm81 | yes | 55 | pass | pass | pass | caught | match / match | lp384 |
| lp384 | qn32 | yes | 21 | pass | pass | pass | - | match / match | lp384 |
| lp640 | cm36 | yes | 25 | pass | pass | pass | caught | refused / refused | lp1k (die's) |
| lp640 | cm36a | yes | 25 | pass | pass | pass | - | refused / refused | lp1k (die's) |
| lp640 | cm49 | yes | 35 | pass | pass | pass | - | refused / refused | lp1k (die's) |
| lp640 | cm81 | yes | 63 | pass | pass | pass | - | refused / refused | lp1k (die's) |
| lp640 | swg16tr | yes | 10 | pass | pass | pass | - | match / match | lp1k (die's) |
| lp1k | cb121 | yes | 92 | pass | pass | pass | caught | match / match | lp1k |
| lp1k | cb132 | no | 95 | pass | pass | pass | - | match | lp1k |
| lp1k | cb81 | yes | 62 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cm121 | yes | 95 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cm36 | yes | 25 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cm36a | yes | 25 | pass | pass | pass | caught | match / match | lp1k |
| lp1k | cm49 | yes | 35 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cm49a | yes | 35 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cm81 | yes | 63 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cx36 | yes | 19 | pass | pass | pass | - | match / match | lp1k |
| lp1k | cy36 | yes | 18 | pass | pass | pass | - | match / match | lp1k |
| lp1k | qn84 | yes | 67 | pass | pass | pass | - | match / match | lp1k |
| lp1k | swg16tr | yes | 10 | pass | pass | pass | - | match / match | lp1k |
| lp1k | tq144 | no | 96 | pass | pass | pass | - | match | lp1k |
| lp1k | vq100 | no | 72 | pass | pass | pass | - | match | lp1k |
| hx640 | vq100 | yes | 67 | pass | pass | pass | caught | refused / refused | hx1k (die's) |
| hx1k | cb121 | no | 92 | pass | pass | pass | - | match | hx1k |
| hx1k | cb132 | yes | 95 | pass | pass | pass | caught | match / match | hx1k |
| hx1k | cb81 | no | 62 | pass | pass | pass | - | match | hx1k |
| hx1k | cm121 | no | 95 | pass | pass | pass | - | match | hx1k |
| hx1k | cm36 | no | 25 | pass | pass | pass | - | match | hx1k |
| hx1k | cm49 | no | 35 | pass | pass | pass | - | match | hx1k |
| hx1k | cm81 | no | 63 | pass | pass | pass | - | match | hx1k |
| hx1k | qn84 | no | 67 | pass | pass | pass | - | match | hx1k |
| hx1k | swg16tr | no | 10 | pass | pass | pass | - | match | hx1k |
| hx1k | tq144 | yes | 96 | pass | pass | pass | - | match / match | hx1k |
| hx1k | vq100 | yes | 72 | pass | pass | pass | - | match / match | hx1k |
| lp4k | bg121 | no | 93 | pass | pass | pass | - | match | lp8k (die's) |
| lp4k | cb132 | no | 95 | pass | pass | pass | - | match | lp8k (die's) |
| lp4k | cm121 | yes | 93 | pass | pass | pass | caught | match / match | lp8k (die's) |
| lp4k | cm225 | yes | 167 | pass | pass | pass | - | match / match | lp8k (die's) |
| lp4k | cm81 | yes | 63 | pass | pass | pass | - | match / match | lp8k (die's) |
| lp4k | tq144 | no | 107 | pass | pass | pass | - | match | lp8k (die's) |
| hx4k | bg121 | yes | 93 | pass | pass | pass | caught | match / match | hx8k (borrowed) |
| hx4k | cb132 | yes | 95 | pass | pass | pass | - | match / match | hx8k (borrowed) |
| hx4k | cb132r | yes | 99 | pass | pass | pass | - | match / match | hx8k (borrowed) |
| hx4k | cm121 | no | 93 | pass | pass | pass | - | match | hx8k (borrowed) |
| hx4k | cm225 | no | 167 | pass | pass | pass | - | match | hx8k (borrowed) |
| hx4k | cm81 | no | 63 | pass | pass | pass | - | match | hx8k (borrowed) |
| hx4k | tq144 | yes | 107 | pass | pass | pass | - | match / match | hx8k (borrowed) |
| lp8k | bg121 | no | 93 | pass | pass | pass | - | match | lp8k |
| lp8k | cb132 | no | 95 | pass | pass | pass | - | match | lp8k |
| lp8k | cm121 | yes | 93 | pass | pass | pass | caught | match / match | lp8k |
| lp8k | cm225 | yes | 178 | pass | pass | pass | - | match / match | lp8k |
| lp8k | cm81 | yes | 63 | pass | pass | pass | - | match / match | lp8k |
| lp8k | ct256 | no | 206 | pass | pass | pass | - | match | lp8k |
| hx8k | bg121 | yes | 93 | pass | pass | pass | caught | match / match | hx8k |
| hx8k | cb132 | yes | 95 | pass | pass | pass | - | match / match | hx8k |
| hx8k | cb132r | yes | 99 | pass | pass | pass | - | match / match | hx8k |
| hx8k | cm121 | no | 93 | pass | pass | pass | - | match | hx8k |
| hx8k | cm225 | yes | 178 | pass | pass | pass | - | match / match | hx8k |
| hx8k | cm81 | no | 63 | pass | pass | pass | - | match | hx8k |
| hx8k | ct256 | yes | 206 | pass | pass | pass | - | match / match | hx8k |
| hx8k | tq144 | yes | 107 | pass | pass | pass | caught | match / match | hx8k |
| lm1k | cm36 | yes | 28 | pass | pass | pass | caught | match / match | lm4k (open data) |
| lm1k | cm49 | yes | 37 | pass | pass | pass | - | match / match | lm4k (open data) |
| lm1k | swg25tr | yes | 18 | pass | pass | pass | - | match / match | lm4k (open data) |
| lm2k | cm36 | yes | 28 | pass | pass | pass | caught | match / match | lm4k (open data) |
| lm2k | cm49 | yes | 37 | pass | pass | pass | - | match / match | lm4k (open data) |
| lm2k | swg25tr | yes | 18 | pass | pass | pass | - | match / match | lm4k (open data) |
| lm4k | cm36 | yes | 28 | pass | pass | pass | caught | match / match | lm4k (open data) |
| lm4k | cm49 | yes | 37 | pass | pass | pass | caught | match / match | lm4k (open data) |
| lm4k | fc36 | yes | 28 | pass | pass | pass | - | match / match | lm4k (open data) |
| lm4k | swg25tr | yes | 18 | pass | pass | pass | caught | match / match | lm4k (open data) |
| lm4k | umg225 | yes | 60 | pass | pass | pass | - | refused / refused | lm4k (open data) |
| u1k | cm36 | yes | 22+4 | pass | pass | pass | caught | match / match | u4k (die's) |
| u1k | sg48 | yes | 36+3 | pass | pass | pass | - | match / match | u4k (die's) |
| u1k | swg30 | yes | 18+4 | pass | pass | pass | - | refused / refused | u4k (die's) |
| u1k | swg36 | yes | 22+4 | pass | pass | pass | - | match / match | u4k (die's) |
| u2k | cm36 | yes | 22+4 | pass | pass | pass | caught | match / match | u4k (die's) |
| u2k | sg48 | yes | 36+3 | pass | pass | pass | - | match / match | u4k (die's) |
| u2k | swg30 | yes | 18+4 | pass | pass | pass | - | refused / refused | u4k (die's) |
| u2k | swg36 | yes | 22+4 | pass | pass | pass | - | match / match | u4k (die's) |
| u4k | cm225 | yes | 52+4 | pass | pass | pass | caught | refused / refused | u4k |
| u4k | cm36 | yes | 22+4 | pass | pass | pass | - | match / match | u4k |
| u4k | sg48 | yes | 36+3 | pass | pass | pass | - | match / match | u4k |
| u4k | swg30 | yes | 18+4 | pass | pass | pass | - | refused / refused | u4k |
| u4k | swg36 | yes | 22+4 | pass | pass | pass | caught | match / match | u4k |
| u4k | uwg20 | yes | 8+4 | pass | pass | pass | - | match / match | u4k |
| ul640 | cm36a | yes | 26 | pass | pass | pass | caught | match / match | ul1k (die's) |
| ul640 | swg16 | yes | 10 | pass | pass | pass | - | match / match | ul1k (die's) |
| ul1k | cm225 | yes | 34 | pass | pass | pass | caught | refused / refused | ul1k |
| ul1k | cm36 | yes | 26 | pass | pass | pass | - | refused / refused | ul1k |
| ul1k | cm36a | yes | 26 | pass | pass | pass | - | match / match | ul1k |
| ul1k | swg16 | yes | 10 | pass | pass | pass | caught | match / match | ul1k |
| up3k | fwg49 | yes | 34+3 | pass | pass | pass | caught | refused / refused | up5k (die's) |
| up3k | sg48 | yes | 36+3 | pass | pass | pass | - | match / match | up5k (die's) |
| up3k | uwg30 | yes | 18+3 | pass | pass | pass | - | match / match | up5k (die's) |
| up5k | cm225 | yes | 53+3 | pass | pass | pass | caught | refused / refused | up5k |
| up5k | fwg49 | yes | 34+3 | pass | pass | pass | - | refused / refused | up5k |
| up5k | sg48 | yes | 36+3 | pass | pass | pass | - | match / match | up5k |
| up5k | uwg30 | yes | 18+3 | pass | pass | pass | caught | match / match | up5k |

Where a part has no table of its own in the tools, the design is built for its die: LP640 and HX640 on 1K, LM1K and LM2K on LM4K, iCE5LP1K and 2K on the iCE5LP die, UL640 on UL1K, UP3K on UP5K. iCEcube2 bitstreams of the same design on LM1K/2K/4K, iCE5LP1K/2K/4K, UL640/UL1K and LP640/LP1K had identical configuration, only the part name in the comment differing. `scripts/env.sh` (`part_cap`) warns when a design exceeds what iCEcube2 reports for a smaller part. A planted over-capacity report produced the warning on LM1K and none on LM2K or LM4K. The limits are not enforced and the bitstream is still written.

## One binary: the whole chain

**Result: `/opt/par/merged/bin/nextpnr-ice40` has every patch, 0001 to 0025 on the UL1K series, and is ready for the swap. On every design the default binary can build outside hard IP it gives the same bitstream, and check and formal pass.** It is not installed; `/opt/ice40opt/bin` is unchanged and the swap is the coordinator's. Its SHA-256 starts `79ddb7ed0f3daa9f`.

| Test | Scope | Result |
|---|---|---|
| `install_deps.sh --only icestorm,nextpnr-ice40 --prefix /opt/par/merged` | First real run of the script: clone, 21 patches then 22, all 7 dies | Works, after one fix. Run twice, fresh tree; the second binary is byte-identical to one built incrementally with the same patches |
| IceStorm of that prefix | 7 chip databases and 8 timing files against `/opt/ice40ul`, what the default flow was built from | All 15 identical |
| `same_default.sh`, `CHECK=1`, benchmarks | All 19, `multi_rv2` with `FORMAL_TIMEOUT=3600` | 19 of 19: same bitstream, check and formal pass |
| The same, pin designs | The 115 the default binary can build, check at 2000 cycles | 115 of 115 |
| `tests/nextpnr/run.sh` | 5 designs, one at a time | ALL PASS on each |
| Hard IP sample | 58 designs, one per test type, through `tests/hardip/run_one.sh`, covering each primitive | 58 of 58 give the same result line as the hard IP stream's run, every field. 54 pass; 4 are known and unchanged, below |
| Part sample | 77 designs: every device, every added package, all 38 on the LM die, `tests/parts/run_one.sh` | 77 of 77 give the same result line as the matrix, every field |

These ran on the binary with 0001 to 0024. Patch 0025 came after, so its binary was compared against that one: same bitstream on 197 of 200 designs (all other dies, all 38 LM, the benchmarks and a sample of those it touches), and on 217 of the 220 designs of the parts it touches, below. The rest (`lm_hfosc_lm4k`, `lm_i2c_lm4k`, `lm_spi_lm4k`) fail to build on both binaries, as they must: the LM die has no such cells, and hard IP reports `hip_irdrv_*`.

The four known results in the hard IP sample, all the same in that stream's run: `hip_irdrv_u4k` did not build then (`SB_IR_DRV` had no bits in IceStorm; it builds since patch 0027, see `ice40-hardip.md`); `hip_spram_up5k` and `hip_warmboot_hx1k` have a trace too constant for the check, with `hip_spram2_*` and `hip_warmboot2_*` replacing them; `hip_plldyn_hx1k` passes on the open bitstream and differs on iCEcube2's.

**What the script got wrong.** Only one thing: `ICE40_DEVICES` did not include `lm4k`, so the build had no LM die. Fixed in `scripts/install_deps.sh`. It installs to `$PREFIX/nextpnr/bin`, not `$PREFIX/bin`, as its own `env` step expects, so I copied the binary to `/opt/par/merged/bin` rather than change that. It also needs `icestorm` in the same prefix, so `--only nextpnr-ice40` alone cannot work on an empty prefix. The other components have still not had a real run.

**Results rerun for the tool changes.** `lm_ram_lm4k` passes check and formal on both bitstreams with the current `icebox_vlog.py`. Every LM result and every pin design was checked after `check.sh`'s input comparison (02:24) and the last `icebox_vlog.py` change (02:45): the 38 on the LM die and the added packages in the part sample, the other pin designs in `same_default.sh`. The exception is variants b and c of the added packages, which were not rerun: they have no RAM and no block without outputs, so neither change can reach them.

**`scripts/env.sh`.** `part_npnr` now takes the `NEXTPNR_LM` fallback only if the default binary lacks `--lm4k` and the fallback exists. Tested with the merged binary bind-mounted over the default path in a private mount namespace, which nobody else sees: all parts stay on the default path. Today LM parts and added packages still take the fallback, which lacks 0008 to 0014 and 0025.

**`patches/nextpnr/README.md`** has the rows for 0020 to 0025 and a paragraph marked pending, to be replaced once the swap is confirmed.

### The false global inputs on iCE5LP and UP5K: fixed, patch 0025

iCEcube2 agrees on every pad it was asked about, in small `SB_GB_IO` designs on UP5K SG48 and UWG30 and iCE5LP4K SG48:

| Network, pad | iCE5LP4K | UP5K | iCEcube2 | nextpnr before | nextpnr with 0025 |
|---|---|---|---|---|---|
| 0, 1, 2, 3, 6, 7 | those bonded | those bonded | Builds | Builds | Builds |
| 4 | (19,21,0) | (19,31,0) | **E1216**: no route from the pad's `gbout` | Builds | `BEL ... has no global buffer connection available` |
| 5 | (6,21,0) | (6,31,0) | **E2792**: an `SB_IO_OD` location | Builds | The same error |

So a bitstream from the old table would have used a path iCEcube2 never uses. Measured on all 220 designs of U1K, U2K, U4K, UP3K and UP5K (hard IP, pin designs, benchmarks): 217 give the same bitstream with and without the fix. The other 3 are `hip_irdrv_*`, which fail on both binaries for the reason above. Nothing in the suite uses those pads as global inputs. The pads remain plain IO. Since nothing changed and iCEcube2 agrees, the fix is in as `patches/nextpnr/0025-ice40-ultra-gbuf-pads.patch`.

iCE5LP1K, 2K and UP3K share these dies; iCEcube2 was asked only on the parts above.

## LM4K

nextpnr has a new `--lm4k`. The bitstream has the same layout as iCEcube2's: same command stream, only the CRC differs because the contents differ. Yosys has no LM target (`synth_ice40 -device` knows only hx, lp and u), so `scripts/synth.sh` maps LM to `lp`, which only sets abc9's delay target.

Feature designs at 20000 check cycles, CM49, pins chosen by iCEcube2: (all 16 run again on 2026-11-02 with the LM timing: same build, check and formal results; fmax and one fault result updated)

| Design | Tests | Build | fmax, LM timing (2026-11-02 rerun; was: LP8K estimate) | Check | Formal | LUT fault: check / formal | IO bits vs iCEcube2 | Check on iCEcube2's bitstream |
|---|---|---|---|---|---|---|---|---|
| `lm_acc8_lm4k` | Carry chains | pass | 62.27 (was 105.19) | pass | pass | caught / caught | match, 0 IP bits set | pass |
| `lm_gb_lm4k` | Global buffers | pass | 181.69 (was 204.67) | pass | pass | caught / caught | match, 0 IP bits set | pass |
| `lm_hfosc_lm4k` | Oscillators | **refused**: Unable to place cell 'lfosc_OSC' of type 'ICESTORM_LFOSC' | - | - | - | - | refused | - |
| `lm_i2c_lm4k` | `SB_I2C` | **refused**: Unable to find placement for cell 'i2c1' of type 'SB_I2C' | - | - | - | - | - | - |
| `lm_pll2fcore_lm4k` | PLL 2F, core | pass | 201.58 (was 348.40) | pass | pass | - | match, 19 IP bits set | pass |
| `lm_pll2fpad_lm4k` | PLL 2F, pad | pass | 231.92 (was 424.91) | pass | pass | - | match, 15 IP bits set | pass |
| `lm_pll2pad_lm4k` | PLL 2, pad | pass | 231.92 (was 314.43) | pass | pass | - | match, 14 IP bits set | pass |
| `lm_pll_lm4k` | PLL, core | pass | 231.92 (was 424.91) | pass | pass | MISSED / caught | match, 13 IP bits set | pass |
| `lm_plldyn_lm4k` | PLL, dynamic | pass | 143.54 (was 261.46) | pass | pass | - | match, 27 IP bits set | pass |
| `lm_pllpad_lm4k` | PLL, pad | pass | 231.92 (was 424.91) | pass | pass | - | match, 13 IP bits set | pass |
| `lm_ram_lm4k` | RAM, all variants | pass | 124.48 (was 182.99) | pass | pass | caught / caught | match, 0 IP bits set | pass |
| `lm_rv32i_lm4k` | CPU with firmware | pass | 36.80 (was 59.84) | pass | pass | caught / caught | match, 0 IP bits set | FAIL at cycle 3207 |
| `lm_spi_lm4k` | `SB_SPI` | **refused**: Unable to find placement for cell 'spi1' of type 'SB_SPI' | - | - | - | - | - | - |
| `lm_uart_lm4k` | UART | pass | 68.05 (was 111.49) | WEAK, 44.4 % known | pass | MISSED / caught (rerun: check misses it on the new placement) | match, 0 IP bits set | WEAK, 44.4 % known |
| `lm_warmboot2_lm4k` | `SB_WARMBOOT` | pass | 231.92 (was 424.91) | pass | pass | - | match, 0 IP bits set | pass |
| `lm_warmboot_lm4k` | `SB_WARMBOOT`, constant trace | pass | 234.81 (was 424.91) | FAIL: outputs never change | pass | - | match, 0 IP bits set | FAIL: outputs never change |

- **Formal and check on WARMBOOT:** `lm_warmboot` has a constant trace, so its check cannot compare anything and says so. `lm_warmboot2` replaces it, and that is the design that exposed the wrong input order below.
- **`lm_rv32i`, iCEcube2 bitstream:** differs from the RTL at cycle 3207, while the open bitstream passes. iCEcube2's RV32I bitstreams for LP8K and HX4K fail at the same cycle, so this does not belong to LM4K. Why iCEcube2's build differs was not investigated.
- **`lm_uart`:** the check passes but is reported WEAK, because only 44.4 % of output bits are known in RTL. It did catch the planted LUT fault.
- **`lm_pll`, planted fault:** the check missed a fault in logic reaching only a PLL input that the simulation stand-in ignores; formal caught it. On that design a check pass alone proves less, so read it with formal.

**I2C, SPI, oscillators: not available, by reason.** IceStorm's LM4K database lists only WARMBOOT and PLL as extra cells, and nextpnr refuses the rest (`Unable to find placement for cell 'i2c1' of type 'SB_I2C'`, the same for `SB_SPI` and `ICESTORM_LFOSC`). iCEcube2 reports two I2C, two SPI and one each of two oscillators on the part, and accepts `SB_I2C` and `SB_SPI`, but refuses `SB_HFOSC`. Project Combine documents these blocks (`I2C_W/E`, `SPI_W/E`, `LSOSC`, `HSOSC`) and a second PLL (`PLL_N`), so adding them looks possible. It was not done. No strobe generator was found in any source.

## Errors found in the open tables

Bits compared with iCEcube2 found these. The check and formal cannot: nextpnr and the decompiler read the same table, so a wrong entry looks right to both.

| Part | Error in IceStorm | Evidence | Fix |
|---|---|---|---|
| LM4K | WARMBOOT inputs in the wrong order. True: BOOT (25,1), S0 (23,0), S1 (24,0). IceStorm's own comment says the order may be wrong | iCEcube2's bitstream failed the check; one permutation made all 1632 log lines agree, and it matches Project Combine. The check now passes on both bitstreams | `0024`, `tools/icebox_vlog.py` |
| LM4K | PLL SDO on `neigh_op_bnr_3`, should be `neigh_op_bnr_4` | iCEcube2's `lm_plldyn` bitstream | `0022`, `tools/icebox_vlog.py` |
| LM4K | Pads (6,21,0) and (19,21,0) listed as global inputs | iCEcube2 refuses them, Project Combine has none. nextpnr now answers `BEL 'X6/Y21/io0' has no global buffer connection available` on A2 and still builds on D2 | `0024` |
| LM4K | Decompiler left out the RAM PowerUp bit | iCEcube2's RAM bitstream | `tools/icebox_vlog.py` |
| LP384, iCE5LP, UP5K, LM4K | No IE/REN entry for pads bonded only in packages IceStorm lacks: nextpnr stopped on `iez != -1` | Project Combine's `iob` lines, see below | `0023` |

The WARMBOOT error would matter on a device: the design's S1 signal would trigger the warm boot, and its BOOT and S0 signals would select the image. Until this fix, any LM4K warm-boot bitstream from the open flow would have been wrong.

**How far the 67 IE/REN entries are confirmed.** On all 160 pads of those four dies that both databases have, the entry is in the pad's own tile with the other index, without exception. The added entries follow that rule.

| Die | Added | Confirmed by a matching iCEcube2 build |
|---|---|---|
| LP384 | 18 | 18 (CM81) |
| iCE5LP | 17 | 8 (CM36, SWG36, UWG20) |
| UP5K | 13 | 0, licence refuses CM225 |
| LM4K | 19 | 0, licence refuses UMG225 |

A planted fault shows who can see a wrong entry: with an IE bit written at the wrong index on `part_u4k_swg36_a`, the iCEcube2 comparison reports it and **the check still passes**. Nothing has checked the 41 unconfirmed entries. The iCE5LP pad (21,21,0) counts as unconfirmed because no compared design uses it.

**Seen but not changed, for the owner to decide** (the same false pads on iCE5LP and UP5K are now fixed, see above):

- iCE5LP pads (6,21,0), (19,21,0) and UP5K pads (6,31,0), (19,31,0) are global inputs in IceStorm and not in Project Combine. iCEcube2 fails to route a clock from UP5K's (19,31,0) with E1216. These are the same two pads as the LM4K fix, but changing them alters the default flow's parts. The designs here avoid them.
- UL1K: Project Combine has global input 0 at (10,0,1), IceStorm has none.
- LP384: IceStorm has an IO latch at (7,5) that Project Combine does not, and a WARMBOOT cell that Project Combine lacks.
- iCE5LP: icebox's names for the `padin_glb_netwk` bits have the wrong network numbers (`0011` fixes nextpnr). `tests/parts/ipcmp_x.py` has its own rule so that this does not read as a difference; with a pin type planted in that pad's tile, it still reports one.

## iCEcube2 comparison

Run normally, licence untouched, on copies of the designs. Only the bitstreams and error lines were used, nothing from timing reports.

| Answer | Pairs |
|---|---|
| Licence refuses, tables below unconfirmed | HX640 VQ100; LP640 CM36, CM36A, CM49, CM81; LM4K UMG225; iCE5LP1K, 2K, 4K SWG30; iCE5LP4K CM225; UL1K CM225, CM36; UP3K FWG49; UP5K CM225, FWG49 |
| Package name unknown to iCEcube2, so no such pair there | LP1K QN48, SG48; LP8K CM36; LM SWG25; LM4K SG48; LP384 SG32 (its name is QN32) |

Of those refused pairs, 10 use a table only Project Combine has, with nothing else behind it: LM4K UMG225, the three SWG30, iCE5LP4K CM225, UL1K CM225 and CM36, UP3K FWG49, UP5K CM225 and FWG49. The other five (HX640 VQ100 and the four LP640) share a table with HX1K or LP1K, where iCEcube2 did confirm it.

Rules iCEcube2 enforces that the open flow does not:

- LED pads on iCE5LP and UltraPlus must be `SB_IO_OD`. The default nextpnr accepts only plain `SB_IO` there; `SB_IO_OD` needs hard IP patch `0009`.
- iCE5LP's fourth open-drain pad (21,21,0) on SWG36 and CM36 is the IR driver (E2803).

## Timing per part

Do not compare fmax across a borrowed row: only "own file" rows are measured for that part. IceStorm files have min:typ:max values and **no speed grades**, for any part.

| Part | icetime file | nextpnr timing | Status |
|---|---|---|---|
| LP384 | lp384 | lp384 | Own file |
| LP1K | lp1k | lp1k | Own file |
| LP640 | lp1k | lp1k | Same die |
| HX1K | hx1k | hx1k | Own file |
| HX640 | hx1k | hx1k | Same die |
| LP8K | lp8k | lp8k | Own file |
| LP4K | lp8k | lp8k | Same die; iCEcube2 also shares the library name |
| HX8K | hx8k | hx8k | Own file |
| HX4K | hx8k | hx8k | **Borrowed**: iCEcube2 has a library of its own, not read |
| iCE5LP4K | u4k | u4k | Own file |
| iCE5LP1K, 2K | u4k | u4k | Same die |
| UP5K | up5k | up5k | Own file |
| UP3K | up5k | up5k | Same die |
| UL1K | ul1k | ul1k | Own file |
| UL640 | ul1k | ul1k | Same die |
| **LM1K, 2K, 4K** | lm4k | lm4k | Project Combine's LM speed class, converted (`tools/pc2ice.py`); not checked against iCEcube2 |

Until 2026-11-02 LM timing was LP8K's, because the LM library may not be read without the owner's permission (old figures in brackets above). Now the LM timing comes from Project Combine's open database (`patches/icestorm/0001`, `patches/nextpnr/0026`); the LM library was never read. LM is slower than the old estimate: 0.59-0.77x its fmax on the designs compared (`online-sources.md`). Outputs say where the data comes from.

One upstream oddity, not fixed: the `SB_IO` setup branch in `arch.cc` omits LP4K, which then gets HX values.

## Changes

| File | What |
|---|---|
| `patches/nextpnr/0020-ice40-lm4k-device.patch` | `--lm4k`, chip database, LP8K timing, warning |
| `patches/nextpnr/0021-ice40-extra-packages.patch` | `--extra-pins`, `ice40/extra_packages.txt` |
| `patches/nextpnr/0022-ice40-lm4k-pll-sdo.patch` | LM4K SDO wire |
| `patches/nextpnr/0023-ice40-extra-ieren.patch` | IE/REN entries for added packages |
| `patches/nextpnr/0024-ice40-lm4k-warmboot-gbuf.patch` | LM4K WARMBOOT order, global pads |
| `patches/nextpnr/0025-ice40-ultra-gbuf-pads.patch` | iCE5LP, UP5K: the same global pads |
| `scripts/install_deps.sh` | `lm4k` in the device list |
| `patches/nextpnr/README.md` | Rows 0020 to 0025, swap pending |
| `lib/ice40/extra_packages.txt` | Pin tables and IE/REN entries (Project Combine, 0BSD, commit 234343d) |
| `tools/icebox_vlog.py` | Reads those tables; LM4K fixes |
| `scripts/env.sh`, `synth.sh`, `pnr.sh`, `formal.sh`, `build.sh`, `check.sh` | Additive: LM device, tool selection, warnings, `CHECK_CYCLES` |
| `tests/parts/`, `designs/part_*`, `designs/lm_*` | The matrix, its references and README |

**Merge state.** See [One binary](#one-binary-the-whole-chain). The results in the matrix below that section came from `/opt/par/ice40-parts/bin/nextpnr-ice40` (`0020` to `0024` on the series, without `0008` to `0014`) for LM parts and added packages, and from the default binary for the rest; the part sample gave the same lines on the merged binary.

## Decisions taken while the owner was away

- **Project Combine for the part list, pin tables and IE/REN.** The brief names IceStorm, Trellis and Oxide as open databases; this one is not named. It is open, third party and 0BSD, not a Lattice file, and was checked against IceStorm: 51 package tables agree, 1 differs (HX640 VQ100, five pads not bonded, handled by leaving them out) and 27 are missing from IceStorm. The owner may want to review this. Its speed data was not used, though a few lines of it appeared in search output.
- **Reference builds for names iCEcube2 accepts or refuses.** Each is a normal build or a name probe with only the answer kept. This is not fuzzing, but the owner may want to look at `tests/parts/ice_probe.sh`.

## Not verified

- **No device.** Pad behaviour, electrical limits and WARMBOOT itself are untested in silicon.
- **LM timing.** From open data only; not compared with iCEcube2's timer or measured on a device.
- **15 refused pairs.** No vendor comparison; 10 of them rest on Project Combine's table alone, and check and formal cannot find a wrong pin there.
- **41 IE/REN entries**, on UP5K, LM4K and iCE5LP, inferred from a rule.
- **Planted faults** cover only the designs in `faults.txt`. Variant b never had them; it gets check, formal and the comparison, and does not run the check on iCEcube2's bitstream.
- **Variant c** (LED pads as plain `SB_IO`) has no comparison, because iCEcube2 refuses that form.
- **Check depth.** 2000 cycles on pin designs. The check reads no pull-ups, IE/REN or pin types beyond behaviour; only the iCEcube2 comparison does.
- **Second LM4K PLL and LM hard IP:** not covered.
- `nextpnr --ul1k --test` fails an archcheck assertion in the default binary too, so it is not from these patches. Not investigated.

## Reruns

Results here are from the last run of each design.

- **Killed simulations:** another stream's `pkill -f 'vvp -n sim'` at 23:51:10 overlapped `part_hx640_vq100_a`, `part_hx8k_bg121_a`, `part_hx8k_bg121_b` and `part_hx8k_cb132_a`. All four were deleted and rerun, and gave the same result lines.
- **Stale references:** `part_u4k_cm36_b` had an old error from before a pin change, and `part_u1k_sg48_*`, `part_u2k_sg48_*` older bitstreams. Rebuilt, and the designs rerun.
- **After each fix:** the LM4K die's 38 designs after `0024`, the UMG225 pair after `0023`, and the 12 iCE5LP designs after the comparator rule. `ipcmp_x.py` was broken for about two minutes during the LM rerun, leaving empty comparisons; a search for empty fields found none left.
- **Parallelism:** the matrix ran at 3 jobs, lowered to 1 during one chip database build. No kill by the memory reaper was seen.
