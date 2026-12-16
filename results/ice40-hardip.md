# iCE40 hard IP tests

**Result: the open flow builds all 251 hard IP test designs. All 251 pass formal, and 235 also pass the simulation check. The other 16 are tests whose signature cannot change or goes unknown; both now have replacement designs that pass.** `SB_IR_DRV` on the iCE5LP, once refused, is now supported (patches nextpnr/0027 and icestorm/0002). Its configuration bits match iCEcube2 on all 8 test designs, which cover every current setting bit.

The tests found two bugs that reach users of the default flow, both fixed in the project's scripts and tools:

- **Synthesis on the UP5K silently changed an instantiated `SB_MAC16`.** `synth_ice40 -dsp` resets all its parameters (`A_REG` 1 to 0, `MODE_8x8` 1 to 0). Formal cannot see this, because it starts from the netlist after synthesis. The simulation check caught it.
- **`scripts/check.sh` never compared the inputs of cells without outputs on iCE40** (`SB_WARMBOOT`, `SB_LED_DRV_CUR`). A planted fault on `SB_WARMBOOT` passed it. Now compared.

**Patches 0008-0014 were judged safe on this evidence, and are now in the default binary.** The whole series was merged into `/opt/ice40opt/bin` on 2 Nov, and 0027 was added on 3 Nov. Before each change, all iCE40 designs outside these tests gave the same bitstream from the old default binary and from the new one: 19 designs for 0008-0014, and 39 for 0027.

Nothing here has run on a device. A pass means the bitstream matches the source and, where a reference exists, iCEcube2's configuration bits. It does not show what the silicon does.

## Hard IP designs: 251

Binaries: results come from three builds of the patch series, SEEDN=2, so fmax here is not comparable with a run of 8 seeds. `nextpnr-ice40.0014` ran the designs patch 0014 touches and the newest designs, `.0013` most others from the restart, and the build without 0013 about 109 of the first ones. 8 sample designs gave identical bitstreams on the first two builds. The 109 were not all rerun.

| Letter | Meaning | Designs |
|---|---|---:|
| P | Both flows build, both checks pass, formal passes, IP bits equal | 176 |
| n | Open flow clean; this design has no iCEcube2 reference (no new vendor runs) | 42 |
| o | Open flow clean; iCEcube2 refuses the design | 8 |
| b | All checks pass, bits differ from iCEcube2 | 3 |
| x | See the list below | 22 |

| IP design | hx1k | lp1k | lp384 | hx4k | lp4k | hx8k | lp8k | up3k | up5k | u1k | u2k | u4k | ul640 | ul1k |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| barcode | - | - | - | - | - | - | - | - | - | - | - | - | P | P |
| filter | - | - | - | - | - | - | - | o | o | - | - | - | - | - |
| gb | P | P | P | P | P | P | P | P | P | P | P | P | P | P |
| gbpad20 | - | - | - | - | - | - | - | - | - | - | - | P | - | - |
| gbpad35 | - | - | - | - | - | - | - | - | - | - | - | P | - | - |
| gbpad37 | - | - | - | - | - | - | - | - | - | - | - | P | - | - |
| hfdiv | - | - | - | - | - | - | - | P | P | P | P | P | P | P |
| hfdiv3 | - | - | - | - | - | - | - | - | P | - | - | P | - | P |
| hftrim | - | - | - | - | - | - | - | - | o | - | - | - | - | - |
| hftrimen | - | - | - | - | - | - | - | - | o | - | - | - | - | - |
| i2c | - | - | - | - | - | - | - | P | P | o | P | P | - | - |
| i2c0 | - | - | - | - | - | - | - | P | P | P | P | P | - | - |
| i2c1 | - | - | - | - | - | - | - | P | P | P | P | P | - | - |
| i2cdly | - | - | - | - | - | - | - | P | P | - | - | P | - | - |
| i2cfifo | - | - | - | - | - | - | - | - | - | - | - | - | o | P |
| i2cfifo0 | - | - | - | - | - | - | - | - | - | - | - | - | P | P |
| i2cfifo1 | - | - | - | - | - | - | - | - | - | - | - | - | P | P |
| i2cnodly | - | - | - | - | - | - | - | b | b | - | - | b | - | - |
| i2cpads0 | - | - | - | - | - | - | - | P | P | - | - | P | - | - |
| i2cpads1 | - | - | - | - | - | - | - | - | P | P | - | P | - | - |
| i3c | - | - | - | - | - | - | - | P | P | - | - | - | - | - |
| i3cpu | - | - | - | - | - | - | - | P | P | - | - | - | - | - |
| i3cpull10 | - | - | - | - | - | - | - | - | P | - | - | - | - | - |
| i3cpull3 | - | - | - | - | - | - | - | - | P | - | - | - | - | - |
| i3cpull6 | - | - | - | - | - | - | - | - | P | - | - | - | - | - |
| i3cweak | - | - | - | - | - | - | - | - | P | - | - | - | - | - |
| i3cweak3 | - | - | - | - | - | - | - | - | P | - | - | - | - | - |
| iood | - | - | - | - | - | - | - | P | P | P | P | P | P | P |
| ir400 | - | - | - | - | - | - | - | - | - | - | - | - | P | P |
| ir500 | - | - | - | - | - | - | - | - | - | - | - | - | P | P |
| irdrv | - | - | - | - | - | - | - | - | - | P | P | P | - | - |
| irdrv2..6 | - | - | - | - | - | - | - | - | - | - | - | P | - | - |
| irip | - | - | - | - | - | - | - | - | - | - | - | - | P | P |
| ledda | - | - | - | - | - | - | - | P | P | - | - | - | P | P |
| mac | - | - | - | - | - | - | - | n | n | n | n | n | - | - |
| osc | - | - | - | - | - | - | - | P | P | P | P | P | P | P |
| oscfab | - | - | - | - | - | - | - | - | P | - | - | P | - | P |
| pll | P | P | - | P | P | P | P | P | P | P | P | P | o | P |
| pll2fcore | P | - | - | P | - | P | x | P | P | - | - | x | - | P |
| pll2fpad | P | - | - | P | - | P | P | P | P | - | - | P | - | P |
| pll2pad | P | - | - | P | - | P | P | P | P | - | - | P | - | P |
| pll2x | - | - | - | - | - | P | - | - | - | - | - | - | - | - |
| plldyn | x | - | - | - | - | x | - | - | P | - | - | P | - | x |
| pllpad | P | - | - | P | - | x | P | P | P | - | - | P | - | P |
| ram | n | n | - | n | n | n | n | n | n | n | n | n | n | n |
| rampos | - | - | - | - | - | - | - | n | n | n | n | n | - | - |
| rgb | - | - | - | - | - | - | - | - | - | P | P | P | - | - |
| rgba | - | - | - | - | - | - | - | P | P | - | - | - | P | P |
| rgbam1 | - | - | - | - | - | - | - | P | P | - | - | - | P | P |
| smcclk | - | - | - | - | - | - | - | - | - | n | n | n | - | - |
| spi | - | - | - | - | - | - | - | P | P | o | P | P | - | - |
| spi0 | - | - | - | - | - | - | - | P | P | P | P | P | - | - |
| spi1 | - | - | - | - | - | - | - | P | P | P | P | P | - | - |
| spipads0 | - | - | - | - | - | - | - | P | P | - | - | P | - | - |
| spipads1 | - | - | - | - | - | - | - | - | P | P | - | P | - | - |
| spram | - | - | - | - | - | - | - | x | x | - | - | - | - | - |
| spram2 | - | - | - | - | - | - | - | n | n | - | - | - | - | - |
| warmboot | x | x | x | x | x | x | x | x | x | x | x | x | x | x |
| warmboot2 | n | n | n | n | n | n | n | n | n | n | n | n | n | n |

Counts over the 251: open flow builds 251, formal passes 251, open check passes 235. iCEcube2 builds 200; its bitstream passes the check on 179. IP bits match on 197 of 200, and no log of block inputs differs. `irdrv2..6` are five `IR_CURRENT` values on `u4k`: 0b1, 0b1111, 0b111111, 0b11111111 and 0b1111111111. `irdrv` uses 0b11. All are on the CM36 package, the only one with the IR pad bonded (ball A6).

These designs are small and were not built to measure speed.

### The 22 marked x

| Designs | What fails | Why | Open flow affected? |
|---|---|---|---|
| `hip_warmboot_*` (14) | Check, both flows: outputs never change | Test design: two signature bits cancel. Formal passes and bits match (`_lp384`: iCEcube2 refuses it, formal passes). The source stays, as its references depend on it | No. `hip_warmboot2_*` passes on all 14 parts |
| `hip_spram_*` (2) | Check, both flows: output unknown | Test design: Yosys's model reads unknown from unwritten memory and after every write. Formal passes and bits match | No. `hip_spram2_*` passes on both parts |
| `hip_pllpad_hx8k`, `hip_pll2fcore_lp8k`, `hip_pll2fcore_u4k` | Check of the **iCEcube2** bitstream only | The decompiler does not know the wire iCEcube2 used for `LOCK`. Tied to `LOCK`, all three pass (inferred from that) | No, but see below |
| `hip_plldyn_hx1k`, `_ul1k` | Check of the **iCEcube2** bitstream only | The same for `SDO`. Tied to `SDO`, both pass; on `_ul1k` the other five PLL outputs were tried and fail | No, but see below |
| `hip_plldyn_hx8k` | Check of the **iCEcube2** bitstream only | **Not explained.** No PLL output makes it pass; `SDO` comes closest (cycle 23). Its decompile also shows `LATCHINPUTVALUE` as constant 0, not followed up | Not known. Open check, formal and bits pass |

### Open question: which wire carries `SDO`

On `hx1k`, `hx8k` and `ul1k` iCEcube2 reads `SDO` on `neigh_op_bnr_4`. IceStorm's table, and so nextpnr, uses `neigh_op_bnr_3`. **No reference here reads wire 3, so the open flow's `SDO` on these parts has no vendor evidence.** `LOCK` does (inferred from their passing): most references use IceStorm's wire, and three use another. It matters only for reading back through `SDO` in a dynamic PLL. Settling it takes a device, or a vendor build fuzzing the wire, and both need the owner.

### The 3 marked b: `hip_i2cnodly_*`

The source asks for `SDA_INPUT_DELAYED = 0`. The open flow writes 0, iCEcube2 keeps 1, on both I2C sites of `u4k`, `up3k` and `up5k`. iCEcube2 does read the attribute: `hip_i2cdly` matches bit for bit, including `SDA_OUTPUT_DELAYED = 1`, and so does the design without it. So the open flow honours the source and iCEcube2 ignores this one request (inferred). Whether turning the delay off works in silicon, or the vendor forces it for a reason, cannot be decided from open sources. Left as it is.

## Bugs found and fixed

| Where | Fault | Fix | Effect outside these tests |
|---|---|---|---|
| `scripts/synth.sh` | `-dsp` on the UP5K rewrites an instantiated `SB_MAC16`. `ice40_dsp.pmg` matches `SB_MAC16` and sets all parameters; a Yosys of 2026-10-13 has the same code | `-dsp` left out when a source names `SB_MAC16`. **Such a design's inferred multipliers then become LUTs** | None: no source outside `hip_*` names it. Worth reporting upstream |
| `scripts/synth.sh` | A source naming a cell Yosys lacks (`SB_I2C_FIFO`, `SB_SMCCLK`...) stopped synthesis unless `design.cfg` read the black boxes | Reads `tests/hardip/cells_extra.v` when a source names one | Only such sources |
| `scripts/check.sh` | iCE40: inputs of cells without outputs not compared with the RTL | Same comparison as the ECP5 branch | Applies to every iCE40 check. On the designs rerun, none failed from it. Runs of any stream before the night of 2 Nov did not have it |
| `tools/icebox_vlog.py` | Read and write clock polarity of negative-edge RAM swapped on the 5k and u4k dies | Rule of nextpnr: every die but the 1k. Upstream `icebox_vlog` tests for `8k` only, from 2015 | Only negative-edge RAM. No kept reference has any; `lm_ram_lm4k` of another stream does |
| `tools/icebox_vlog.py` | u4k: RGB outputs on pads 13-11,21 from IceStorm's table; iCEcube2 uses 4-6,21 | Those pads, in the 5k's order | `hip_rgb_*` went from failing to P |
| `tools/icebox_vlog.py` | `SB_IO_OD` on `u4k`, 5k: decompiled as a plain output (table lists `ul1k` only) | `ICEBOX_OD_PORTS`, set by `tests/hardip/equiv.sh` from the source's cells | Opt-in. That a pad is open-drain comes from the source, not the bitstream, and is not checked |
| `tools/icebox_vlog.py` | `KeyError: 'SHIFTREG_DIV_MODE'` on 5k two-output PLLs | Handled | `hip_pll2fcore_up*` |
| nextpnr, patch 0014 | PLL pad bits differ from iCEcube2. `hx1k` two-output: `ENABLE_ICEGATE` in the wrong place, port B's input on. `up3k`/`up5k`: `cf_bit_39` on the PLL's own pad | As iCEcube2 sets them; the decompiler reads both forms | 11 designs from b or bits-differ to bits match |

Why negative-edge RAM follows nextpnr: nextpnr's commits `0a8c4116` ("Fix UltraPlus BRAM clock polarity", 2022) and `b3c33bd0` (2023, all but the 1k) changed it on purpose; IceStorm shares the 5k's RAM database with the 8k since `a594728`; `ul1k` agrees by iCEcube2 netlists; arachne-pnr disagrees but is also wrong for the 8k against the other two. **No vendor netlist checks the 5k and u4k** (the owner's permission would be needed for a vendor build), so `hip_ram_*` there shows nextpnr and the decompiler agree, not the silicon.

Effect of patch 0014 on the device, inferred: `cf_bit_39` selects the strength of a pull-up that nextpnr's code has off on that pad, and the input enable is on a pad the PLL has taken, so neither should matter. `ICEGATE` may: on `hx1k` the old build set a bit iCEcube2 leaves at 0 and left the one it sets, so a two-output PLL's gate may not have worked. No check here shows which encoding works; patch 0014 follows iCEcube2. Formal reads both and compares with the source.

## Hard IP the open flow lacked

| Primitive | Where | Status |
|---|---|---|
| `SB_IR_DRV` | iCE5LP | **Added, nextpnr patch 0027 and IceStorm patch 0002.** The bits come from Project Combine's open database (`siliconblue.txt`, credited in results/online-sources.md), and iCEcube2 confirms them bit for bit on 8 designs. These are the enable, the 10 current bits, the `IRLEDEN` and `IRPWM` inputs, and pad (21, 21, 0). The current reference comes from `SB_LED_DRV_CUR`, as for `SB_RGB_DRV`. As in iCEcube2, it is refused when `IR_CURRENT` is not a 10-bit thermometer code or the package does not bond the pad (only CM36 does) |
| `SB_SMCCLK` | iCE5LP | **Added, patch 0013.** IceStorm's SMCCLK cell, one clock output, no configuration. The name is this project's, as no open source gives one. Frequency not known |
| `SB_IO_I3C` | UltraPlus | Added, patch 0012 |
| `SB_IO_OD` | iCE40 Ultra, UltraPlus | Added, patch 0009 |
| `SB_I2C` sites | iCE5LP | Added, patch 0008 |
| `SB_HFOSC` fabric clock, pad-to-global bits | iCE5LP | Added, patch 0011 |
| `SB_BARCODE_DRV`, `SB_I2C_FIFO`, `SB_IR400_DRV`, `SB_IR500_DRV`, `SB_IR_IP` | UltraLite | In the series before this work; tested here |
| `SB_MAC16` | iCE5LP, UP | Now tested directly. Only source-instantiated tests were missing |

**Cannot be done, and why:**

| What | Why |
|---|---|
| I/O standards beyond LVCMOS and LVDS (SSTL, MDDR) | Not in nextpnr, no IceStorm data seen. Not hard IP |
| LM4K | Another stream's work (patches 0020, 0021). Its timing is not known without `ice40LM4K.lib`, which needs permission |

## Patches 0008-0014 and the default binary

**Safe, on this evidence:**

| Test | Binary | Result |
|---|---|---|
| Same bitstream as the default binary, 19 iCE40 designs, seed 1, flow options | with 0013 | All 19 the same |
| The same | with 0014 | All 19 the same |
| Check and formal on those bitstreams | see below | All 19 pass |
| `tests/nextpnr/run.sh`, 5 designs, one at a time | with 0013 | ALL PASS on each; not rerun with 0014 |
| Patches 0008-0014, 0020, 0021 apply in order on the base | - | Apply. `pack.cc` as my tree; `bitstream.cc` differs by the other stream's 8 lines |

- `multi_rv2` (7761 proven), `vox_ul1k` (595) and `uart_up3k` (811) were proven with 0013 and `FORMAL_TIMEOUT=3600`; `multi_rv2` needed more than the 900 s it had before. The other 16 were proven with the binary without 0013.
- Binaries' hashes: default `2c0254c3`, with 0013 `bb098146`, with 0014 `769113d9`.
- Limit: one seed. The changes act only on the cells named, so another seed should behave the same; that is reasoning, not a test. The hip designs themselves do change, as intended.

They were applied with the series merge of 2 Nov, a rebuild that included the chip database. Patch 0027 was added on 3 Nov, also with a chip database rebuild. The binary it replaced is kept as `nextpnr-ice40.pre-ir`.

## Do the checks catch a fault?

A fault is planted in the synthesis netlist and routed; the checks compare with the original netlist. All on a design whose unplanted bitstream passes.

| Design | Fault | Check | Formal |
|---|---|---|---|
| `hip_iood_u4k` | `DOUT0` from `sin` | caught | caught |
| `hip_filter_up5k` | `FILTERIN` from the other filter | caught | caught |
| `hip_smcclk_u4k` | Clock left open | caught (not before the test was fixed) | caught |
| `hip_mac_u4k`, `hip_mac_up5k` | `CE` of the other cell | caught | caught |
| `hip_rampos_up5k`, `hip_ram_hx1k` | `WE` of the other RAM | caught | caught |
| `hip_ram_hx1k`, `_up5k`, `_u4k` | Negative read clock made positive | caught | caught |
| `hip_rgb_u4k` | `RGB0PWM` from `sin` | caught | caught |
| `hip_warmboot2_u4k` | `S1` from `sin` | caught (**passed** before `check.sh` was fixed) | caught |
| `hip_plldyn_hx1k` | `ENABLE_ICEGATE_PORTA` 0 | **passes** | caught |
| `hip_spram2_up5k` | Address of another RAM | **passes** | caught |
| `hip_irdrv_u4k` | `IRPWM` from `sin` | caught | caught |
| `hip_irdrv_u4k` | One more `IR_CURRENT` bit set in the bitstream | **passes** | caught (parameter compare) |

The three that pass the check are expected. Two are configuration bits with no model, and one is an address change that each write-then-read makes invisible. So formal is needed, not only the check. Refusals were also tested. `IR_CURRENT = 0b0000000101` is refused as not a thermometer code. `SB_IR_DRV` on `u4k` SG48 is refused because the pad is not bonded. Before that check was added, the second case built silently.

## Tristate pads and the formal check

**Result: `scripts/equiv.sh` as it was did not prove output enables or which pad a read-back comes from, and `scripts/check.sh` did not catch either fault on `vox_ul1k`. The coordinator has applied the correction (`EQ_TRI` in `scripts/equiv.sh`). `vox_ul1k` passes with it: 595 proven, on a same-bitstream build.** Other kept `vox_ul1k` bitstreams were not re-proven by this stream; `scripts/refresh_formal.sh` does that, and 32 scoreboards list the design.

Why: `proc` folds the reference model's `OE ? dout : 1'bz` to `dout`, so the enable is gone before the comparison. `vox_ul1k` drives `D_OUT_0 = 0` on both I2C pads, so its reference had the pads constant 0.

Test on `vox_ul1k`: real bitstreams, kept seed and options, default binary, with the correction applied privately at the time.

| Bitstream | `check.sh` | `equiv.sh` as it was | `equiv.sh` corrected |
|---|---|---|---|
| Unplanted | pass | pass, 534 proven | pass, 594 proven |
| `i2c_sda` output enable from `i2c_scl`'s net | **pass** | **pass, 534 proven** | fail: `i2c_sda\EQ_TRI.E` |
| `i2c_scl` output enable from `i2c_sda`'s net | **pass** | **pass, 534 proven** | fail: `i2c_scl\EQ_TRI.E` |
| `D_IN_0` of the two pads swapped | **pass** | **pass, 534 proven** | fail: `i2c_sda_read_async`, `i2c_scl_read_async` |

These plants were not repeated against the shared script after it changed. Proof counts are not a measure of coverage: the corrected check counts 538 cells on one planted bitstream and 594 on the others.

| Family | Evidence | Designs with tristate pads |
|---|---|---|
| iCE40 | `1'bz` pad assignments in the decompiled `w4_s1-16` bitstreams, all 19 designs | `vox_ul1k`: 2 pads. The other 18: none |
| ECP5 | Pad types in the 7 kept configurations of `ecp5-speed/kept/final_1`: only inputs and outputs | None. `scripts/equiv_ecp5.sh` was not tested on a tristate pad |

Regression with the correction, same result as before: `crc8_hx1k` 618 proven, `acc8_lp4k` 1036, `acc2s_ul640` 283, `fir_up5k` 1010.

Before the correction the formal check did not prove `vox_ul1k`'s pads net by net; the 10 kept `vox_ul1k` bitstreams were proven again afterwards (`results/vox_reprove.txt`).

## Not verified

- **Nothing ran on a device.** The behaviour of hard IP blocks is stand-ins (`scripts/sim_cells.py`), which show that ports and configuration reach the block, not what it does.
- **The 42 designs marked n have no vendor reference**: `hip_mac`, `hip_ram`, `hip_rampos`, `hip_smcclk`, `hip_spram2`, `hip_warmboot2`. They are checked against the source only.
- `SB_SMCCLK`: frequency unknown, stand-in invented; iCEcube2 inserts this oscillator on its own and the primitive name is ours.
- Whether LED pads on `u4k` and 5k are open-drain in silicon when placed as plain `SB_IO`, as other streams' designs do: not known.
- icetime and nextpnr disagree on DSP paths: `hip_mac_up5k` 57.45 against 140.53 MHz, `hip_mac_u4k` 178.26 against 128.80. Not looked into. Which is right for a registered `SB_MAC16` is open.
- `uart_up3k`'s check has 44.4 % of output bits known in RTL. It passes, but over less than half of them. Not looked into.
- SB_IO_OD: the open-drain property itself comes from the source (see the table above).

## Runs interrupted and repeated

| What | Effect | What was done |
|---|---|---|
| **My error:** a duplicate `SB_SMCCLK` in `scripts/sim_cells.py`, about 21:55-21:58 on 1 Nov | **Broke every iCE40 `check.sh` on all streams for those minutes.** I first blamed another stream, wrongly | Fixed. Runs of other streams in that window need repeating |
| Another stream's `pkill -f 'vvp -n sim'`, 23:51:10 on 1 Nov | Cut 3 of my checks: `hip_spi0_up5k` and `hip_spi1_u1k` (reference side), same-bitstream `uart_up3k` | All 3 rerun; results here are the reruns |
| `scripts/check.sh` replaced while running, 23:16 on 1 Nov | `syntax error` on `hip_ram_up5k`, `hip_plldyn_hx1k`, `_hx8k` | All rerun. No such line remains |
| Memory reaper, twice; an outside `Terminated` of the run's `xargs`, once, source unknown | 27 invalid blank results discarded | Rerun, under the memory gate |
| Earlier claims retracted | `i2cpads`, `spipads` old passes assumed, in fact failing unmutated; a "60-cell coverage" claim. Proof counts are not coverage | Retested with the corrected tests |
| iCEcube2 reference copies | Scratch copies deleted after 192 were verified identical; probe error lines of `gbpad23`, `gbpad39` lost | - |
