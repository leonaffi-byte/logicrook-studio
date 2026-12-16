| probe | 256HC | 640HC | 1200HC | 2000HC | 4000HC | 7000HC | 3-1300E | 3-2100E | 3-4300C | 3-6900C | 3-9400C | 3D-4300HC | 3D-9400HC | what |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| lut_ff_carry | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | LUT4, TRELLIS_FF, CCU2D |
| widelut | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | LUT6 from PFUMX, L6MUX21 (attribute: synth -widelut) |
| ff_set_async | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | async set, clock enable |
| ff_neg_sync | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | falling edge, sync reset |
| latch | yosys | yosys | yosys | yosys | yosys | yosys | yosys | yosys | yosys | yosys | yosys | yosys | yosys | transparent latch |
| lutram | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | distributed RAM inferred (16x4) |
| bram_x9 | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | EBR inferred, DP8KC x9 |
| bram_x18 | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | EBR inferred, PDPW8KC x18 |
| bram_x4 | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | EBR inferred x4 |
| bram_x2 | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | EBR inferred x2 |
| bram_x1 | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | EBR inferred x1 |
| SP8KC | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | primitive |
| FIFO8KB | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | hard FIFO |
| EHXPLLJ | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | PLL |
| OSC | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | internal oscillator (OSCH; XO3D OSCJ) |
| GSR | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | global set/reset |
| SGSR | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | synchronous GSR |
| START | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | startup clock |
| TSALL | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | tristate all |
| DCCA | nextpnr | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | clock enable buffer |
| DCMA | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | clock mux |
| ECLKSYNCA | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | edge clock sync + divider |
| ECLKBRIDGECS | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | edge clock bridge |
| CLKDIVC | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | clock divider |
| EFB | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | hard I2C, SPI, timer, UFM (user flash) on Wishbone |
| PCNTR | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | power controller |
| SEDFA | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | soft error detect |
| JTAGF | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | user JTAG access |
| IFS1P3DX | nextpnr | nextpnr | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | input register in the IO cell |
| OFS1P3DX | nextpnr | nextpnr | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | ok* | output register in the IO cell |
| IDDRXE | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | DDR input |
| ODDRXE | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | DDR output |
| IDDRX2E | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | gearing x2 |
| DELAYE | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | input delay |
| DQSDLLC | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | nextpnr | DQS DLL |
| tristate | ok | nextpnr | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | ok | tristate pad (BB) with feedback |

First error per probe:

- lut_ff_carry [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- widelut [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- ff_set_async [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- ff_neg_sync [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- latch [yosys, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: Latch inferred for signal `\top.\q' from process `\top.$proc$t.v:2$1': $auto$proc_dlatch.cc:559:proc_dlatch$217
- lutram [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- bram_x9 [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- bram_x18 [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- bram_x4 [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- bram_x2 [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- bram_x1 [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- SP8KC [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'SP8KC' is unsupported (instantiated as 'u')
- FIFO8KB [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'FIFO8KB' is unsupported (instantiated as 'u')
- EHXPLLJ [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'o$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- OSC [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'o$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- GSR [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- SGSR [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- START [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'START' is unsupported (instantiated as 'u')
- TSALL [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'TSALL' is unsupported (instantiated as 'u')
- DCCA [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'u', no BELs remaining to implement cell type 'DCCA'
- DCMA [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'DCMA' is unsupported (instantiated as 'u')
- ECLKSYNCA [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: Assertion failure: bad clkdiv port (/root/par/machxo-nexus/nextpnr/machxo2/arch.cc:791)
- ECLKBRIDGECS [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: Assertion failure: bad clkdiv port (/root/par/machxo-nexus/nextpnr/machxo2/arch.cc:791)
- CLKDIVC [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: Assertion failure: bad clkdiv port (/root/par/machxo-nexus/nextpnr/machxo2/arch.cc:791)
- EFB [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'EFB' is unsupported (instantiated as 'u')
- PCNTR [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'PCNTR' is unsupported (instantiated as 'u')
- SEDFA [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'u', no BELs remaining to implement cell type 'SEDFA'
- SEDFA [nextpnr, 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: Assertion failure: unsupported cell type (/root/par/machxo-nexus/nextpnr/machxo2/bitstream.cc:769)
- JTAGF [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'u', no BELs remaining to implement cell type 'JTAGF'
- JTAGF [nextpnr, 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: Routing design failed.
- IFS1P3DX [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- IFS1P3DX [ok*, 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: builds, but IOLOGIC[A-D]?\. is not in the configuration
- OFS1P3DX [nextpnr, 256HC 640HC]: ERROR: Unable to place cell 'clk$TRELLIS_IO_IN$glb_clk$drv_DCCA', no BELs remaining to implement cell type 'DCCA'
- OFS1P3DX [ok*, 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: builds, but IOLOGIC[A-D]?\. is not in the configuration
- IDDRXE [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'IDDRXE' is unsupported (instantiated as 'r')
- ODDRXE [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'ODDRXE' is unsupported (instantiated as 'r')
- IDDRX2E [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'IDDRX2E' is unsupported (instantiated as 'r')
- DELAYE [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'DELAYE' is unsupported (instantiated as 'r')
- DQSDLLC [nextpnr, 256HC 640HC 1200HC 2000HC 4000HC 7000HC 3-1300E 3-2100E 3-4300C 3-6900C 3-9400C 3D-4300HC 3D-9400HC]: ERROR: cell type 'DQSDLLC' is unsupported (instantiated as 'r')
- tristate [nextpnr, 640HC]: ERROR: Routing design failed.

IO standards and attributes: chip sides (T B L R) where it reaches the configuration and packs, input / output; - nowhere.

| setting | 1200HC | 2000HC | 7000HC | 3-4300C | 3-9400C | 3D-9400HC |
|---|---|---|---|---|---|---|
| LVTTL33 | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS33 | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS25 | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS18 | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS15 | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS12 | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS25R33 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| LVCMOS18R33 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| LVCMOS15R33 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| LVCMOS12R33 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| LVCMOS10R33 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| LVCMOS10R25 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| PCI33 | B / B | B / B | B / B | - / - | - / - | - / - |
| SSTL25_I | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| SSTL25_II | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| SSTL18_I | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| SSTL18_II | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| HSTL18_I | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| HSTL18_II | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| LVDS25 | BLRT / T | BLRT / T | BLRT / T | BLRT / T | BLRT / T | BLRT / T |
| LVDS25E | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT |
| BLVDS25 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| BLVDS25E | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT |
| MLVDS25 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| MLVDS25E | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT |
| LVPECL33 | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - | BLRT / - |
| LVPECL33E | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT | - / BLRT |
| RSDS25 | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| RSDS25E | - / BLRT | - / BLRT | - / BLRT | - / - | - / - | - / - |
| MIPI | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| SSTL25D_I | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| SSTL25D_II | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| SSTL18D_I | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| SSTL18D_II | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| HSTL18D_I | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| HSTL18D_II | BLRT / - | BLRT / - | BLRT / - | - / - | - / - | - / - |
| LVTTL33D | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS33D | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS25D | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS18D | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT |
| LVCMOS15D | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| LVCMOS12D | BLRT / BLRT | BLRT / BLRT | BLRT / BLRT | - / - | - / - | - / - |
| PULLMODE=UP | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| PULLMODE=DOWN | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| PULLMODE=NONE | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| PULLMODE=KEEPER | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| SLEWRATE=FAST | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| SLEWRATE=SLOW | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| DRIVE=4 | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| DRIVE=8 | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| DRIVE=12 | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| DRIVE=16 | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| DRIVE=24 | BLRT | BLRT | BLRT | - | - | - |
| OPENDRAIN=ON | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| HYSTERESIS=SMALL | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| HYSTERESIS=LARGE | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| CLAMP=ON | LRT | LRT | LRT | BLRT | BLRT | BLRT |
| CLAMP=OFF | BLRT | BLRT | BLRT | BLRT | BLRT | BLRT |
| IO_TYPE=LVDS25 DIFFRESISTOR=100 | - | - | - | B | B | B |

Why not (one per setting):

- LVCMOS25R33 out [ecppack]: cannot set OUTPUT_LVCMOS25R33
- LVCMOS18R33 out [ecppack]: cannot set OUTPUT_LVCMOS18R33
- LVCMOS15R33 out [ecppack]: cannot set OUTPUT_LVCMOS15R33
- LVCMOS12R33 out [ecppack]: cannot set OUTPUT_LVCMOS12R33
- LVCMOS10R33 out [ecppack]: cannot set OUTPUT_LVCMOS10R33
- LVCMOS10R25 out [ecppack]: cannot set OUTPUT_LVCMOS10R25
- PCI33 in [ecppack]: cannot set INPUT_PCI33
- PCI33 out [ecppack]: cannot set OUTPUT_PCI33
- SSTL25_I in [ecppack]: cannot set INPUT_SSTL25_I
- SSTL25_I out [ecppack]: cannot set OUTPUT_SSTL25_I
- SSTL25_II out [ecppack]: cannot set OUTPUT_SSTL25_II
- SSTL25_II in [ecppack]: cannot set INPUT_SSTL25_II
- SSTL18_I in [ecppack]: cannot set INPUT_SSTL18_I
- SSTL18_I out [ecppack]: cannot set OUTPUT_SSTL18_I
- SSTL18_II out [ecppack]: cannot set OUTPUT_SSTL18_II
- SSTL18_II in [ecppack]: cannot set INPUT_SSTL18_II
- HSTL18_I in [ecppack]: cannot set INPUT_HSTL18_I
- HSTL18_I out [ecppack]: cannot set OUTPUT_HSTL18_I
- HSTL18_II out [ecppack]: cannot set OUTPUT_HSTL18_II
- HSTL18_II in [ecppack]: cannot set INPUT_HSTL18_II
- LVDS25 out [ecppack]: cannot set OUTPUT_LVDS25
- LVDS25E in [ecppack]: cannot set INPUT_LVDS25E
- BLVDS25 out [ecppack]: cannot set OUTPUT_BLVDS25
- BLVDS25E in [ecppack]: cannot set INPUT_BLVDS25E
- MLVDS25 out [ecppack]: cannot set OUTPUT_MLVDS25
- MLVDS25E in [ecppack]: cannot set INPUT_MLVDS25E
- LVPECL33 out [ecppack]: cannot set OUTPUT_LVPECL33
- LVPECL33E in [ecppack]: cannot set INPUT_LVPECL33E
- RSDS25 out [ecppack]: cannot set OUTPUT_RSDS25
- RSDS25 in [ecppack]: cannot set INPUT_RSDS25
- RSDS25E in [ecppack]: cannot set INPUT_RSDS25E
- RSDS25E out [ecppack]: cannot set OUTPUT_RSDS25E
- SSTL25D_I in [ecppack]: cannot set INPUT_SSTL25D_I
- SSTL25D_I out [ecppack]: cannot set OUTPUT_SSTL25D_I
- SSTL25D_II out [ecppack]: cannot set OUTPUT_SSTL25D_II
- SSTL25D_II in [ecppack]: cannot set INPUT_SSTL25D_II
- SSTL18D_I in [ecppack]: cannot set INPUT_SSTL18D_I
- SSTL18D_I out [ecppack]: cannot set OUTPUT_SSTL18D_I
- SSTL18D_II out [ecppack]: cannot set OUTPUT_SSTL18D_II
- SSTL18D_II in [ecppack]: cannot set INPUT_SSTL18D_II
- HSTL18D_I in [ecppack]: cannot set INPUT_HSTL18D_I
- HSTL18D_I out [ecppack]: cannot set OUTPUT_HSTL18D_I
- HSTL18D_II out [ecppack]: cannot set OUTPUT_HSTL18D_II
- HSTL18D_II in [ecppack]: cannot set INPUT_HSTL18D_II
- LVCMOS15D in [ecppack]: cannot set INPUT_LVCMOS15D
- LVCMOS15D out [ecppack]: cannot set OUTPUT_LVCMOS15D
- LVCMOS12D in [ecppack]: cannot set INPUT_LVCMOS12D
- LVCMOS12D out [ecppack]: cannot set OUTPUT_LVCMOS12D
- DRIVE=24 out [ecppack]: cannot set 24
- CLAMP=ON in [ecppack]: cannot set ON
- IO_TYPE=LVDS25 DIFFRESISTOR=100 in [ecppack]: no enum named 'PIOA.DIFFRESISTOR'
