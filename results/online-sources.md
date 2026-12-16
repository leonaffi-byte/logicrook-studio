# Open data found online (2026-11-02)

The owner asked whether published bitstreams could replace running vendor tools. Findings:

- Source + bitstream pairs for the blocked families (MachXO, XP2, ECP2, MachXO4/5, CertusPro-NX) are not published in any
  useful number. Even a few hundred would not be enough: a bit database needs many controlled variants of one change each.
- Project Combine (codeberg.org/prjunnamed/prjcombine, 0BSD or Apache-2.0, GitHub copy archived 2026-03-12) has:
  - iCE40 and iCE65: geometry and bitstream data complete, speed data mostly complete (DSP missing). All parts, including
    iCE40LM1K/2K/4K, iCE65L01/L04/L08/P04, LP640, HX640, UL, UP, iCE5LP. Speed classes per part and grade.
  - every other Lattice family (ECP, XP, MachXO, ECP2/2M, XP2, ECP3, MachXO2/3, ECP4, ECP5, CrossLink): geometry only.
    Nexus: geometry in progress. Bitstream, timing, tests: not started.
  - Text dump `databases/siliconblue.txt` fetched alone to `/root/ext/prjcombine` (WSL), not copied into this repo.
- Project Oxide: LIFCL-40 tested most, LIFCL-17 limited, CertusPro-NX "early investigations". Trellis: ECP5 (and MachXO2/3
  in its database, as used here).

## iCE40LM timing

Project Combine gives the LM parts their own speed class (SPEED11, all three LM parts). Against the LP8K/LP1K class
(SPEED8/SPEED5, identical for these keys) that this project uses as the LM stand-in, on the 124 common keys:

- median LM/LP delay ratio 1.167: LM is about 17 % slower; e.g. `INT:IMUX_LC` 500 ps against 370 ps.
- spread 0.18 to 2.7 (IO pad paths differ most; `INT:LOCAL` 1.77x).

So the LP8K estimate in `docs/families.md` is optimistic by about a sixth at typical conditions, and more at the slow corner
nextpnr uses (LM's process spread is wider, like UP/UL: max/typ 1.54 against LP's 1.22; InMux 662 ps against 382 ps).
Whether the database was made with vendor tools is the project's own matter; the owner's rule is "existing open databases first".

### Converter (`tools/pc2ice.py`)

- Typical values in IceStorm's files = database value x `DERATE_P_TYP` x T(25 C) x V(1.2 V); min and max columns use
  0 C / 1.26 V and 85 C / 1.14 V with `DERATE_P_BEST` / `_WORST`. Pads (`IO_PAD`) are not derated; DIN to pad adds
  R x 10 pF.
- Learned on IceStorm's lp1k, hx1k, lp8k, hx8k, lp384 files: every one of 486 value slots has one database source common to
  all five (ties broken by pin names and clock edge). Rebuilt from the database: all eight IceStorm files, 0.00 % error on
  every mapped value, including u4k, up5k and ul1k (56 604 values in up5k), which the mapping never saw and whose derating
  is the LM parts' own.
- `timings_lm4k.txt` = LP8K's layout filled from the LM class (SPEED11): `patches/icestorm/0001-lm4k-timing.patch`, also
  icetime `-d lm1k|lm2k|lm4k`. nextpnr: `patches/nextpnr/0026-ice40-lm4k-timing.patch`.
- icetime with it on earlier LM4K builds: 231.9, 155.5, 63.7, 62.2 MHz (these builds were placed with LP8K timing).
- Test build (nextpnr with 0001-0026, LM device only): `lm_uart_lm4k` passes check and formal (826 proven).
- Same netlist (`lm_uart_lm4k`), no pin constraints, seeds 1-3, nextpnr's report against icetime on the same bitstream:

  | seed | LP8K nextpnr | LP8K icetime | LM4K nextpnr | LM4K icetime |
  |---|---|---|---|---|
  | 1 | 109.60 | 106.00 | 66.19 | 64.28 |
  | 2 | 110.18 | 109.85 | 64.59 | 59.80 |
  | 3 | 114.52 | 108.37 | 64.59 | 60.18 |

  The two timers differ by 0.3-5.7 % on LP8K and 3.0-8.0 % on LM4K: the same modelling difference, larger with LM's
  slower wires. LM4K reaches about 0.59x LP8K's fmax on this design: the old LP8K stand-in overstated LM fmax by ~1.7x.
- `lm_ram_lm4k` passes check and formal (198 proven). nextpnr 69.24 MHz, icetime 123.66 MHz on the same bitstream; the
  same netlist on LP8K with the installed tools: nextpnr 98.48, icetime 160.52. Not LM's: the worst path ends at the RAM's
  read enable, which nextpnr times with the RAM's setup and icetime does not (its path ends 8.09 ns in, no setup).
  LM/LP8K: 0.70 by nextpnr, 0.77 by icetime.
- Not checked against iCEcube2's timer or on hardware.

## iCE5LP IR driver (2026-11-03)

IceStorm's `u4k` table has no `SB_IR_DRV`. Project Combine's `siliconblue.txt` (ice40t04, `IR_DRV`) gives its bits. They
were mapped onto IceStorm's coordinates using the RGB and LED current drivers both databases have: enable, 10 current bits,
`IRLEDEN` and `IRPWM` inputs, and pad (21, 21, 0). They are in `patches/icestorm/0002` and `patches/nextpnr/0027`.
Checked against iCEcube2 builds on CM36 (8 designs, 6 current values, all 10 current bits): IP bits identical on all 8,
and check and formal pass. Credit: Project Combine, 0BSD or Apache-2.0.

## iCE65

The bitstream database for iCE65 is open (same project). Support would need a converter to IceStorm's chip database and a
nextpnr device, no vendor tool. Not started. Assessment (2026-11-02):

- Geometry: iCE65L01 = iCE40 1K's (14 x 18, RAM columns 3 and 10), iCE65L08 = iCE40 8K's (34 x 34); iCE65L04/P04
  (26 x 22) has no iCE40 twin.
- Bits: the iCE65 logic tile (`PLB_L04`, `PLB_L08`) is the iCE40 one (`PLB_P01`) without the LUT cascade inputs
  (`LTIN`); on L04 the carry-in mux bits sit elsewhere. 24-26 of ~2150 lines differ. IO tiles and global buffers have
  their own iCE65 classes. Timing: own speed classes (L and T grades).
- Checking: iCEcube2 2020.12 lists iCE65 device files, but a normal build of a one-flip-flop design for iCE65L01/L04/
  P04/L08 stops in its Synplify step after compiling (exit 2, no error text; technology name `SBTiCE65` assumed),
  while the same probe builds an iCE40LP1K design: no iCEcube2 reference bitstream this way. Second way tried
  (2026-11-03): a Yosys netlist (`write_edif` plus a standard EDIF `status` block, IO cells instantiated) straight into
  iCEcube2's back end, without Synplify. Its EDIF parser accepts it, but the placer crashes (segmentation fault) even
  for an iCE40LP1K, with or without pin constraints. Not pursued further. Without one (or hardware), an iCE65 flow could only be checked against the same database it is built from.
- Effort: several days (IceStorm chip databases for three dies, icepack framing, nextpnr devices). The parts are long
  out of production. Not started; owner's call.
