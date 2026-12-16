# Nexus probes: what the open flow builds, per die, part and IO standard

Measured with `scripts/probe_nexus.py` (Yosys 0.70 with the patch in `patches/yosys`, `nextpnr-nexus` with `patches/nextpnr-nexus` and the speed patches, prjoxide pack, then the decompiler), 2026-11-02. "ok" means the small design went through those tools and packed: the bits exist. It does not show the feature works. No hardware was used. Conclusions are in `results/nexus-coverage.md`.

## Device names

174 of 216 names nextpnr lists build a trivial design on two pads of that package. The 42 that fail all stop at the same place, `prjoxide pack`, `chip.rs:564`: the name has no variant (no IDCODE) in the database.

| failing names, die and package | names |
|---|---|
| LFD2NX-40 BG196 | 6 |
| LFD2NX-40 BG256 | 6 |
| LFD2NX-40 MG121 | 6 |
| LIFCL-17 BG256 | 6 |
| LIFCL-17 MG121 | 6 |
| LIFCL-17 SG72 | 6 |
| LIFCL-17 UWG72 | 6 |

All failing names are ES parts. An IDCODE cannot be invented, so these are blocked on the database.

## Primitives

`check` is what the decompiler does with the result: `refused` is a stop with a reason, `modelled` means it did not refuse. A `prim:` line instantiates the primitive with default parameters, often with its outputs unused: `modelled` there can mean the block is simply not used, and nothing is shown about what it does.

| probe | LIFCL-40 | LIFCL-17 | LFD2NX-40 | check | what |
|---|---|---|---|---|---|
| hand:osca | ok | ok | ok | modelled | OSCA, 450 MHz divided |
| hand:pll | ok | ok | ok | modelled | PLL, 25 MHz in, x4 on CLKOP |
| hand:dcc_gate | ok | ok | ok | modelled | DCC with a live enable |
| hand:dcs | ok | ok | ok | modelled | DCS clock switch |
| hand:gsr | nextpnr | nextpnr | nextpnr | - | GSR |
| hand:lram_sp | ok | ok | ok | refused | SP512K, large RAM |
| hand:lram_infer | ok | ok | ok | modelled | LRAM inferred, 32 x 16k (attribute lram) |
| hand:ebr_sp | ok | ok | ok | refused | SP16K |
| hand:ebr_dp | ok | ok | ok | modelled | DP16K, both ports |
| hand:ebr_fifo | nextpnr | nextpnr | nextpnr | - | FIFO16K |
| hand:ebr_outreg | ok | ok | ok | modelled | EBR inferred with output register |
| hand:ebr_init | ok | ok | ok | modelled | EBR inferred with contents |
| hand:lutram | ok | ok | ok | modelled | LUT RAM inferred |
| hand:mul9 | ok | ok | ok | modelled | multiplier inferred, 9 x 9 |
| hand:mul18 | ok | ok | ok | modelled | multiplier inferred, 18 x 18 |
| hand:mul36 | ok | ok | ok | modelled | multiplier inferred, 36 x 36 |
| hand:mac18 | ok | ok | ok | modelled | MAC inferred (lattice_dsp_nexus) |
| hand:ff_async | ok | ok | ok | modelled | flip-flop, async set and reset |
| hand:ff_neg | ok | ok | ok | modelled | flip-flop, falling edge |
| hand:latch | yosys | yosys | yosys | - | transparent latch |
| hand:iddrx1 | ok | ok | ok | refused | IDDRX1 on a pad |
| hand:oddrx1 | ok | ok | ok | refused | ODDRX1 on a pad |
| hand:ifd | nextpnr | nextpnr | nextpnr | - | IFD1P3BX input register |
| hand:ofd | nextpnr | nextpnr | nextpnr | - | OFD1P3BX output register |
| hand:delaya | ok | nextpnr | ok | refused | DELAYA on a pad |
| hand:iddrx2 | ok | nextpnr | ok | refused | IDDRX2 with ECLKSYNC, ECLKDIV |
| hand:oddrx2 | ok | nextpnr | ok | refused | ODDRX2 with ECLKSYNC, ECLKDIV |
| hand:dqs | nextpnr | nextpnr | nextpnr | - | DQSBUF, DDRDLL |
| hand:dphy | ok | nextpnr | nextpnr | modelled | DPHY hard block, lanes on their pads by name |
| hand:dphy_used | ok | nextpnr | nextpnr | refused | DPHY hard block, an output of it used by logic: the check must refuse, not float it |
| hand:dphy_param | ok | nextpnr | nextpnr | refused | DPHY hard block, a parameter away from its default: the check must refuse |
| hand:seio33 | ok | nextpnr | ok | modelled | SEIO33 by hand |
| hand:seio18 | nextpnr | ok | nextpnr | modelled | SEIO18 by hand |
| hand:tristate_ff | ok | ok | ok | modelled | output with a tristate from logic |
| prim:ACC54 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ACC54_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ADC | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ADC_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ALUREG | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ALUREG_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BB_ADC | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BB_CDR | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BB_I3C_A | ok | nextpnr | ok | modelled | instantiated, default parameters |
| prim:BFD1P3KX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BFD1P3LX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BNKREF18 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BNKREF18_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:BNKREF33_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_CLKRST_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_HSE_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_IP_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_JTAG_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_LMMI | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_LMMI_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_MULTIBOOT_CORE | ok | ok | ok | modelled | instantiated, default parameters |
| prim:CONFIG_SEDC_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:CONFIG_WDT_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DCC | ok | ok | ok | modelled | instantiated, default parameters |
| prim:DCS | ok | ok | ok | modelled | instantiated, default parameters |
| prim:DDRDLL | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DDRDLL_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DELAYA | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DELAYB | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DIFFIO18 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DIFFIO18_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DLLDEL | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DLLDEL_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DP16K | ok | ok | ok | modelled | instantiated, default parameters |
| prim:DP16K_MODE | ok | ok | ok | modelled | instantiated, default parameters |
| prim:DPHY | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DPHY_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DPSC512K | ok | ok | ok | refused | instantiated, default parameters |
| prim:DQSBUF | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:DQSBUF_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:EBR | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:EBR_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ECLKDIV | ok | ok | ok | refused | instantiated, default parameters |
| prim:ECLKDIV_CORE | ok | ok | ok | refused | instantiated, default parameters |
| prim:ECLKSYNC | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ECLKSYNC_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:FBMUX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:FBMUX_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:FIFO16K | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:FIFO16K_MODE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:GSR | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:GSR_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:HSE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:I2CFIFO | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:I2CFIFO_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDR71 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDRX1 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDRX2 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDRX2DQ | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDRX4 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDRX4DQ | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IDDRX5 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IFD1P3BX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IFD1P3DX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IFD1P3IX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:IFD1P3JX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:JTAG | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:LRAM | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:LRAM_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:M18X36 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MIPI | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT18 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT18X18 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULT18X36 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULT18X36_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT18_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT36 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT36X36 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULT36_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT9 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULT9X9 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULT9_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULTADDSUB18X18 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULTADDSUB18X18WIDE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:MULTADDSUB36X36 | ok | ok | ok | refused | instantiated, default parameters |
| prim:MULTADDSUB9X9WIDE | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULTIBOOT | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULTPREADD18X18 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:MULTPREADD9X9 | ok | ok | ok | modelled | instantiated, default parameters |
| prim:ODDR71 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX1 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX2 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX2DQ | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX2DQS | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX4 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX4DQ | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX4DQS | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:ODDRX5 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OFD1P3BX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OFD1P3DX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OFD1P3IX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OFD1P3JX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OSC | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OSCA | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OSC_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OSHX2 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:OSHX4 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PCIE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PCIE_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PCLKDIV | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PCLKDIVSP | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PDP16K | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PDP16K_MODE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PDPSC16K | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PDPSC16K_MODE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PDPSC512K | ok | ok | ok | refused | instantiated, default parameters |
| prim:PLL | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PLL_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PREADD9 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PREADD9_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:PUR | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:REFMUX | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:REFMUX_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:REG18 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:REG18_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:SEDC | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:SEIO18 | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:SEIO18_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:SEIO33 | ok | nextpnr | ok | modelled | instantiated, default parameters |
| prim:SEIO33_CORE | ok | nextpnr | ok | modelled | instantiated, default parameters |
| prim:SGMIICDR | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:SGMIICDR_CORE | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:SP16K | ok | ok | ok | refused | instantiated, default parameters |
| prim:SP16K_MODE | ok | ok | ok | refused | instantiated, default parameters |
| prim:SP512K | ok | ok | ok | refused | instantiated, default parameters |
| prim:TSALLA | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:TSHX2DQ | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:TSHX2DQS | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:TSHX4DQ | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:TSHX4DQS | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |
| prim:WDT | nextpnr | nextpnr | nextpnr | - | instantiated, default parameters |

First errors (rerun 2026-11-03 after the large RAM, DCS and nextpnr 0005-0008 changes: 36 modelled, 17 refused; before: 33, 20. Large RAM instantiated with default parameters is refused because the library's defaults turn ECC and GSR on, which have no model):
```
hand:gsr LIFCL-40 nextpnr: ERROR: Cell type 'GSR' instantiated as 'u' is not supported by this device.
hand:gsr LIFCL-17 nextpnr: ERROR: Cell type 'GSR' instantiated as 'u' is not supported by this device.
hand:gsr LFD2NX-40 nextpnr: ERROR: Cell type 'GSR' instantiated as 'u' is not supported by this device.
hand:lram_sp LIFCL-40 refused: LRAM R18C86 LRAM0: GSR is ENABLED: not modelled (only DISABLED, as nextpnr writes it for what Yosys maps)
hand:lram_sp LIFCL-17 refused: LRAM R20C0 LRAM4: GSR is ENABLED: not modelled (only DISABLED, as nextpnr writes it for what Yosys maps)
hand:lram_sp LFD2NX-40 refused: LRAM R40C86 LRAM1: GSR is ENABLED: not modelled (only DISABLED, as nextpnr writes it for what Yosys maps)
hand:ebr_sp LIFCL-40 refused: EBR CIB_R11C3:EBR_1: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
hand:ebr_sp LIFCL-17 refused: EBR CIB_R11C23:EBR_9: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
hand:ebr_sp LFD2NX-40 refused: EBR CIB_R47C84:EBR_9: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
hand:ebr_fifo LIFCL-40 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
hand:ebr_fifo LIFCL-17 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
hand:ebr_fifo LFD2NX-40 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
hand:latch LIFCL-40 yosys: ERROR: Latch inferred for signal `\top.\a' from process `\top.$proc$t.v:5$2': $auto$proc_dlatch.cc:559:proc_dlatch$132
hand:latch LIFCL-17 yosys: ERROR: Latch inferred for signal `\top.\a' from process `\top.$proc$t.v:5$2': $auto$proc_dlatch.cc:559:proc_dlatch$132
hand:latch LFD2NX-40 yosys: ERROR: Latch inferred for signal `\top.\a' from process `\top.$proc$t.v:5$2': $auto$proc_dlatch.cc:559:proc_dlatch$132
hand:iddrx1 LIFCL-40 refused: no model for SIOLOGICA.GSR.DISABLED in CIB_R8C0:SYSIO_B7_0_ODD
hand:iddrx1 LIFCL-17 refused: no model for IOLOGICB.GSR.DISABLED in CIB_R29C25:SYSIO_B5_1
hand:iddrx1 LFD2NX-40 refused: no model for SIOLOGICB.GSR.DISABLED in CIB_R20C87:SYSIO_B1_0_EVEN
hand:oddrx1 LIFCL-40 refused: no model for SIOLOGICB.GSR.DISABLED in CIB_R6C0:SYSIO_B7_0_EVEN
hand:oddrx1 LIFCL-17 refused: no model for IOLOGICA.GSR.DISABLED in CIB_R29C22:SYSIO_B5_0
hand:oddrx1 LFD2NX-40 refused: no model for SIOLOGICA.GSR.DISABLED in CIB_R47C87:SYSIO_B2_0_EVEN
hand:ifd LIFCL-40 nextpnr: ERROR: Cell type 'IFD1P3BX' instantiated as 'u' is not supported by this device.
hand:ifd LIFCL-17 nextpnr: ERROR: Cell type 'IFD1P3BX' instantiated as 'u' is not supported by this device.
hand:ifd LFD2NX-40 nextpnr: ERROR: Cell type 'IFD1P3BX' instantiated as 'u' is not supported by this device.
hand:ofd LIFCL-40 nextpnr: ERROR: Cell type 'OFD1P3BX' instantiated as 'u' is not supported by this device.
hand:ofd LIFCL-17 nextpnr: ERROR: Cell type 'OFD1P3BX' instantiated as 'u' is not supported by this device.
hand:ofd LFD2NX-40 nextpnr: ERROR: Cell type 'OFD1P3BX' instantiated as 'u' is not supported by this device.
hand:delaya LIFCL-40 refused: no model for IOLOGICA.GSR.DISABLED in CIB_R56C12:SYSIO_B5_0
hand:delaya LIFCL-17 nextpnr: ERROR: IO 'pad_o_OB_O' is constrained to pin R3 (PCLKT4_3) which is not a general purpose IO pin.
hand:delaya LFD2NX-40 refused: no model for IOLOGICA.GSR.DISABLED in CIB_R56C12:SYSIO_B5_0
hand:iddrx2 LIFCL-40 refused: no model for IOLOGICA.GSR.DISABLED in CIB_R56C12:SYSIO_B5_0
hand:iddrx2 LIFCL-17 nextpnr: ERROR: IO 'pad_o_OB_O' is constrained to pin R3 (PCLKT4_3) which is not a general purpose IO pin.
hand:iddrx2 LFD2NX-40 refused: no model for IOLOGICA.GSR.DISABLED in CIB_R56C12:SYSIO_B5_0
hand:oddrx2 LIFCL-40 refused: no model for IOLOGICB.GSR.DISABLED in CIB_R56C17:SYSIO_B4_1
hand:oddrx2 LIFCL-17 nextpnr: ERROR: IO 'pad_o_OB_O' is constrained to pin R3 (PCLKT4_3) which is not a general purpose IO pin.
hand:oddrx2 LFD2NX-40 refused: no model for IOLOGICB.GSR.DISABLED in CIB_R56C17:SYSIO_B4_1
hand:dqs LIFCL-40 nextpnr: ERROR: Failed to find a placement for DQSBUF 'db'.
hand:dqs LIFCL-17 nextpnr: ERROR: IO 'pad_o_OB_O' is constrained to pin R3 (PCLKT4_3) which is not a general purpose IO pin.
hand:dqs LFD2NX-40 nextpnr: ERROR: Failed to find a placement for DQSBUF 'db'.
hand:dphy LIFCL-17 nextpnr: ERROR: Cell type 'DPHY_CORE' instantiated as 'u' is not supported by this device.
hand:dphy LFD2NX-40 nextpnr: ERROR: Cell type 'DPHY_CORE' instantiated as 'u' is not supported by this device.
hand:dphy_used LIFCL-40 refused: reads the output of a block without a model: R0C2 JLOCK_DPHY_CORE_DPHY0
hand:dphy_used LIFCL-17 nextpnr: ERROR: Cell type 'DPHY_CORE' instantiated as 'u' is not supported by this device.
hand:dphy_used LFD2NX-40 nextpnr: ERROR: Cell type 'DPHY_CORE' instantiated as 'u' is not supported by this device.
hand:dphy_param LIFCL-40 refused: hard block configuration at 0x0e140004 is not modelled
hand:dphy_param LIFCL-17 nextpnr: ERROR: Cell type 'DPHY_CORE' instantiated as 'u' is not supported by this device.
hand:dphy_param LFD2NX-40 nextpnr: ERROR: Cell type 'DPHY_CORE' instantiated as 'u' is not supported by this device.
hand:seio33 LIFCL-17 nextpnr: ERROR: Bel 'X22/Y29/PIOB' of type 'SEIO18_CORE' does not match cell 'u' of type 'SEIO33_CORE'
hand:seio18 LIFCL-40 nextpnr: ERROR: Bel 'X0/Y6/PIOA' of type 'SEIO33_CORE' does not match cell 'u' of type 'SEIO18_CORE'
hand:seio18 LFD2NX-40 nextpnr: ERROR: Bel 'X87/Y46/PIOB' of type 'SEIO33_CORE' does not match cell 'u' of type 'SEIO18_CORE'
prim:ACC54 LIFCL-40 nextpnr: ERROR: Cell type 'ACC54' instantiated as 'u' is not supported by this device.
prim:ACC54 LIFCL-17 nextpnr: ERROR: Cell type 'ACC54' instantiated as 'u' is not supported by this device.
prim:ACC54 LFD2NX-40 nextpnr: ERROR: Cell type 'ACC54' instantiated as 'u' is not supported by this device.
prim:ACC54_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 2.0 of net 's[39]', from X7/Y17/JQ0_SLICEB to X5/Y19/JDSPIN18_ACC54_CORE_ACC54_0.
prim:ACC54_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[102]', from X19/Y17/JQ1_SLICEB to X17/Y19/JPP27_ACC54_CORE_ACC54_0.
prim:ACC54_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[106]', from X78/Y22/JQ0_SLICED to X77/Y19/JPP23_ACC54_CORE_ACC54_0.
prim:ADC LIFCL-40 nextpnr: ERROR: Cell type 'ADC' instantiated as 'u' is not supported by this device.
prim:ADC LIFCL-17 nextpnr: ERROR: Cell type 'ADC' instantiated as 'u' is not supported by this device.
prim:ADC LFD2NX-40 nextpnr: ERROR: Cell type 'ADC' instantiated as 'u' is not supported by this device.
prim:ADC_CORE LIFCL-40 nextpnr: ERROR: Cell type 'ADC_CORE' instantiated as 'u' is not supported by this device.
prim:ADC_CORE LIFCL-17 nextpnr: ERROR: Cell type 'ADC_CORE' instantiated as 'u' is not supported by this device.
prim:ADC_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'ADC_CORE' instantiated as 'u' is not supported by this device.
prim:ALUREG LIFCL-40 nextpnr: ERROR: Cell type 'ALUREG' instantiated as 'u' is not supported by this device.
prim:ALUREG LIFCL-17 nextpnr: ERROR: Cell type 'ALUREG' instantiated as 'u' is not supported by this device.
prim:ALUREG LFD2NX-40 nextpnr: ERROR: Cell type 'ALUREG' instantiated as 'u' is not supported by this device.
prim:ALUREG_CORE LIFCL-40 nextpnr: ERROR: Cell type 'ALUREG_CORE' instantiated as 'u' is not supported by this device.
prim:ALUREG_CORE LIFCL-17 nextpnr: ERROR: Cell type 'ALUREG_CORE' instantiated as 'u' is not supported by this device.
prim:ALUREG_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'ALUREG_CORE' instantiated as 'u' is not supported by this device.
prim:BB_ADC LIFCL-40 nextpnr: ERROR: Cell type 'BB_ADC' instantiated as 'u' is not supported by this device.
prim:BB_ADC LIFCL-17 nextpnr: ERROR: Cell type 'BB_ADC' instantiated as 'u' is not supported by this device.
prim:BB_ADC LFD2NX-40 nextpnr: ERROR: Cell type 'BB_ADC' instantiated as 'u' is not supported by this device.
prim:BB_CDR LIFCL-40 nextpnr: ERROR: Cell type 'BB_CDR' instantiated as 'u' is not supported by this device.
prim:BB_CDR LIFCL-17 nextpnr: ERROR: Cell type 'BB_CDR' instantiated as 'u' is not supported by this device.
prim:BB_CDR LFD2NX-40 nextpnr: ERROR: Cell type 'BB_CDR' instantiated as 'u' is not supported by this device.
prim:BB_I3C_A LIFCL-17 nextpnr: ERROR: Bel 'X22/Y29/PIOB' of type 'SEIO18_CORE' does not match cell 'u' of type 'SEIO33_CORE'
prim:BFD1P3KX LIFCL-40 nextpnr: ERROR: Cell type 'BFD1P3KX' instantiated as 'u' is not supported by this device.
prim:BFD1P3KX LIFCL-17 nextpnr: ERROR: Cell type 'BFD1P3KX' instantiated as 'u' is not supported by this device.
prim:BFD1P3KX LFD2NX-40 nextpnr: ERROR: Cell type 'BFD1P3KX' instantiated as 'u' is not supported by this device.
prim:BFD1P3LX LIFCL-40 nextpnr: ERROR: Cell type 'BFD1P3LX' instantiated as 'u' is not supported by this device.
prim:BFD1P3LX LIFCL-17 nextpnr: ERROR: Cell type 'BFD1P3LX' instantiated as 'u' is not supported by this device.
prim:BFD1P3LX LFD2NX-40 nextpnr: ERROR: Cell type 'BFD1P3LX' instantiated as 'u' is not supported by this device.
prim:BNKREF18 LIFCL-40 nextpnr: ERROR: Cell type 'BNKREF18' instantiated as 'u' is not supported by this device.
prim:BNKREF18 LIFCL-17 nextpnr: ERROR: Cell type 'BNKREF18' instantiated as 'u' is not supported by this device.
prim:BNKREF18 LFD2NX-40 nextpnr: ERROR: Cell type 'BNKREF18' instantiated as 'u' is not supported by this device.
prim:BNKREF18_CORE LIFCL-40 nextpnr: ERROR: Cell type 'BNKREF18_CORE' instantiated as 'u' is not supported by this device.
prim:BNKREF18_CORE LIFCL-17 nextpnr: ERROR: Cell type 'BNKREF18_CORE' instantiated as 'u' is not supported by this device.
prim:BNKREF18_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'BNKREF18_CORE' instantiated as 'u' is not supported by this device.
prim:BNKREF33_CORE LIFCL-40 nextpnr: ERROR: Cell type 'BNKREF33_CORE' instantiated as 'u' is not supported by this device.
prim:BNKREF33_CORE LIFCL-17 nextpnr: ERROR: Cell type 'BNKREF33_CORE' instantiated as 'u' is not supported by this device.
prim:BNKREF33_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'BNKREF33_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_CLKRST_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[3]', from X6/Y3/JQ1_SLICEA to X73/Y0/JOSCCLK_CONFIG_CLKRST_CORE_CONFIG_CLKRST.
prim:CONFIG_CLKRST_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[3]', from X25/Y27/JQ1_SLICEA to X52/Y0/JOSCCLK_CONFIG_CLKRST_CORE_CONFIG_CLKRST.
prim:CONFIG_CLKRST_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[4]', from X85/Y23/JQ1_SLICEC to X73/Y0/JSEDC_CLK_CONFIG_CLKRST_CORE_CONFIG_CLKRST.
prim:CONFIG_HSE_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[4]', from X7/Y3/JQ0_SLICEC to X73/Y0/JCFG_CLK_CONFIG_HSE_CORE_CONFIG_HSE.
prim:CONFIG_HSE_CORE LIFCL-17 nextpnr: ERROR: No wire found for port HSELRSTN on destination cell u.
prim:CONFIG_HSE_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[5]', from X74/Y3/JQ0_SLICEC to X73/Y0/JHSE_CLK_CONFIG_HSE_CORE_CONFIG_HSE.
prim:CONFIG_IP_CORE LIFCL-40 nextpnr: ERROR: Cell type 'CONFIG_IP_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_IP_CORE LIFCL-17 nextpnr: ERROR: Cell type 'CONFIG_IP_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_IP_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'CONFIG_IP_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_JTAG_CORE LIFCL-40 nextpnr: ERROR: Cell type 'CONFIG_JTAG_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_JTAG_CORE LIFCL-17 nextpnr: ERROR: Cell type 'CONFIG_JTAG_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_JTAG_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'CONFIG_JTAG_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_LMMI LIFCL-40 nextpnr: ERROR: No wire found for port LMMIWRRD_N on destination cell u.
prim:CONFIG_LMMI LIFCL-17 nextpnr: ERROR: No wire found for port LMMIWRRD_N on destination cell u.
prim:CONFIG_LMMI LFD2NX-40 nextpnr: ERROR: No wire found for port LMMIWRRD_N on destination cell u.
prim:CONFIG_LMMI_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[9]', from X4/Y6/JQ1_SLICEA to X73/Y0/JLMMIRESETN_CONFIG_LMMI_CORE_LMMI_MODEL.
prim:CONFIG_LMMI_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[20]', from X52/Y3/JQ1_SLICEA to X52/Y0/JRSTSMCLK_CONFIG_LMMI_CORE_LMMI_MODEL.
prim:CONFIG_LMMI_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[9]', from X72/Y21/JQ1_SLICED to X73/Y0/JLMMIRESETN_CONFIG_LMMI_CORE_LMMI_MODEL.
prim:CONFIG_SEDC_CORE LIFCL-40 nextpnr: ERROR: Cell type 'CONFIG_SEDC_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_SEDC_CORE LIFCL-17 nextpnr: ERROR: Cell type 'CONFIG_SEDC_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_SEDC_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'CONFIG_SEDC_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_WDT_CORE LIFCL-40 nextpnr: ERROR: Cell type 'CONFIG_WDT_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_WDT_CORE LIFCL-17 nextpnr: ERROR: Cell type 'CONFIG_WDT_CORE' instantiated as 'u' is not supported by this device.
prim:CONFIG_WDT_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'CONFIG_WDT_CORE' instantiated as 'u' is not supported by this device.
prim:DDRDLL LIFCL-40 nextpnr: ERROR: Failed to find a placement for DDRDLL 'u'.
prim:DDRDLL LIFCL-17 nextpnr: ERROR: Cell type 'DDRDLL_CORE' instantiated as 'u' is not supported by this device.
prim:DDRDLL LFD2NX-40 nextpnr: ERROR: Failed to find a placement for DDRDLL 'u'.
prim:DDRDLL_CORE LIFCL-40 nextpnr: ERROR: Failed to find a placement for DDRDLL 'u'.
prim:DDRDLL_CORE LIFCL-17 nextpnr: ERROR: Cell type 'DDRDLL_CORE' instantiated as 'u' is not supported by this device.
prim:DDRDLL_CORE LFD2NX-40 nextpnr: ERROR: Failed to find a placement for DDRDLL 'u'.
prim:DELAYA LIFCL-40 nextpnr: ERROR: Failed to determine if delay cell 'u' was an input or output delay.
prim:DELAYA LIFCL-17 nextpnr: ERROR: Failed to determine if delay cell 'u' was an input or output delay.
prim:DELAYA LFD2NX-40 nextpnr: ERROR: Failed to determine if delay cell 'u' was an input or output delay.
prim:DELAYB LIFCL-40 nextpnr: ERROR: Failed to determine if delay cell 'u' was an input or output delay.
prim:DELAYB LIFCL-17 nextpnr: ERROR: Failed to determine if delay cell 'u' was an input or output delay.
prim:DELAYB LFD2NX-40 nextpnr: ERROR: Failed to determine if delay cell 'u' was an input or output delay.
prim:DIFFIO18 LIFCL-40 nextpnr: ERROR: Bel 'X0/Y6/PIOA' of type 'SEIO33_CORE' does not match cell 'u' of type 'DIFFIO18_CORE'
prim:DIFFIO18 LIFCL-17 nextpnr: ERROR: Bel 'X22/Y29/PIOB' of type 'SEIO18_CORE' does not match cell 'u' of type 'DIFFIO18_CORE'
prim:DIFFIO18 LFD2NX-40 nextpnr: ERROR: Bel 'X87/Y46/PIOB' of type 'SEIO33_CORE' does not match cell 'u' of type 'DIFFIO18_CORE'
prim:DIFFIO18_CORE LIFCL-40 nextpnr: ERROR: Bel 'X0/Y6/PIOA' of type 'SEIO33_CORE' does not match cell 'u' of type 'DIFFIO18_CORE'
prim:DIFFIO18_CORE LIFCL-17 nextpnr: ERROR: Bel 'X22/Y29/PIOB' of type 'SEIO18_CORE' does not match cell 'u' of type 'DIFFIO18_CORE'
prim:DIFFIO18_CORE LFD2NX-40 nextpnr: ERROR: Bel 'X87/Y46/PIOB' of type 'SEIO33_CORE' does not match cell 'u' of type 'DIFFIO18_CORE'
prim:DLLDEL LIFCL-40 nextpnr: ERROR: Cell type 'DLLDEL' instantiated as 'u' is not supported by this device.
prim:DLLDEL LIFCL-17 nextpnr: ERROR: Cell type 'DLLDEL' instantiated as 'u' is not supported by this device.
prim:DLLDEL LFD2NX-40 nextpnr: ERROR: Cell type 'DLLDEL' instantiated as 'u' is not supported by this device.
prim:DLLDEL_CORE LIFCL-40 nextpnr: ERROR: Cell type 'DLLDEL_CORE' instantiated as 'u' is not supported by this device.
prim:DLLDEL_CORE LIFCL-17 nextpnr: ERROR: Cell type 'DLLDEL_CORE' instantiated as 'u' is not supported by this device.
prim:DLLDEL_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'DLLDEL_CORE' instantiated as 'u' is not supported by this device.
prim:DPHY LIFCL-40 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:DPHY LIFCL-17 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:DPHY LFD2NX-40 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:DPHY_CORE LIFCL-40 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:DPHY_CORE LIFCL-17 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:DPHY_CORE LFD2NX-40 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:DPSC512K LIFCL-40 refused: reads the output of a block without a model: R18C86 JERRDECB0_LRAM_CORE
prim:DPSC512K LIFCL-17 refused: reads the output of a block without a model: R11C0 JERRDECB1_LRAM_CORE
prim:DPSC512K LFD2NX-40 refused: reads the output of a block without a model: R40C86 JERRDECB0_LRAM_CORE
prim:DQSBUF LIFCL-40 nextpnr: ERROR: DQSBUF 'u' has DQSI driven by illegal cell 's_FD1P3IX_Q_9'.
prim:DQSBUF LIFCL-17 nextpnr: ERROR: Cell type 'DQSBUF_CORE' instantiated as 'u' is not supported by this device.
prim:DQSBUF LFD2NX-40 nextpnr: ERROR: DQSBUF 'u' has DQSI driven by illegal cell 's_FD1P3IX_Q_9'.
prim:DQSBUF_CORE LIFCL-40 nextpnr: ERROR: DQSBUF 'u' has DQSI driven by illegal cell 's_FD1P3IX_Q_9'.
prim:DQSBUF_CORE LIFCL-17 nextpnr: ERROR: Cell type 'DQSBUF_CORE' instantiated as 'u' is not supported by this device.
prim:DQSBUF_CORE LFD2NX-40 nextpnr: ERROR: DQSBUF 'u' has DQSI driven by illegal cell 's_FD1P3IX_Q_9'.
prim:EBR LIFCL-40 nextpnr: ERROR: Cell type 'EBR' instantiated as 'u' is not supported by this device.
prim:EBR LIFCL-17 nextpnr: ERROR: Cell type 'EBR' instantiated as 'u' is not supported by this device.
prim:EBR LFD2NX-40 nextpnr: ERROR: Cell type 'EBR' instantiated as 'u' is not supported by this device.
prim:EBR_CORE LIFCL-40 nextpnr: ERROR: Cell type 'EBR_CORE' instantiated as 'u' is not supported by this device.
prim:EBR_CORE LIFCL-17 nextpnr: ERROR: Cell type 'EBR_CORE' instantiated as 'u' is not supported by this device.
prim:EBR_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'EBR_CORE' instantiated as 'u' is not supported by this device.
prim:ECLKDIV LIFCL-40 refused: no model for ECLKDIV5C.GSR.DISABLED in CIB_R56C49:BMID_0_ECLK_1
prim:ECLKDIV LIFCL-17 refused: no model for ECLKDIV5B.GSR.DISABLED in CIB_R29C37:BMID_0_ECLK_1
prim:ECLKDIV LFD2NX-40 refused: no model for ECLKDIV3C.GSR.DISABLED in CIB_R56C50:BMID_1_ECLK_2
prim:ECLKDIV_CORE LIFCL-40 refused: no model for ECLKDIV5B.GSR.DISABLED in CIB_R56C49:BMID_0_ECLK_1
prim:ECLKDIV_CORE LIFCL-17 refused: no model for ECLKDIV5D.GSR.DISABLED in CIB_R29C37:BMID_0_ECLK_1
prim:ECLKDIV_CORE LFD2NX-40 refused: no model for ECLKDIV3C.GSR.DISABLED in CIB_R56C50:BMID_1_ECLK_2
prim:ECLKSYNC LIFCL-40 nextpnr: ERROR: Failed to route net 'o' from X48/Y55/JECLKOUT_ECLKSYNC_CORE_ECLKSYNC5_3 to X5/Y5/JM1_SLICEC using dedicated routing.
prim:ECLKSYNC LIFCL-17 nextpnr: ERROR: Failed to route net 'o' from X36/Y28/JECLKOUT_ECLKSYNC_CORE_ECLKSYNC5_3 to X34/Y27/JM1_SLICEB using dedicated routing.
prim:ECLKSYNC LFD2NX-40 nextpnr: ERROR: Failed to route net 'o' from X50/Y55/JECLKOUT_ECLKSYNC_CORE_ECLKSYNC3_1 to X66/Y49/JM1_SLICEC using dedicated routing.
prim:ECLKSYNC_CORE LIFCL-40 nextpnr: ERROR: Failed to route net 'o' from X48/Y55/JECLKOUT_ECLKSYNC_CORE_ECLKSYNC5_3 to X5/Y5/JM1_SLICEC using dedicated routing.
prim:ECLKSYNC_CORE LIFCL-17 nextpnr: ERROR: Failed to route net 'o' from X36/Y28/JECLKOUT_ECLKSYNC_CORE_ECLKSYNC5_3 to X34/Y27/JM1_SLICEB using dedicated routing.
prim:ECLKSYNC_CORE LFD2NX-40 nextpnr: ERROR: Failed to route net 'o' from X50/Y55/JECLKOUT_ECLKSYNC_CORE_ECLKSYNC3_1 to X66/Y49/JM1_SLICEC using dedicated routing.
prim:FBMUX LIFCL-40 nextpnr: ERROR: Cell type 'FBMUX' instantiated as 'u' is not supported by this device.
prim:FBMUX LIFCL-17 nextpnr: ERROR: Cell type 'FBMUX' instantiated as 'u' is not supported by this device.
prim:FBMUX LFD2NX-40 nextpnr: ERROR: Cell type 'FBMUX' instantiated as 'u' is not supported by this device.
prim:FBMUX_CORE LIFCL-40 nextpnr: ERROR: Cell type 'FBMUX_CORE' instantiated as 'u' is not supported by this device.
prim:FBMUX_CORE LIFCL-17 nextpnr: ERROR: Cell type 'FBMUX_CORE' instantiated as 'u' is not supported by this device.
prim:FBMUX_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'FBMUX_CORE' instantiated as 'u' is not supported by this device.
prim:FIFO16K LIFCL-40 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
prim:FIFO16K LIFCL-17 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
prim:FIFO16K LFD2NX-40 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
prim:FIFO16K_MODE LIFCL-40 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
prim:FIFO16K_MODE LIFCL-17 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
prim:FIFO16K_MODE LFD2NX-40 nextpnr: ERROR: Cell type 'FIFO16K_MODE' instantiated as 'u' is not supported by this device.
prim:GSR LIFCL-40 nextpnr: ERROR: Cell type 'GSR' instantiated as 'u' is not supported by this device.
prim:GSR LIFCL-17 nextpnr: ERROR: Cell type 'GSR' instantiated as 'u' is not supported by this device.
prim:GSR LFD2NX-40 nextpnr: ERROR: Cell type 'GSR' instantiated as 'u' is not supported by this device.
prim:GSR_CORE LIFCL-40 nextpnr: ERROR: Cell type 'GSR_CORE' instantiated as 'u' is not supported by this device.
prim:GSR_CORE LIFCL-17 nextpnr: ERROR: Cell type 'GSR_CORE' instantiated as 'u' is not supported by this device.
prim:GSR_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'GSR_CORE' instantiated as 'u' is not supported by this device.
prim:HSE LIFCL-40 nextpnr: ERROR: Cell type 'HSE' instantiated as 'u' is not supported by this device.
prim:HSE LIFCL-17 nextpnr: ERROR: Cell type 'HSE' instantiated as 'u' is not supported by this device.
prim:HSE LFD2NX-40 nextpnr: ERROR: Cell type 'HSE' instantiated as 'u' is not supported by this device.
prim:I2CFIFO LIFCL-40 nextpnr: ERROR: Cell type 'I2CFIFO' instantiated as 'u' is not supported by this device.
prim:I2CFIFO LIFCL-17 nextpnr: ERROR: Cell type 'I2CFIFO' instantiated as 'u' is not supported by this device.
prim:I2CFIFO LFD2NX-40 nextpnr: ERROR: Cell type 'I2CFIFO' instantiated as 'u' is not supported by this device.
prim:I2CFIFO_CORE LIFCL-40 nextpnr: ERROR: Cell type 'I2CFIFO_CORE' instantiated as 'u' is not supported by this device.
prim:I2CFIFO_CORE LIFCL-17 nextpnr: ERROR: Cell type 'I2CFIFO_CORE' instantiated as 'u' is not supported by this device.
prim:I2CFIFO_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'I2CFIFO_CORE' instantiated as 'u' is not supported by this device.
prim:IDDR71 LIFCL-40 nextpnr: ERROR: Cell type 'IDDR71' instantiated as 'u' is not supported by this device.
prim:IDDR71 LIFCL-17 nextpnr: ERROR: Cell type 'IDDR71' instantiated as 'u' is not supported by this device.
prim:IDDR71 LFD2NX-40 nextpnr: ERROR: Cell type 'IDDR71' instantiated as 'u' is not supported by this device.
prim:IDDRX1 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX1 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX1 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX2 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX2 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX2 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX2DQ LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX2DQ LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX2DQ LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX4 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX4 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX4 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX4DQ LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX4DQ LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX4DQ LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX5 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX5 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IDDRX5 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:IFD1P3BX LIFCL-40 nextpnr: ERROR: Cell type 'IFD1P3BX' instantiated as 'u' is not supported by this device.
prim:IFD1P3BX LIFCL-17 nextpnr: ERROR: Cell type 'IFD1P3BX' instantiated as 'u' is not supported by this device.
prim:IFD1P3BX LFD2NX-40 nextpnr: ERROR: Cell type 'IFD1P3BX' instantiated as 'u' is not supported by this device.
prim:IFD1P3DX LIFCL-40 nextpnr: ERROR: Cell type 'IFD1P3DX' instantiated as 'u' is not supported by this device.
prim:IFD1P3DX LIFCL-17 nextpnr: ERROR: Cell type 'IFD1P3DX' instantiated as 'u' is not supported by this device.
prim:IFD1P3DX LFD2NX-40 nextpnr: ERROR: Cell type 'IFD1P3DX' instantiated as 'u' is not supported by this device.
prim:IFD1P3IX LIFCL-40 nextpnr: ERROR: Cell type 'IFD1P3IX' instantiated as 'u' is not supported by this device.
prim:IFD1P3IX LIFCL-17 nextpnr: ERROR: Cell type 'IFD1P3IX' instantiated as 'u' is not supported by this device.
prim:IFD1P3IX LFD2NX-40 nextpnr: ERROR: Cell type 'IFD1P3IX' instantiated as 'u' is not supported by this device.
prim:IFD1P3JX LIFCL-40 nextpnr: ERROR: Cell type 'IFD1P3JX' instantiated as 'u' is not supported by this device.
prim:IFD1P3JX LIFCL-17 nextpnr: ERROR: Cell type 'IFD1P3JX' instantiated as 'u' is not supported by this device.
prim:IFD1P3JX LFD2NX-40 nextpnr: ERROR: Cell type 'IFD1P3JX' instantiated as 'u' is not supported by this device.
prim:JTAG LIFCL-40 nextpnr: ERROR: Cell type 'JTAG' instantiated as 'u' is not supported by this device.
prim:JTAG LIFCL-17 nextpnr: ERROR: Cell type 'JTAG' instantiated as 'u' is not supported by this device.
prim:JTAG LFD2NX-40 nextpnr: ERROR: Cell type 'JTAG' instantiated as 'u' is not supported by this device.
prim:LRAM LIFCL-40 nextpnr: ERROR: Cell type 'LRAM' instantiated as 'u' is not supported by this device.
prim:LRAM LIFCL-17 nextpnr: ERROR: Cell type 'LRAM' instantiated as 'u' is not supported by this device.
prim:LRAM LFD2NX-40 nextpnr: ERROR: Cell type 'LRAM' instantiated as 'u' is not supported by this device.
prim:LRAM_CORE LIFCL-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:LRAM_CORE LIFCL-17 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:LRAM_CORE LFD2NX-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:M18X36 LIFCL-40 nextpnr: ERROR: Cell type 'M18X36' instantiated as 'u' is not supported by this device.
prim:M18X36 LIFCL-17 nextpnr: ERROR: Cell type 'M18X36' instantiated as 'u' is not supported by this device.
prim:M18X36 LFD2NX-40 nextpnr: ERROR: Cell type 'M18X36' instantiated as 'u' is not supported by this device.
prim:MIPI LIFCL-40 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:MIPI LIFCL-17 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:MIPI LFD2NX-40 nextpnr: ERROR: Top level pin 'pad_io' has multiple input buffers
prim:MULT18 LIFCL-40 nextpnr: ERROR: Cell type 'MULT18' instantiated as 'u' is not supported by this device.
prim:MULT18 LIFCL-17 nextpnr: ERROR: Cell type 'MULT18' instantiated as 'u' is not supported by this device.
prim:MULT18 LFD2NX-40 nextpnr: ERROR: Cell type 'MULT18' instantiated as 'u' is not supported by this device.
prim:MULT18X36_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[80]', from X5/Y18/JQ1_SLICEC to X5/Y19/JSGNED18H_MULT18X36_CORE_MULT18X36_0.
prim:MULT18X36_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[80]', from X17/Y20/JQ1_SLICEB to X17/Y19/JSGNED18H_MULT18X36_CORE_MULT18X36_0.
prim:MULT18X36_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[80]', from X81/Y40/JQ1_SLICEC to X81/Y37/JSGNED18H_MULT18X36_CORE_MULT18X36_1.
prim:MULT18_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[25]', from X2/Y18/JQ0_SLICED to X3/Y19/JARL7_MULT18_CORE_MULT18_0.
prim:MULT18_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[10]', from X17/Y18/JQ0_SLICED to X16/Y19/JARH4_MULT18_CORE_MULT18_1.
prim:MULT18_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[41]', from X78/Y18/JQ1_SLICEB to X79/Y19/JBRL0_MULT18_CORE_MULT18_2.
prim:MULT36 LIFCL-40 nextpnr: ERROR: Cell type 'MULT36' instantiated as 'u' is not supported by this device.
prim:MULT36 LIFCL-17 nextpnr: ERROR: Cell type 'MULT36' instantiated as 'u' is not supported by this device.
prim:MULT36 LFD2NX-40 nextpnr: ERROR: Cell type 'MULT36' instantiated as 'u' is not supported by this device.
prim:MULT36_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[79]', from X7/Y18/JQ0_SLICEB to X9/Y19/JPL7266_MULT36_CORE_MULT36.
prim:MULT36_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[117]', from X19/Y18/JQ0_SLICEA to X21/Y19/JPL7228_MULT36_CORE_MULT36.
prim:MULT36_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[112]', from X82/Y34/JQ1_SLICEA to X81/Y37/JPL7233_MULT36_CORE_MULT36.
prim:MULT9 LIFCL-40 nextpnr: ERROR: Cell type 'MULT9' instantiated as 'u' is not supported by this device.
prim:MULT9 LIFCL-17 nextpnr: ERROR: Cell type 'MULT9' instantiated as 'u' is not supported by this device.
prim:MULT9 LFD2NX-40 nextpnr: ERROR: Cell type 'MULT9' instantiated as 'u' is not supported by this device.
prim:MULT9_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[39]', from X4/Y20/JQ0_SLICED to X3/Y19/JBRSIGNED_MULT9_CORE_MULT9_H0.
prim:MULT9_CORE LIFCL-17 nextpnr: ERROR: No wire found for port BOSIGNED on source cell u.
prim:MULT9_CORE LFD2NX-40 nextpnr: ERROR: No wire found for port BOSIGNED on source cell u.
prim:MULTADDSUB18X18WIDE LIFCL-40 nextpnr: ERROR: Cell type 'MULTADDSUB18X18WIDE' instantiated as 'u' is not supported by this device.
prim:MULTADDSUB18X18WIDE LIFCL-17 nextpnr: ERROR: Cell type 'MULTADDSUB18X18WIDE' instantiated as 'u' is not supported by this device.
prim:MULTADDSUB18X18WIDE LFD2NX-40 nextpnr: ERROR: Cell type 'MULTADDSUB18X18WIDE' instantiated as 'u' is not supported by this device.
prim:MULTADDSUB36X36 LIFCL-40 refused: DSP R20C2: ACC54_0.ACCUMODE is MODE2: only MODE7 (MULTADDSUB18X18) and MODE4 (MULTADDSUB9X9WIDE) are modelled
prim:MULTADDSUB36X36 LIFCL-17 refused: DSP R20C14: ACC54_0.ACCUMODE is MODE2: only MODE7 (MULTADDSUB18X18) and MODE4 (MULTADDSUB9X9WIDE) are modelled
prim:MULTADDSUB36X36 LFD2NX-40 refused: DSP R38C74 ACC54_1: ACC108CASCADE is CASCADE2ACCU54TOFORMACCU108: not modelled (only BYPASSCASCADE, as nextpnr writes it for what Yosys maps)
prim:ODDR71 LIFCL-40 nextpnr: ERROR: Cell type 'ODDR71' instantiated as 'u' is not supported by this device.
prim:ODDR71 LIFCL-17 nextpnr: ERROR: Cell type 'ODDR71' instantiated as 'u' is not supported by this device.
prim:ODDR71 LFD2NX-40 nextpnr: ERROR: Cell type 'ODDR71' instantiated as 'u' is not supported by this device.
prim:ODDRX1 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX1 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX1 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2DQ LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2DQ LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2DQ LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2DQS LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2DQS LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX2DQS LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4DQ LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4DQ LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4DQ LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4DQS LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4DQS LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX4DQS LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX5 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX5 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:ODDRX5 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:OFD1P3BX LIFCL-40 nextpnr: ERROR: Cell type 'OFD1P3BX' instantiated as 'u' is not supported by this device.
prim:OFD1P3BX LIFCL-17 nextpnr: ERROR: Cell type 'OFD1P3BX' instantiated as 'u' is not supported by this device.
prim:OFD1P3BX LFD2NX-40 nextpnr: ERROR: Cell type 'OFD1P3BX' instantiated as 'u' is not supported by this device.
prim:OFD1P3DX LIFCL-40 nextpnr: ERROR: Cell type 'OFD1P3DX' instantiated as 'u' is not supported by this device.
prim:OFD1P3DX LIFCL-17 nextpnr: ERROR: Cell type 'OFD1P3DX' instantiated as 'u' is not supported by this device.
prim:OFD1P3DX LFD2NX-40 nextpnr: ERROR: Cell type 'OFD1P3DX' instantiated as 'u' is not supported by this device.
prim:OFD1P3IX LIFCL-40 nextpnr: ERROR: Cell type 'OFD1P3IX' instantiated as 'u' is not supported by this device.
prim:OFD1P3IX LIFCL-17 nextpnr: ERROR: Cell type 'OFD1P3IX' instantiated as 'u' is not supported by this device.
prim:OFD1P3IX LFD2NX-40 nextpnr: ERROR: Cell type 'OFD1P3IX' instantiated as 'u' is not supported by this device.
prim:OFD1P3JX LIFCL-40 nextpnr: ERROR: Cell type 'OFD1P3JX' instantiated as 'u' is not supported by this device.
prim:OFD1P3JX LIFCL-17 nextpnr: ERROR: Cell type 'OFD1P3JX' instantiated as 'u' is not supported by this device.
prim:OFD1P3JX LFD2NX-40 nextpnr: ERROR: Cell type 'OFD1P3JX' instantiated as 'u' is not supported by this device.
prim:OSC LIFCL-40 nextpnr: ERROR: Cell type 'OSC' instantiated as 'u' is not supported by this device.
prim:OSC LIFCL-17 nextpnr: ERROR: Cell type 'OSC' instantiated as 'u' is not supported by this device.
prim:OSC LFD2NX-40 nextpnr: ERROR: Cell type 'OSC' instantiated as 'u' is not supported by this device.
prim:OSCA LIFCL-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[2]', from X77/Y1/JHFCLKCFG_OSC_CORE to X77/Y2/JC0_SLICEA.
prim:OSCA LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[2]', from X71/Y1/JHFCLKCFG_OSC_CORE to X71/Y2/JC0_SLICEA.
prim:OSCA LFD2NX-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[2]', from X77/Y1/JHFCLKCFG_OSC_CORE to X77/Y2/JC0_SLICEA.
prim:OSC_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[2]', from X77/Y1/JHFCLKCFG_OSC_CORE to X77/Y2/JC0_SLICEA.
prim:OSC_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[3]', from X71/Y1/JHFSDCOUT_OSC_CORE to X71/Y2/JD0_SLICEA.
prim:OSC_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[3]', from X77/Y1/JHFSDCOUT_OSC_CORE to X77/Y4/JD0_SLICEA.
prim:OSHX2 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:OSHX2 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:OSHX2 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:OSHX4 LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:OSHX4 LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:OSHX4 LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:PCIE LIFCL-40 nextpnr: ERROR: Cell type 'PCIE' instantiated as 'u' is not supported by this device.
prim:PCIE LIFCL-17 nextpnr: ERROR: Cell type 'PCIE' instantiated as 'u' is not supported by this device.
prim:PCIE LFD2NX-40 nextpnr: ERROR: Cell type 'PCIE' instantiated as 'u' is not supported by this device.
prim:PCIE_CORE LIFCL-40 nextpnr: ERROR: Cell type 'PCIE_CORE' instantiated as 'u' is not supported by this device.
prim:PCIE_CORE LIFCL-17 nextpnr: ERROR: Cell type 'PCIE_CORE' instantiated as 'u' is not supported by this device.
prim:PCIE_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'PCIE_CORE' instantiated as 'u' is not supported by this device.
prim:PCLKDIV LIFCL-40 nextpnr: ERROR: Cell type 'PCLKDIV' instantiated as 'u' is not supported by this device.
prim:PCLKDIV LIFCL-17 nextpnr: ERROR: Cell type 'PCLKDIV' instantiated as 'u' is not supported by this device.
prim:PCLKDIV LFD2NX-40 nextpnr: ERROR: Cell type 'PCLKDIV' instantiated as 'u' is not supported by this device.
prim:PCLKDIVSP LIFCL-40 nextpnr: ERROR: Cell type 'PCLKDIVSP' instantiated as 'u' is not supported by this device.
prim:PCLKDIVSP LIFCL-17 nextpnr: ERROR: Cell type 'PCLKDIVSP' instantiated as 'u' is not supported by this device.
prim:PCLKDIVSP LFD2NX-40 nextpnr: ERROR: Cell type 'PCLKDIVSP' instantiated as 'u' is not supported by this device.
prim:PDP16K LIFCL-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDP16K LIFCL-17 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDP16K LFD2NX-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDP16K_MODE LIFCL-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDP16K_MODE LIFCL-17 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDP16K_MODE LFD2NX-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC16K LIFCL-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC16K LIFCL-17 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC16K LFD2NX-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC16K_MODE LIFCL-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC16K_MODE LIFCL-17 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC16K_MODE LFD2NX-40 nextpnr: Info: 	     CONFIG_HSE_CORE:       0/      1     0%
prim:PDPSC512K LIFCL-40 refused: LRAM R18C86 LRAM0: ECC_BYTE_SEL is ECC_EN: not modelled (only BYTE_EN, as nextpnr writes it for what Yosys maps)
prim:PDPSC512K LIFCL-17 refused: LRAM R2C0 LRAM2: ECC_BYTE_SEL is ECC_EN: not modelled (only BYTE_EN, as nextpnr writes it for what Yosys maps)
prim:PDPSC512K LFD2NX-40 refused: LRAM R40C86 LRAM1: ECC_BYTE_SEL is ECC_EN: not modelled (only BYTE_EN, as nextpnr writes it for what Yosys maps)
prim:PLL LIFCL-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[3]', from X1/Y1/JINTFBK3_PLL_CORE_PLL_LMMI to X2/Y2/JB0_SLICEB.
prim:PLL LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[0]', from X1/Y28/JINTFBK0_PLL_CORE_PLL_LMMI to X2/Y27/JA1_SLICEA.
prim:PLL LFD2NX-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[5]', from X86/Y53/JINTFBK5_PLL_CORE_PLL_LMMI to X85/Y53/JD0_SLICED.
prim:PLL_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[6]', from X2/Y4/JQ0_SLICEC to X1/Y1/JENEXT_PLL_CORE_PLL_LMMI.
prim:PLL_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 's[15]', from X37/Y11/JQ0_SLICEC to X37/Y10/JCLKI_DCC_DCC1.
prim:PLL_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[37]', from X85/Y51/JQ1_SLICEA to X86/Y53/JZRSEL3_PLL_CORE_PLL_LMMI.
prim:PREADD9 LIFCL-40 nextpnr: ERROR: Cell type 'PREADD9' instantiated as 'u' is not supported by this device.
prim:PREADD9 LIFCL-17 nextpnr: ERROR: Cell type 'PREADD9' instantiated as 'u' is not supported by this device.
prim:PREADD9 LFD2NX-40 nextpnr: ERROR: Cell type 'PREADD9' instantiated as 'u' is not supported by this device.
prim:PREADD9_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[21]', from X3/Y19/JBR8_PREADD9_CORE_PREADD9_H0 to X3/Y20/JD0_SLICEC.
prim:PREADD9_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[22]', from X16/Y19/JBR7_PREADD9_CORE_PREADD9_L1 to X16/Y20/JC1_SLICEB.
prim:PREADD9_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[21]', from X80/Y19/JBR8_PREADD9_CORE_PREADD9_L3 to X80/Y20/JD1_SLICED.
prim:PUR LIFCL-40 nextpnr: ERROR: Cell type 'PUR' instantiated as 'u' is not supported by this device.
prim:PUR LIFCL-17 nextpnr: ERROR: Cell type 'PUR' instantiated as 'u' is not supported by this device.
prim:PUR LFD2NX-40 nextpnr: ERROR: Cell type 'PUR' instantiated as 'u' is not supported by this device.
prim:REFMUX LIFCL-40 nextpnr: ERROR: Cell type 'REFMUX' instantiated as 'u' is not supported by this device.
prim:REFMUX LIFCL-17 nextpnr: ERROR: Cell type 'REFMUX' instantiated as 'u' is not supported by this device.
prim:REFMUX LFD2NX-40 nextpnr: ERROR: Cell type 'REFMUX' instantiated as 'u' is not supported by this device.
prim:REFMUX_CORE LIFCL-40 nextpnr: ERROR: Cell type 'REFMUX_CORE' instantiated as 'u' is not supported by this device.
prim:REFMUX_CORE LIFCL-17 nextpnr: ERROR: Cell type 'REFMUX_CORE' instantiated as 'u' is not supported by this device.
prim:REFMUX_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'REFMUX_CORE' instantiated as 'u' is not supported by this device.
prim:REG18 LIFCL-40 nextpnr: ERROR: Cell type 'REG18' instantiated as 'u' is not supported by this device.
prim:REG18 LIFCL-17 nextpnr: ERROR: Cell type 'REG18' instantiated as 'u' is not supported by this device.
prim:REG18 LFD2NX-40 nextpnr: ERROR: Cell type 'REG18' instantiated as 'u' is not supported by this device.
prim:REG18_CORE LIFCL-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[11]', from X5/Y18/JQ1_SLICEC to X5/Y19/JPM6_REG18_CORE_REG18_L0_0.
prim:REG18_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 1.0 of net 's[1]', from X22/Y20/JQ0_SLICED to X21/Y19/JPM16_REG18_CORE_REG18_H1_0.
prim:REG18_CORE LFD2NX-40 nextpnr: ERROR: Failed to route arc 1.0 of net 's[0]', from X82/Y36/JQ0_SLICEB to X81/Y37/JPM17_REG18_CORE_REG18_H0_1.
prim:SEDC LIFCL-40 nextpnr: ERROR: Cell type 'SEDC' instantiated as 'u' is not supported by this device.
prim:SEDC LIFCL-17 nextpnr: ERROR: Cell type 'SEDC' instantiated as 'u' is not supported by this device.
prim:SEDC LFD2NX-40 nextpnr: ERROR: Cell type 'SEDC' instantiated as 'u' is not supported by this device.
prim:SEIO18 LIFCL-40 nextpnr: ERROR: Bel 'X0/Y6/PIOA' of type 'SEIO33_CORE' does not match cell 'u' of type 'SEIO18_CORE'
prim:SEIO18 LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[2]', from X22/Y29/JINADC_SEIO18_CORE_IOB to X22/Y27/JD0_SLICEA.
prim:SEIO18 LFD2NX-40 nextpnr: ERROR: Bel 'X87/Y46/PIOB' of type 'SEIO33_CORE' does not match cell 'u' of type 'SEIO18_CORE'
prim:SEIO18_CORE LIFCL-40 nextpnr: ERROR: Bel 'X0/Y6/PIOA' of type 'SEIO33_CORE' does not match cell 'u' of type 'SEIO18_CORE'
prim:SEIO18_CORE LIFCL-17 nextpnr: ERROR: Failed to route arc 0.0 of net 'o[2]', from X22/Y29/JINADC_SEIO18_CORE_IOB to X22/Y27/JD0_SLICEA.
prim:SEIO18_CORE LFD2NX-40 nextpnr: ERROR: Bel 'X87/Y46/PIOB' of type 'SEIO33_CORE' does not match cell 'u' of type 'SEIO18_CORE'
prim:SEIO33 LIFCL-17 nextpnr: ERROR: Bel 'X22/Y29/PIOB' of type 'SEIO18_CORE' does not match cell 'u' of type 'SEIO33_CORE'
prim:SEIO33_CORE LIFCL-17 nextpnr: ERROR: Bel 'X22/Y29/PIOB' of type 'SEIO18_CORE' does not match cell 'u' of type 'SEIO33_CORE'
prim:SGMIICDR LIFCL-40 nextpnr: ERROR: Cell type 'SGMIICDR' instantiated as 'u' is not supported by this device.
prim:SGMIICDR LIFCL-17 nextpnr: ERROR: Cell type 'SGMIICDR' instantiated as 'u' is not supported by this device.
prim:SGMIICDR LFD2NX-40 nextpnr: ERROR: Cell type 'SGMIICDR' instantiated as 'u' is not supported by this device.
prim:SGMIICDR_CORE LIFCL-40 nextpnr: ERROR: Cell type 'SGMIICDR_CORE' instantiated as 'u' is not supported by this device.
prim:SGMIICDR_CORE LIFCL-17 nextpnr: ERROR: Cell type 'SGMIICDR_CORE' instantiated as 'u' is not supported by this device.
prim:SGMIICDR_CORE LFD2NX-40 nextpnr: ERROR: Cell type 'SGMIICDR_CORE' instantiated as 'u' is not supported by this device.
prim:SP16K LIFCL-40 refused: EBR CIB_R11C3:EBR_1: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
prim:SP16K LIFCL-17 refused: EBR CIB_R11C23:EBR_9: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
prim:SP16K LFD2NX-40 refused: EBR CIB_R47C84:EBR_9: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
prim:SP16K_MODE LIFCL-40 refused: EBR CIB_R11C3:EBR_1: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
prim:SP16K_MODE LIFCL-17 refused: EBR CIB_R11C11:EBR_9: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
prim:SP16K_MODE LFD2NX-40 refused: EBR CIB_R47C84:EBR_9: its mode cannot be told (['DP16K_MODE', 'PDP16K_MODE']): not modelled
prim:SP512K LIFCL-40 refused: LRAM R18C86 LRAM0: ECC_BYTE_SEL is ECC_EN: not modelled (only BYTE_EN, as nextpnr writes it for what Yosys maps)
prim:SP512K LIFCL-17 refused: LRAM R11C0 LRAM3: ECC_BYTE_SEL is ECC_EN: not modelled (only BYTE_EN, as nextpnr writes it for what Yosys maps)
prim:SP512K LFD2NX-40 refused: LRAM R40C86 LRAM1: ECC_BYTE_SEL is ECC_EN: not modelled (only BYTE_EN, as nextpnr writes it for what Yosys maps)
prim:TSALLA LIFCL-40 nextpnr: ERROR: Cell type 'TSALLA' instantiated as 'u' is not supported by this device.
prim:TSALLA LIFCL-17 nextpnr: ERROR: Cell type 'TSALLA' instantiated as 'u' is not supported by this device.
prim:TSALLA LFD2NX-40 nextpnr: ERROR: Cell type 'TSALLA' instantiated as 'u' is not supported by this device.
prim:TSHX2DQ LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX2DQ LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX2DQ LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX2DQS LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX2DQS LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX2DQS LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX4DQ LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX4DQ LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX4DQ LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX4DQS LIFCL-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX4DQS LIFCL-17 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:TSHX4DQS LFD2NX-40 nextpnr: ERROR: Failed to find associated IOB for IOLOGIC u
prim:WDT LIFCL-40 nextpnr: ERROR: Cell type 'WDT' instantiated as 'u' is not supported by this device.
prim:WDT LIFCL-17 nextpnr: ERROR: Cell type 'WDT' instantiated as 'u' is not supported by this device.
prim:WDT LFD2NX-40 nextpnr: ERROR: Cell type 'WDT' instantiated as 'u' is not supported by this device.
```

## IO standards per bank

The largest package of each die. One pad in each bank, a pad with a second function where the bank has no plain one (banks 3 and 5, and on LFD2NX-40 banks 1, 2, 6, 7). Helper pads are LVCMOS33 in another 3.3 V bank. `nextpnr` here is its refusal of the standard in that kind of bank, `pack` that prjoxide has no bits for that setting. The `tri` and `out` rows of a differential standard only show that the settings are accepted.

### LFD2NX-40
| standard | dir | bank 0 | bank 1 | bank 2 | bank 3 | bank 4 | bank 5 | bank 6 | bank 7 |
|---|---|---|---|---|---|---|---|---|---|
| HSTL15D_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15D_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15D_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12 | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12 | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12 | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12D | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12D | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12D | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS10 | out | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS10 | tri | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS10H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10R | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10R | out | nextpnr | nextpnr | nextpnr | pack | pack | pack | nextpnr | nextpnr |
| LVCMOS10R | tri | nextpnr | nextpnr | nextpnr | pack | pack | pack | nextpnr | nextpnr |
| LVCMOS12 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS12 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS12 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS12H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS12H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS12H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS15 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS15 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS15 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS15H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS15H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS15H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS18 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS18 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS18 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS18H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS18H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS18H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS25 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25D | in | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS25D | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25D | tri | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS33 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33D | in | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS33D | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33D | tri | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVDS | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVDS | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVDS | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVDSE | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| LVDSE | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| LVDSE | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| MIPI_DPHY | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| MIPI_DPHY | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| MIPI_DPHY_LP | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY_LP | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY_LP | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SLVS | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SLVS | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SLVS | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SUBLVDS | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDS | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDS | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |

### LIFCL-17
| standard | dir | bank 0 | bank 1 | bank 3 | bank 4 | bank 5 |
|---|---|---|---|---|---|---|
| HSTL15D_I | in | nextpnr | nextpnr | ok | ok | ok |
| HSTL15D_I | out | nextpnr | nextpnr | ok | ok | ok |
| HSTL15D_I | tri | nextpnr | nextpnr | ok | ok | ok |
| HSTL15_I | in | nextpnr | nextpnr | ok | ok | ok |
| HSTL15_I | out | nextpnr | nextpnr | ok | ok | ok |
| HSTL15_I | tri | nextpnr | nextpnr | ok | ok | ok |
| HSUL12 | in | nextpnr | nextpnr | ok | ok | ok |
| HSUL12 | out | nextpnr | nextpnr | ok | ok | ok |
| HSUL12 | tri | nextpnr | nextpnr | ok | ok | ok |
| HSUL12D | in | nextpnr | nextpnr | ok | ok | ok |
| HSUL12D | out | nextpnr | nextpnr | ok | ok | ok |
| HSUL12D | tri | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS10 | in | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS10 | out | pack | pack | nextpnr | nextpnr | nextpnr |
| LVCMOS10 | tri | pack | pack | nextpnr | nextpnr | nextpnr |
| LVCMOS10H | in | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS10H | out | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS10H | tri | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS10R | in | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS10R | out | nextpnr | nextpnr | pack | pack | pack |
| LVCMOS10R | tri | nextpnr | nextpnr | pack | pack | pack |
| LVCMOS12 | in | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS12 | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS12 | tri | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS12H | in | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS12H | out | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS12H | tri | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS15 | in | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS15 | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS15 | tri | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS15H | in | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS15H | out | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS15H | tri | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS18 | in | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS18 | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS18 | tri | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS18H | in | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS18H | out | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS18H | tri | nextpnr | nextpnr | ok | ok | ok |
| LVCMOS25 | in | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS25 | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS25 | tri | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS25D | in | pack | pack | nextpnr | nextpnr | nextpnr |
| LVCMOS25D | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS25D | tri | pack | pack | nextpnr | nextpnr | nextpnr |
| LVCMOS33 | in | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS33 | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS33 | tri | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS33D | in | pack | pack | nextpnr | nextpnr | nextpnr |
| LVCMOS33D | out | ok | ok | nextpnr | nextpnr | nextpnr |
| LVCMOS33D | tri | pack | pack | nextpnr | nextpnr | nextpnr |
| LVDS | in | nextpnr | nextpnr | ok | ok | ok |
| LVDS | out | nextpnr | nextpnr | ok | ok | ok |
| LVDS | tri | nextpnr | nextpnr | ok | ok | ok |
| LVDSE | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| LVDSE | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| LVDSE | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY | in | nextpnr | nextpnr | ok | ok | ok |
| MIPI_DPHY | out | nextpnr | nextpnr | ok | ok | ok |
| MIPI_DPHY | tri | nextpnr | nextpnr | ok | ok | ok |
| MIPI_DPHY_LP | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY_LP | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY_LP | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SLVS | in | nextpnr | nextpnr | ok | ok | ok |
| SLVS | out | nextpnr | nextpnr | ok | ok | ok |
| SLVS | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL135D_I | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL135D_I | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL135D_I | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL135D_II | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL135D_II | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL135D_II | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL135_I | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL135_I | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL135_I | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL135_II | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL135_II | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL135_II | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL15D_I | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL15D_I | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL15D_I | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL15D_II | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL15D_II | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL15D_II | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL15_I | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL15_I | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL15_I | tri | nextpnr | nextpnr | ok | ok | ok |
| SSTL15_II | in | nextpnr | nextpnr | ok | ok | ok |
| SSTL15_II | out | nextpnr | nextpnr | ok | ok | ok |
| SSTL15_II | tri | nextpnr | nextpnr | ok | ok | ok |
| SUBLVDS | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDS | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDS | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |

### LIFCL-40
| standard | dir | bank 0 | bank 1 | bank 2 | bank 3 | bank 4 | bank 5 | bank 6 | bank 7 |
|---|---|---|---|---|---|---|---|---|---|
| HSTL15D_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15D_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15D_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSTL15_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12 | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12 | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12 | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12D | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12D | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| HSUL12D | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS10 | out | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS10 | tri | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS10H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10R | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS10R | out | nextpnr | nextpnr | nextpnr | pack | pack | pack | nextpnr | nextpnr |
| LVCMOS10R | tri | nextpnr | nextpnr | nextpnr | pack | pack | pack | nextpnr | nextpnr |
| LVCMOS12 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS12 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS12 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS12H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS12H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS12H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS15 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS15 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS15 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS15H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS15H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS15H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS18 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS18 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS18 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS18H | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS18H | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS18H | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVCMOS25 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25D | in | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS25D | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS25D | tri | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS33 | in | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33 | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33 | tri | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33D | in | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVCMOS33D | out | ok | ok | ok | nextpnr | nextpnr | nextpnr | ok | ok |
| LVCMOS33D | tri | pack | pack | pack | nextpnr | nextpnr | nextpnr | pack | pack |
| LVDS | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVDS | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVDS | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| LVDSE | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| LVDSE | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| LVDSE | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| MIPI_DPHY | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| MIPI_DPHY | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| MIPI_DPHY_LP | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY_LP | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| MIPI_DPHY_LP | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SLVS | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SLVS | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SLVS | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135D_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL135_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15D_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_I | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_I | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_I | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_II | in | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_II | out | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SSTL15_II | tri | nextpnr | nextpnr | nextpnr | ok | ok | ok | nextpnr | nextpnr |
| SUBLVDS | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDS | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDS | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | in | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | out | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |
| SUBLVDSE | tri | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr |

Errors seen (names replaced by '...'):
```
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin C4 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin D4 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin D7 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin E15 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin E18 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin F16 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin G11 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin G14 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin H6 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin K5 in a wide-range bank.
ERROR: HSTL15D_I IO '...' requires a high-performance bank but is placed on pin W19 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin C4 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin D4 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin D7 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin E15 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin E18 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin F16 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin G11 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin G14 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin H6 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin K5 in a wide-range bank.
ERROR: HSTL15_I IO '...' requires a high-performance bank but is placed on pin W19 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin C4 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin D4 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin D7 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin E15 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin E18 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin F16 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin G11 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin G14 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin H6 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin K5 in a wide-range bank.
ERROR: HSUL12 IO '...' requires a high-performance bank but is placed on pin W19 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin C4 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin D4 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin D7 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin E15 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin E18 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin F16 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin G11 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin G14 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin H6 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin K5 in a wide-range bank.
ERROR: HSUL12D IO '...' requires a high-performance bank but is placed on pin W19 in a wide-range bank.
ERROR: IO '...' has an unsupported IO type '...'
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin L4 in a high-performance bank.
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin P3 in a high-performance bank.
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin R11 in a high-performance bank.
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin T3 in a high-performance bank.
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin U1 in a high-performance bank.
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin V6 in a high-performance bank.
ERROR: LVCMOS10 IO '...' requires a wide-range bank but is placed on pin W11 in a high-performance bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin C4 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin D4 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin D7 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin E15 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin E18 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin F16 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin G11 in a wide-range bank.
ERROR: LVCMOS10H IO '...' requires a high-performance bank but is placed on pin G14 in a wide-range bank.
```
