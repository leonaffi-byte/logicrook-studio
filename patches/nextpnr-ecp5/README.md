# nextpnr-ecp5 patches

Base: upstream nextpnr 9691ce8c. Apply in order with `git apply`; `ecp5` build, device 25k. All patches except 0005 add options that are off by
default: without them the binary gives the same result as stock for a seed (checked on 5 designs, seeds 1 and 2). 0005 changes no result either.

Options of the tested flow:
`--placer-refine-temp 1e-3 --ff-ofx --wide-lut-selects --router1-crit-rounds 8`

## Results

fmax is nextpnr's own estimate unless stated otherwise. Geometric mean of best-of-16 over the 7 `designs/*_ecp5`, against stock with the same seeds. Two independent seed
sets, 1-16 and 17-32. `min` is the worst design. See `results/ecp5-speed.md` for the re-timing with an independent timer, which lowers some of this.

| change | seeds 1-16 | seeds 17-32 |
|---|---|---|
| 0001 `--ff-ofx` | 1.022 (min 1.000) | 1.040 (min 1.000) |
| 0002 `--wide-lut-selects` | 1.014 (min 0.983) | 1.038 (min 1.005) |
| 0003 `--placer-refine-temp 1e-3` | 1.025 (min 0.941) | 1.042 (min 0.988) |
| 0004 `--router1-crit-rounds 8` alone | 1.006 (min 1.000) | 1.016 (min 1.000) |
| 0001 + 0002 + 0003 | 1.068 (min 1.017) | 1.092 (min 1.017) |
| all four options | 1.092 (min 1.033) | 1.107 (min 1.021) |

Some single options lose on a design. Only the combination meets "wins on both seed sets, no design collapsing".

## 0001-ecp5-ff-ofx

`--ff-ofx`. Packs a flip-flop with the LUT5-7 mux that drives it. Its D then comes over DI, the OFX wire shared with F (about 0.09 ns), instead of being routed to M (0.43 to 0.62 ns).

## 0002-ecp5-wide-lut-selects

`--wide-lut-selects`. Before packing, re-expands each LUT5-7 tree of PFUMX and L6MUX21 over LUT4s so that the latest inputs drive the mux selects, the latest of all at the top. A
select has a short path to the output; an input through a LUT4 passes the LUT and every mux above it.

The nets inside a changed tree carry other functions than the netlist nets they were named after, and a formal check pairs nets by name. So after the bitstream is written they get the suffix
`$wide_lut` in the routed netlist. This is done that late because new names mean new IdString numbers, which change the result of a seed: renaming them during packing changed the bitstreams,
renaming them at the end leaves them byte-identical (6 designs rebuilt and compared).

## 0003-placer-refine-temp

`--placer-refine-temp <T>`. The temperature of HeAP's final refinement by annealing (placer1). The stock value, 1e-7, is too cold to pull logic to a block RAM or across a long path.
1e-3 is the tested value; 3e-4 is weak, 3e-3 no better. It helps uart and rv32i the most (+12 %, +9 %), and loses on crc8 when used alone.

## 0004-router1-critical-rounds

`--router1-crit-rounds <n>`, `--router1-crit-thresh`, `--router1-crit-decay` (defaults 0.98 and 1.0). After a legal route, rips up and re-routes the critical nets for up to n rounds and keeps the best
result. Port of the iCE40 idea, 8 rounds tested; 16 gave the same result. Adds +2.2 % and +1.3 % on top of 0001 to 0003 (min 1.000).

## 0005-router1-flat-tables

Replaces router1's hash tables by arrays indexed by wire and pip. Same checksum and bitstream. Router about 14 % faster, overall about 9 % on `rv1_ecp5`, 55 MB more memory (measured on a busy host, so
these times are only a rough guide).

## Tried and left out

No gain that held on both seed sets: a fitted `predictDelay` (within noise), a higher weight for IO nets, router priority by criticality alone, routing adder operands to the fast input of a CCU2C
(1.002 and 1.005 against the combination), an NDEBUG build.

## Known and not changed

`ecp5/trellis_import.py` gives zero delay to the F5 wire, the plain output of LUT 5. The series does not change the chipdb. `optional-f5-wire-delay.diff` is a fix outside the series: it builds, and on one
run (crc8, final options) nextpnr's estimate and `tools/ecp5_time.py --f5-fix` agree exactly at 233.64 MHz, but it has had no A/B. It changes stock results too. See `results/ecp5-timer.md` and `results/ecp5-speed.md`.

## Fixes (applied always, also without ECP5PATCH)

`fix-blvds25e-vccio.patch`: nextpnr's VCCIO table (`ecp5/pio.cc`, `get_vccio`) lacks BLVDS25E, so any design using it stops on the assertion
`unknown IO type, unable to determine VccIO`. Added to the 2V5 group, as BLVDS25 and MLVDS25E. With it BLVDS25E builds as output and tristate on banks
2, 3, 6, 7 and passes check and formal (`results/ecp5-coverage.md`, I/O types). Text configurations of crc8, fir, rv32i and uart on 25k, 45k and 85k, seed 3,
byte-identical to stock. Applies on 9691ce8c alone and after 0001-0005.

`fix-dcsc-output-global.patch`: the global router (`ecp5/globals.cc`) routes every DCSC output onto a global, but marks it global only when
`get_clocks` lists the net, which needs five clock loads. With fewer, router1 later walks back into the locked global route and stops on
`it->second.pip != PipId()` (`router1.cc:445`; router2: `Failed to route arc`). The fix marks a DCSC output global in `promote_globals` the
same way as a promoted clock. `dcsc`, `dcsc_dcc`, `dcsc_fab` (eight clock loads and a logic load) then pass check and formal, and their planted
faults are caught. Designs without DCSC: same text configurations as above. Applies on 9691ce8c alone, after 0001-0005 and with the other fix.

`fix-dlldeld-sedga.patch`: two cells nextpnr had a bel for but could not use.
- DLLDELD (input clock delay): the packer places it at the DLLDEL whose input A is the driving pad's own input wire (A is hard wired
  to one PCLK pad; a clear error for any other pad). The bitstream gets `DLLDEL_nn.DEL_VAL` (two's complement for MINUS, as the DQS
  delays) and `DLLDEL_nn.DEL_ADJ` in the side's ECLK tile, `nn` from the bel's row against that tile (Trellis' fuzzer 132-dlldel). Its
  output Z reaches flip-flops only over the clock network, so it is made a global whenever it clocks fabric cells. Timing: A clock in,
  Z generated clock.
- SEDGA (soft error detection): `SED.CLK_FREQ` (one of 2.4, 4.8, 9.7, 19.4, 38.8, 62.0; 2.4 with a warning when unset; others refused),
  `SED.CHECKALWAYS`, `SED.SEDEXCLK_USED NO` (Trellis' fuzzer 105-sedga). Before: an assertion in `bitstream.cc`.

`fix-serdes-clocks.patch`:
- PCSCLKDIV is given its bel at packing, not only its z, so a DCC it drives is placed against it (before, the DCC went to the nearest
  one by distance, with no route: "Routing design failed" on `dcua_div`). Its outputs, like DLLDEL's, are made globals when they clock
  fabric cells.
- nextpnr wrote the PCSCLKDIV setting as `PCSCLKDIV0`, which `ecppack` refuses (`no enum named`); the database name is `PCSCLKDIV0.GSR`.
- EXTREFB driving anything but a DCUA: a clear error. Its output reaches only the DCU's reference clock inputs in the database (14
  wires, no fabric and no clock network), so such a design cannot be routed; before, the message was "Routing design failed".

All four fixes: text configurations of crc8, fir, rv32i, uart on 25k/45k/85k byte-identical to stock.

`fix-io-defaults.patch`: pad and bank settings as the vendor flow writes them (compared bit by bit on probe designs with outputs,
inputs, open drain, bidirectional, differential and emulated differential pads on banks 0, 1, 2, 3, 6, 7):
- an output pad without a PULLMODE attribute gets no pull (the database default is a pull-down). Same for both pads of a differential
  or emulated differential pair, on the top too;
- the emulated differential outputs (LVDS25E, BLVDS25E, MLVDS25E, LVPECL33E) are handled as pairs: on the top, the complement pad's tiles
  get the base type. Before, `is_differential` left them out, so the complement pad of a top pair was not configured. Their left and
  right banks get `BANK.DIFF_REF ON`;
- `BANK.LVDSO ON` only for a bank with an LVDS output (before: LVDS inputs set it too);
- a bank holding only inputs gets its VCCIO from the inputs that have an explicit single-ended IO_TYPE (before: no VCCIO). Inputs that
  need different voltages, or an input against the bank's outputs, give a warning (the vendor flow refuses such a design);
- DRIVE on every LVCMOS type (before: 3.3 V only, "Trellis limitation: DRIVE can only be set on 3V3 IO pins", and the setting was
  dropped). The database's DRIVE options are the 3.3 V push-pull encodings. Below 3.3 V and on open-drain pads, the three pull-up bits
  (the ones the database files under OPENDRAIN OFF) stay clear: 8 mA sets no bit, 12 mA is option 12, 16 mA is OPENDRAIN ON then
  option 16, and 4 mA is two raw bits per pad (a table for the left, right, top and bottom tile families, from the database). Push-pull
  goes to 12 mA at 2.5 and 1.8 V and to 8 mA at 1.5 and 1.2 V; above that the vendor flow makes the output open drain, and so does this
  patch, with a warning. LVCMOS33D at 4 mA has its own bits (table). On pseudo-differential pairs the vendor flow ignores OPENDRAIN and
  a DRIVE that needs it; so does this patch, with a warning. Other values: a warning, and the default drive;
- open drain with DRIVE at 3.3 V: OPENDRAIN ON is written before DRIVE (before: after, which cleared the pull-up bits of 16 mA), and
  `OPENDRAIN=OFF` writes nothing (before: the database's OFF option, which is the 8 mA pull-up bits, over any DRIVE);
- an open-drain output sets no VCCIO on the top and bottom banks (it still does on the left and right ones);
- pseudo-differential outputs (LVCMOS33D, LVCMOS25D, LVCMOS18D, SSTL18D, SSTL15D, SSTL135D, HSUL12D) set `BANK.DIFF_REF ON` on the
  left and right banks, as the emulated ones. On HSUL12D pairs the complement pad keeps the default pull-down (every other pair type:
  no pull on either pad). SSTL135D is set by analogy with SSTL15D and SSTL18D: no vendor-flow reference was built for it;
- hysteresis is on by default only for 3.3 and 2.5 V inputs (before: all inputs); below, only when asked for;
- a type the database has no setting for at that pad or in that direction stops nextpnr with a message naming the IO and the rule
  (before: `ecppack` stopped with "EnumSettingBits::set_value: cannot set ...", naming no pad): only single-ended LVCMOS and LVTTL on
  the bottom banks; BLVDS25, MLVDS25, LVPECL33, SLVS and SUBLVDS as inputs only; LVDS not on the top banks, and as an output only on
  the A pad of a left or right pair; the emulated types (LVDS25E, BLVDS25E, MLVDS25E, LVPECL33E) not as inputs, LVDS25E and
  LVPECL33E not as tristates, BLVDS25E and MLVDS25E not on the top banks; LVCMOS15D and LVCMOS12D on the top banks only;
  LVCMOS18D outputs on the left and right banks only on A pads.

The rules come from 63 vendor-flow probe designs. Each has every pad of LFE5U-25F CABGA256 banks 0, 1, 2, 3, 6, 7 (or of LFE5U-85F
CABGA554 bank 4) as an output of one type, drive and open-drain setting: LVCMOS33/25/18/15/12 at every DRIVE with and without open
drain, and LVCMOS33D and LVCMOS25D pairs. All 63 were built by this flow with the final patch and compared bit by bit
(2026-11-15): on the 60 single-ended, LVCMOS33D and LVCMOS25D probes no PIO or bank bit differs apart from the vendor flow packing
output registers into the IO cell. The 3 LVCMOS18D probes use C pads, where the database has no LVCMOS18D setting, so this flow
refuses them; the vendor flow does not offer LVCMOS18D on ECP5 at all, so there is no reference for it. On 2026-11-16 eight more
probes of the same kind, built by both flows: LVTTL33 at three drives, and SSTL18D_I, SSTL18D_II, SSTL15D_I, SSTL15D_II and HSUL12D
pairs. With the final patch none has a PIO or bank bit that differs, IO register packing aside. The full I/O-type run below (685
cases) gives the same table with it as without it.

On the 8 `designs/*_ecp5`, same netlist and seed as stock: only PIO and bank lines change (1 to 16 per design), every bitstream
passes the functional check, and crc8 and uart pass formal. Applies on 9691ce8c alone and in the installer's order (all `fix-*`, then
0001-0005). Installed as the default `nextpnr-ecp5` on 2026-11-15; the errors for types the database lacks were added the same day. They
change no design that `ecppack` accepted: `tests/ecp5_cover/iostd.py` (35 types on every bank, all directions) gives the same
table, read-back and proofs as before them, every refusal there is now one of these messages, and 4 DRIVE probes rebuilt with
them give the same bits.
