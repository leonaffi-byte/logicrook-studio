# libtrellis patches

Base: prjtrellis a31ff70. Apply with `git apply` (or `patch -p1`) in the prjtrellis checkout, before building libtrellis;
`scripts/install_deps.sh` does this. nextpnr-machxo2's chip databases are generated with the patched `pytrellis`, so rebuild them after.

| patch | what it changes |
|---|---|
| 0001-machxo3-9400-corner-pads | MachXO3 and MachXO3D 9400: the corner tile at the bottom of the left side (`LLC0PIC_VREF3`, `LLC0PIC_I3C_VREF3`) gets four pads (PIOA-D), not two. Only LCMXO2-256's `LLC0PIC` has a single pair. |
| 0002-machxo2-edge-clocks | MachXO2/3/3D edge clocks and gearing: the routing graph's edge clock cells sit where their wires are, their globals are routable, the gearing data pins have the database's wire names, and the packer finds center muxes the database keys with a die prefix. Details below. |
| 0003-machxo2-center-cells | MachXO2/3/3D: the pins of the `DCMA` and `ECLKBRIDGECS` bels are wired to their global wires where the routing graph has them, the die's nominal center; on LCMXO2-7000 and LCMXO3-6900 that is not the tile the bels are in, so neither cell could be routed there. |
| 0004-machxo2-efb-init | MachXO2/3: the EFB's register initialisation (timer, I2C, SPI settings), which the vendor flow writes as command `0x72` after the configuration frames, is read into the text configuration (`.efb_init <first register> <bytes>`) and written back where the vendor flow puts it; without it an EFB design lost its static settings in `ecppack`. |
| 0005-machxo2-branch-column0 | MachXO2/3/3D: a column's global branch is fed by the spine tap of the nearest column carrying that global, column 0 only when no other column reaches; libtrellis tried column 0 first, so flip-flops in columns 1-2 on some globals got only column 0's tap, which does not feed them (no clock on the board). |
| 0006-machxo2-small-dcc | LCMXO2-256/640: the eight clock buffers of the center (tile type `CENTER1`) get bels, and the left/right spine wires of these dies' one spine take the spine row wherever their tile is (they are in `CENTER1`, row 3). Needs trellis-db 0007. |
| 0007-machxo2-small-config-bels | LCMXO2-256/640: the config cells (`EFB`, `GSR`, `JTAGF`, `OSCH`, `PCNTR`, `SEDFA`, `START`, `TSALL`) get bels below the config tile `CFG0_ENDL`, as below `CFG0` on the larger dies (these dies have no `CFG0`). Their wiring: trellis-db 0007. MachXO2 only. |
| 0008-machxo2-640-ebr-bels | LCMXO2-640: block RAM bels, one per `EBR0_640` tile, in the row below it where the block's CIB tiles (its wiring) are; the larger dies' RAM tiles share a row with their CIB. Needs trellis-db 0007. |
| 0009-machxo-sedclkout | The `SEDFA` bel's `SEDCLKOUT` output (the SED clock), which it lacked. Needs trellis-db 0009. |
| 0010-machxo-mcclk-freq | MachXO2/3/3D `SYSCONFIG MCCLK_FREQ`: ecppack took it through the ECP5 table, so every MachXO value failed to pack; now the MachXO table (the low byte of control register 0). |
| 0011-faster-routing-graph | Reuses local wire lookups within a tile, avoids copying mux tables while decoding configuration bits, and filters fixed routes and BEL wires in C++ before Python traverses them. |

## 0001: why

The routing graph gave every tile type whose name contains `LLC0PIC` one pad pair. That is right for LCMXO2-256's `LLC0PIC`, but the
9400 dies' `LLC0PIC_VREF3` and `LLC0PIC_I3C_VREF3` have four pads: the database's `iodb.json` bonds all four (`PL30A` to `PL30D`), and
the tile types have `PIOC` and `PIOD` settings and routing. Without the patch two bonded pins per package had no pad in nextpnr
(CABGA256: P2 and R1; CABGA400: U4, U5; CABGA484: T7, V5; CSFBGA256: N14, P14; QFN72 of the 3D: pin 14), so a design using them failed
("constrained to pin ..., which does not exist for package"). With it every bonded pin of the 13 MachXO2/3/3D dies has a pad.

## 0002: why

nextpnr routes what the routing graph gives it; for the edge clocks (ECLKSYNCA, CLKDIVC, ECLKBRIDGECS) and the gearing cells (IDDRX2E,
ODDRX2E, x4, 7:1) the graph was cut in several places, so no design using them could be routed or packed:

- `Chip.cpp`: the `ECLKSYNCA` bels were placed in the dummy tile row, but their wires are in the row of the dividers (top: one row down,
  bottom: one row up); the bels now sit there, so their pins have wires.
- `RoutingGraph.cpp`: the edge clock globals (`G_[TB]ECLK<n>`, the divider outputs `G_J[TB]CDIV...`) and the bridge's
  (`..._ECLKBRIDGECS`, `G_EBRG<n>CLK<n>`, `G_ECLKCIB[TB]<n>`, `G_[LR]PLLCLK<n>`) had no global type and were left out; they belong to the
  center like the other globals.
- `Bels.cpp`: the gearing data pins were wired to names the database does not have: top `TDX<i>` to `JTXD<i><pad>_TIOLOGIC` (was
  `JTDX...`), bottom `RXDA<i>` to `JRXDA<i>_BIOLOGIC` (was `JRXDA<i>A_...`); the bridge's pins to `G_CLK0_<i>_ECLKBRIDGECS`,
  `G_CLK1_<i>_...`, `G_JSEL<i>_...`, `G_JECSOUT<i>_...`.
- `BitDatabase.cpp`: some center muxes are keyed with the die in front (`1200_S5_JECLKBRG1`); a configuration names them without it, and
  the packer stopped (`map::at`). A sink the tile does not have is now looked up with a die prefix too.

Checked: the 48 kept MachXO regression bitstreams pack to the same bits; the edge clock and gearing probes route and pack on the dies
that have the cells (the bridge on the 7000/6900 dies with 0003; on the 9400 dies with nextpnr-machxo2 patch 0013), and their settings match the vendor flow's on the same designs (patch 0012 of `patches/nextpnr-machxo2`).

## 0003: why

The routing graph places every center global at one nominal position per die (`center_map` in `Tile.cpp`); the bels of the center
(`DCMA`, `ECLKBRIDGECS`) were wired at their own tile. On nine dies the two are the same tile; on the 7000 and 6900 the center is row 17,
the bels' tile (`CENTER_EBR_CIB_4K`) row 13, so `DCMOUT` and the bridge pins had wires of their own that nothing connected:
"Failed to route net ... from X18/Y13/G_DCMOUT6_DCM to X18/Y13/G_CLKI6_DCC". The pins now use the center position. Checked: the
`DCMA`, `ECLKBRIDGECS` and `PCNTR` probes on all 11 dies (44 of 44), and `DCMA` on LCMXO2-7000, LCMXO3-6900 and LCMXO3-9400 passes the
check against the source design, with the vendor flow's settings.

## 0004: why

The vendor flow writes the EFB's static settings (timer mode and compare values, I2C and SPI configuration) not in the configuration
frames but as a separate command after them: `0x72`, operand `0x10`, the first EFB register, the byte count, then the bytes. `ecpunpack`
dropped the command and `ecppack` could not write it, so a design using the EFB's timer or I2C/SPI ports came up with reset values. Checked:
374 vendor-flow EFB bitstreams of all dies (320 with EFB settings) unpack, pack and unpack to the same configuration (on the MachXO3D
the header comment loses one blank line).

## 0005: why

Each column carries two of the eight globals on its spine tap (the column's own, `start_stride` in `Chip.cpp`); column 0 carries six. A
branch wire spans the tap's column, one to the left and two to the right, so every column but the leftmost has its own-global feeder
within reach, and column 0's extra globals serve only the columns that would otherwise have none. libtrellis searched the candidate
columns left to right and so took column 0 whenever it carried the global, e.g. LCMXO2-4000 global 6 at columns 1 and 2: the die feeds
them from column 2. Checked against 1020 vendor-flow bitstreams of all MachXO2/3/3D dies (every global branch in use must have the
column the rule picks tapped): the old rule fails 8 times (2000, 4000, XO3-2100, XO3-4300, XO3D-4300), the new one never.

## 0006: why

The LCMXO2-256 and -640 have one global spine (the bottom CIB row) and their eight clock buffers in the center tile type `CENTER1`, which
only these dies have; the larger dies have the buffers in `CENTER_EBR_CIB*` and the spine muxes in their spine rows. With the database of
these dies (trellis-db 0007) libtrellis asserted on the left/right spine wires named in `CENTER1` (row 3, not a spine row) and made no
clock buffer bels, so no design could put a clock on a global. With one spine, its wires take the spine row wherever their tile is.

## 0007: why

The config cells (EFB, GSR, oscillator, power controller, JTAG, SED, START, TSALL) were made only under the config tile type `CFG0`; the
LCMXO2-256/640 have `CFG0_ENDL` at (0,0) instead, so they had no EFB, no oscillator and no GSR. The vendor flow's probes of these dies
(EFB Wishbone, timer, both I2C, GSR, oscillator) use the same fabric wires as the 1200 with its config CIB moved to the corner below
`CFG0_ENDL`: 133 of 133 wires the probes use are the 1200's, so the bels go there and trellis-db 0007 wires the pins the probes used.

## 0008: why

The block RAM bel was made only for the larger dies' `EBR0` tile types, whose settings tiles and CIB tiles share a row. The LCMXO2-640
has its own types: the settings tiles (`EBR0_640`, `EBR1_640`, `EBR2_640`, `EBR2_640_END`) in the top row, the CIB tiles that hold the
block's wiring in the row below. Without a bel no 640 design could place a `DP8KC` or `FIFO8KB` ("no BELs remaining"). The bel goes into
the CIB row, at the `EBR0_640` column; nextpnr-machxo2 0027 finds the settings tiles one row up.

## 0009, 0010: why

0009: the vendor flow puts the SED clock output on `JF5` of the SED's CIB tile, beside `SEDDONE` (`JF6`) and `SEDERR` (`JF7`): its builds with `SEDCLKOUT` as the only output in use, on the LCMXO2-256, -1200, -7000 and LCMXO3-2100. Without the pin a design using it stopped in nextpnr ("No wire found for port SEDCLKOUT").

0010: on these dies `MCCLK_FREQ` is the low byte of control register 0 (command `0x22`): 2.08 MHz 0x00 up to 133.00 MHz 0x3e, the vendor flow's builds of all 20 values on the LCMXO2-1200 (7.00 also on the LCMXO2-256 and LCMXO3-2100: the same byte). The codes are not monotonic (3.17 MHz 0x16, 4.29 MHz 0x03), so they are a table, not a formula.

## 0011 and routing graph performance

The routing graph still contains every wire and configurable arc. Net resolution is cached only within
the tile being added, since the same name can mean a different wire at another location. When walking
fixed connections, the new Python bindings return matching wire IDs in map order and fixed routes
in uphill then downhill order. The Python visitors keep their original device-specific filtering.
Older bindings continue to work using the full wire and route lists.

The test build used all eleven patches on the pinned checkout. The independent ECP5 and MachXO2
timers produced the same reports for the two accumulator builds, including every endpoint.
The ECP5 timing tests in `tests/ecp5_time/run.sh` also passed.
