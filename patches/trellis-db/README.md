# Project Trellis database patches

Base: the Project Trellis database at 9754ff4 (the `database` submodule of prjtrellis a31ff70). Apply with `patch -p1` in the database
directory; the installed copy (`<prefix>/share/trellis/database`) needs the same change, since `ecppack` and `ecpunpack` read it at run
time. No tool is rebuilt: nextpnr's chip databases hold routing only, not these bits.

| patch | what it changes |
|---|---|
| 0001-machxo3-bottom-diffresistor-off | MachXO3, tile `PIC_B0`: `PIOA.DIFFRESISTOR` and `PIOC.DIFFRESISTOR` option `OFF` writes no bits (was `!F4B38 !F5B38`, `!F4B39 !F5B39`). |
| 0002-machxo3d-lvdso-bank-bits | MachXO3D, tile `PIC_T_DUMMY_VIQ`: `BANK.LVDSO` is `F0B16 F1B16` alone, as on MachXO2/3 (`ON` also cleared, `OFF` also set, the bank's four in-use bits). |
| 0003-machxo3d-vccio-no-default | MachXO3D, the 10 tile types with `BANK.VCCIO`: no default (was `NONE`), so a bank's voltage bits can be written without its in-use bits. |
| 0004-machxo3d-inrd-routing-bit | MachXO3D, tiles `CIB_EBR2_END1` and `CIB_EBR2_END1_10K`: `BANK.INRD` is `F6B56` alone, as on MachXO2/3 and every other bank tile (was also `F12B8`, a routing bit). |
| 0005-machxo-ebr-flag-outputs | MachXO2/3/3D, the block RAM tiles (`EBR0`, `EBR0_END`, and `_10K` on MachXO3/3D; 10 tile types): the four FIFO flags drive their routing wires, `.fixed_conn E1_JQ4 JAE_EBR` (was `JAE_EBR E1_JQ4`), likewise `AF` (`E1_JF4`), `EF` (`E1_JQ3`), `FF` (`E1_JF3`). This one changes routing: nextpnr's chip databases must be generated again. |
| 0006-machxo-pcntr-clock | MachXO2/3/3D, tile `CIB_CFG0`: the power controller's clock comes from `JCLK1` three tiles east, `.fixed_conn CLK_PCNTR E3_JCLK1` (was `PCNTRCLK`, a wire nothing drives). Changes routing, as 0005. |
| 0007-machxo2-256-640-tiles | LCMXO2-256 and -640: the tile types only these dies have, which the database had without routing, clock, IO register or bank data, filled from the 1200's types of the same layout, with sections measured on the vendor flow's builds of these dies: the global network (center muxes with these dies' clock pins and fabric entries, spine taps, clock buffer modes and clock enables), the bank settings tiles, the IO register wires named as libtrellis names these dies' plain IO registers, and the config cells' wiring (the pins the probes used). Changes routing: rebuild nextpnr's chip databases (and libtrellis 0006, 0007). |
| 0008-machxo-corner-v01n | MachXO2/MachXO3 tile type `LLC3PIC_VREF3` (lower left corner, LCMXO2-2000 and LCMXO3-2100): the muxes `N1_V01N0001` and `N1_V01N0101`, which it lacked. The vendor flow routes a pad input up through them; it showed as two unknown bits. Changes routing: rebuild the chip databases of these two dies. |
| 0009-machxo-sedclkout | MachXO2/3/3D `CFG3`: the fixed connection of the SED's `SEDCLKOUT` to `JF5` of its CIB tile (the vendor flow's builds; MachXO3D has the same `CFG3` data, not measured). Needs libtrellis 0009. |
| 0010-machxo-ebr-id | MachXO2/3/3D, the block RAM settings tiles (`EBR1`, `EBR1_10K`; the 640's `EBR1_640` comes with 0007): the block ID, `F1B32`-`F1B37`, as a word `EBR.ID`, out of `EBR.MODE`, which held one of its bits (`F1B35`; MachXO3D `F1B34`). |

## 0001: why

The two bits of each pad pair are the 100-ohm resistor of an LVDS input on that pair, and they are also part of the base type of a
single-ended input or bidirectional pad on pad A, B, C or D. Trellis' packer (`BitDatabase::config_to_tile_cram`) applies the default of
every enum a configuration leaves out after the explicit settings, so the default `OFF` cleared the input bit of every single-ended input
and bidirectional pad on MachXO3's bottom bank: the pad decoded as no type at all (an input) or as an output (a bidirectional pad).

As the vendor flow writes them: an LVDS input with the resistor off or unset has both bits clear, with 100 ohm both set; an LVCMOS input
has its own bit set. With `OFF` writing no bits, our builds give exactly these patterns. MachXO2 has no such enum on the bottom tile and
MachXO3D's does not overlap, so neither changes.

A general change to the packer (a default never overrides a bit an explicit setting wrote) was tried and not kept: it changed 368 of 406
kept bitstreams, almost all ECP5 pads, where the defaults are meant to overlay the base type and the current output is the one in use on
boards.

## 0002: why

On MachXO3D a `BANK.VCCIO` option other than `NONE` sets four bits (`F0B19 F0B20 F1B19 F1B20` in this tile) that mark the bank in use;
the fuzzed `BANK.LVDSO` options carry them the other way (`ON` clears them), so a top bank with an LVDS output and a VCCIO lost
them, depending on the order of the settings. As the vendor flow writes an LVDS output on that bank: `F0B16 F1B16` and the four
in-use bits all set. With `LVDSO` limited to its own two bits, our build gives that pattern. It has no default, so designs without
it do not change.

## 0003: why

The vendor flow writes the in-use bits of a MachXO3D bank (each `BANK.VCCIO` option's bits that all options share) only for banks
with outputs or referenced inputs; a bank with inputs only gets the voltage bits alone, and so does bank 2 for the SPI
configuration port when the design leaves it unset (2.5 V). nextpnr writes those voltage bits directly (patch 0010 of
`patches/nextpnr-machxo2`), and the packer's default `NONE`, applied after them, cleared them. Without the default the bits stay;
it cleared no bit that anything else sets (the listing below found no other clash of it once 0002 is in).

## 0005: why

Every other output of the block RAM is written with its routing wire as the sink (`.fixed_conn JF0 JDOA0_EBR`: data out A0 drives `JF0`),
but the four FIFO flags were written the other way round (`.fixed_conn JAE_EBR E1_JQ4`): in the routing graph a flag's wire had a driver
and no load, so no design could route a flag anywhere (nextpnr: "Failed to find a route" for any net from `EF`, `FF`, `AE` or `AF`). The
vendor flow takes each flag out on exactly its wire of the next tile (one FIFO probe per flag, MachXO2-1200: `EF` on `JQ3`, `FF` on
`JF3`, `AE` on `JQ4`, `AF` on `JF4`). Turned round, the flags drive them, as the data outputs do.

## 0006: why

`PCNTR`'s clock pin was fed from `PCNTRCLK`, which has no driver in any MachXO2/3/3D tile: no design could clock the power controller
("Failed to find a route"). Its other inputs come from the `CIB_CFG3` tile three tiles east (`JB0`, `JC0`, `JLSR1`), and so does the clock
in the vendor flow: in its builds of the same probe (LCMXO3-1300 and LCMXO3-4300) the clock is routed to `JCLK1` there, and nothing else
uses that wire. The timer clock of the EFB next to it is `JCLK0` of the same tile.

## 0007: why

The upstream database has the LCMXO2-256/640 tile types with little more than their logic: no global clock network (a design's clock
stayed on the fabric's routing, or the chip database could not be built), no IO register wires, no bank voltage tiles, no EFB, GSR or
oscillator. These dies are the 1200's architecture, smaller: their pad, CIB and center types hold the 1200's bits at the same places. The
patch takes each type's data from the 1200 type of the same layout and adds what differs, measured on the vendor flow's builds of these
dies (pad probes on every side, every clock pin through every global, die-filling designs for the spine taps, clock enables, the EFB's
ports, GSR, the oscillator; 2026-11-16):

- center: the global muxes renamed to these dies' sources (dedicated clock pins `G_JPCLKT<bank><n>`, fabric entries
  `G_PCLKCIB<side><n>` linked to their `JCLK` wire with die-prefixed connections); the 640's `CENTER4_640` holds the 256's
  `CENTER_B_CIB_256` part of global 0's mux;
- spine: the one spine is the bottom CIB row; taps `F27B22` (globals 0-3) and `F26B24` (4-7) in every column, the left corner's taps;
- clock buffers: modes in the top center tile, enables from the top center CIB (`JA0`-`JD1`);
- banks: the bank settings tiles of each side (with nextpnr-machxo2 0020);
- IO registers: wires renamed to the plain `IOLOGIC` names libtrellis gives these dies (no gearing), so their clocks and enables route;
- config tile: `CFG0_ENDL` holds the 1200's `CFG0` settings (GSR, JTAG user registers, `TSALL`, `SYSCONFIG` phases and keys) 11 bits
  further in frame 5 (its frames are 59 bits, `CFG0`'s 48); `CFG1`-`CFG3` are the 1200's;
- config cells: the 1200's `CIB_CFG0` wiring in the corner tile at (1,0) (`ULC0_256`, `ULC1_640`), its `CFG0` wiring in `CFG0_ENDL`,
  only the pins a probe used (an unmeasured pin has no wire: a design using it fails to route instead of getting a guess), and the
  primary I2C pads per die.

## Other defaults that clear explicit bits

Found by listing, per tile type, each enum default whose bits an explicit option of another enum, word or routing arc sets the other way
(334 in MachXO2/3/3D and ECP5; most are in block RAM tiles, which are packed as tile groups and get no defaults, or are overlays nextpnr
writes explicitly). The MachXO3D ones besides 0001-0003:

- `CIB_EBR2_END1`, `CIB_EBR2_END1_10K`: the default `BANK.INRD OFF` cleared F12B8, which four routing arcs into `JC5` set
  (`H00L0300`, `H01W0001`, `V02N0401`, `W1_H02E0101`), so a design routed through them lost the arc. On MachXO2/3, and in every
  other bank tile of MachXO3D, `INRD` is one bit (`F6B56` here); F12B8 came into the fuzzed options with the routing. Fixed, 0004.
  nextpnr does not write `INRD`.
- `PIC_T0`: the defaults `PIOA.SLEWRATE SLOW` and `PIOB.SLEWRATE SLOW` clear bits of `PIOA.BASE_TYPE OUTPUT_LVDS25`. Those two
  bits are the pair's `FAST` bits, which the vendor flow sets on MachXO3D outputs by default; nextpnr now writes `SLEWRATE FAST` on
  both pads of an LVDS output there (patch 0010), so the database is left as it is.

## 0008: why

Two bits of the corner tile, F22B48 and F22B50, came up in vendor builds as unknown. Each time the tile above took the one-row wire `V01N0101`; when it did not, the bits were clear (32 builds of pads in that bank, 10 with and 22 without). `PIC_L0`, the plain left pad tile, has the mux `N1_V01N0101` with the source `JQ2` (the C pad's input) on exactly these two bits, and the corner tile's other routing muxes are `PIC_L0`'s bit for bit (the ones that differ are clock spine and keeper entries). So both `N1_V01N` muxes are taken from `PIC_L0`, without the sources the corner tile has no wire for. Measured: `JQ2` to `N1_V01N0101` only.

## 0010: why

The vendor flow writes each block RAM's ID in `F1B32`-`F1B37` of its settings tile: the block's index on the die (blocks counted by row,
then column, from 0) plus 3, in every RAM mode, whatever the block holds (its builds using every block of LCMXO2-640/1200/2000/4000/7000,
LCMXO3-1300/2100/4300/6900/9400, LCMXO3D-4300/9400, and about 2000 earlier builds: no exception). The database had the one bit set in
the block it was fuzzed on inside `EBR.MODE`, so every block written from it carried that ID, and a vendor bitstream's RAM mode decoded
only where the block's ID happens to have that bit. The init data of a block is written to the address `WID << 11`, `WID` being the
vendor flow's own label of the instance (its builds with a different contents per block: the data at each address is the instance's
whose label it is). nextpnr-machxo2 0029 writes both, `WID` and `EBR.ID`, as the block's ID, so a block's contents reach it whichever of
the two the device matches the address with.
