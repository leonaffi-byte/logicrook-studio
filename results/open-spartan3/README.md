# Xilinx Spartan-3, Spartan-3E, Spartan-3A, Spartan-3AN and Spartan-3A DSP

`scripts/open_spartan3.py` turns Verilog into a `.bit` file for 36 device entries in 91 device and package pairs,
listed in `lib/open_spartan3.tsv`. It needs Python and Yosys only. No image has been loaded into a chip.

```
python scripts/open_spartan3.py --yosys YOSYS --device XC3S200-FT256 --top top \
    --source results/open-spartan3/top.v --pcf results/open-spartan3/xc3s200-ft256.pcf --out build
```

`--source` may repeat. A part may carry a speed grade (`XC3S200-4FT256`, or the order code `XC3S200-4FTG256C`). All
speed grades, temperature ranges and lead-free codes of a pair get the same image. Pins are `set_io PORT 5`, `P5` or
a ball such as `B3`. `--out` must not exist. On success it has `design.bit` and `summary.json`; on failure it is not
created and the exit status is 1.

| Family | Devices | Pairs |
|---|---|---|
| Spartan-3 | XC3S50, 200, 400, 1000, 1000L, 1500, 1500L, 2000, 4000, 4000L, 5000; XA3S50, 200, 400, 1000, 1500 | 49 |
| Spartan-3E | XC3S1600E, XA3S1600E | 5 |
| Spartan-3A | XC3S50A, 200A, 400A, 700A, 1400A; XA3S200A, 400A, 700A, 1400A | 21 |
| Spartan-3AN | XC3S50AN, 200AN, 400AN, 700AN, 1400AN | 8 |
| Spartan-3A DSP | XC3SD1800A, 3400A; XA3SD1800A, 3400A | 8 |

Each entry is a device of its own in the database. The XA and L entries have the die and the identification code
(IDCODE) of the XC device with the same number, so their images differ only in the part name in the file header.
Each AN device has an identification code of its own, and its images are not interchangeable with those of the A device.
The smaller Spartan-3E (100E, 250E, 500E, 1200E) are built by another route, `scripts/open_experimental_spartan.py`, and
are refused here. Their data is in the database, and the tests use them.
For an AN part this makes the configuration image only; it does not make a file for the internal flash memory.

## What is supported

- 4-input tables, carry chains, and flip-flops on either clock edge with clock enable and synchronous or
  asynchronous set or reset. The start value may differ from the reset value.
- The eight global clock buffers at the bottom and top of the die. A clock may come from a clock pin, an ordinary pin
  or logic. The other 16 buffers of Spartan-3E and the 3A families, which each serve half of the die, are not used.
- Input, output, three-state and bidirectional pins, 12 mA, slow, no pull resistor. The I/O standard is LVCMOS33
  (default) or LVCMOS25 for every pin, with `set_io -io_std LVCMOS25 PORT PIN` on each line or `--io-standard`.
  For Spartan-3A and 3A DSP, `set_vccaux 3.3` in the PCF or `--vccaux 3.3` says that the board supplies 3.3 V to
  VCCAUX (default 2.5); it changes the slew setting. For Spartan-3AN it is always 3.3 V.
- Block RAM and 18x18 multipliers, inferred from ordinary Verilog. See the next section.

Refused: latches, registers with both a set and a reset, combinational loops,
ports without a pin, outputs on pins that can only be inputs, other pin options, vendor cells written in the source
(`RAMB16_S1`, `MULT18X18` and so on), and designs that do not fit or route.

Not supported: table RAM and shift registers, clock managers, registers in the pads and double data rate, other I/O
standards, drive strengths and termination, start-up options, encryption, compressed images, multi-boot and readback.
The wide multiplexers F5 to F8 are not used: with them Yosys needed as many tables or more on all six designs tried
(for example 281 without and 558 with them). Unused pads get the pull-down that the vendor's tools give them.

There is no timing report. The database has names of speed grades, but no delays. Nothing here says how fast a
design can run, and clocks on ordinary wires can have a large skew.

## Block RAM and multipliers

A memory goes into block RAM if it is read on a clock edge and is large enough to be worth it. Other memories become
registers and tables. A memory may have start contents, one or two ports with a clock each, and per port an enable, a
write enable, a synchronous reset of the output to 0, and the old or the new data on the output during a write.

| Family | Bits per word | Clock edge |
|---|---|---|
| Spartan-3 | 1, 4, 9, 18, 36 | both ports either edge |
| Spartan-3E | 1, 2, 4, 9, 18, 36 | port A either edge, port B rising |
| Spartan-3A, 3AN | 1, 4, 9, 18, 36 | port A rising, port B either edge |
| Spartan-3A DSP | 4, 9, 18, 36 | rising |

The two ports of a RAM may have different widths, except that 1 and 2 bits do not go with the wider ones.

A product of 9 bits or more goes into a multiplier of 18 by 18 bits signed, or 17 by 17 unsigned. Larger products use
several. A register behind a product moves into the multiplier if it starts at 0, uses the rising edge, and has at most
an enable and a synchronous reset to 0. On Spartan-3A DSP only products with such a register use a DSP48A, and no
operand may be larger than one block takes; the other products become tables.

If a design needs more blocks than the device has, the build starts again with the smaller products in tables and then
with more memories in registers. On Spartan-3, 3E and 3A a multiplier shares input wires with the RAM beside it when that
RAM has a port of 36 bits; the placer keeps such pairs apart, and the build counts this as a lack of multipliers.

A setting is used only if the published images below use it. Left out for that reason:

- the write mode NO_CHANGE: in no image. Yosys builds this behaviour with tables around the RAM
- output start and reset values other than 0: one cell in one Spartan-3A image and six in Spartan-3E images, not checked
  against a source
- separate write enables for the bytes of a word: on one port of 36 bits in an XC3S700AN image, not checked against a
  source. Such a memory is split into several RAMs
- words of 2 bits outside Spartan-3E: on one Spartan-3A port, which has no data to write
- output registers in the RAM, and widths and clock edges that are not in the table above: in no image
- on the DSP48A: products without a register. In no image

The pre-adder, the adder, the cascades and the other registers of the DSP48A are not used either. Some images do use
the adder, but we have not worked on it.

## Checks in every build

The finished file is decoded again from its bytes: header, packets, checksums, identification code and frame
addresses. The decoder follows the switches back from each driven pad to a netlist. It refuses a wire with no driver
or with two, a slice in memory mode, and any bit that differs from an unused device and is not explained by a followed
wire or cell. The function of each decoded cell is then compared with the Yosys netlist for all values of its inputs,
and so are clocks, enables, resets, start values and pad settings. For each block RAM and multiplier all settings, the
contents, the wire on every pin, the clock edge and the registers that moved into it are compared. An unused block input
that is wired is refused. The file is written only if all of this holds.

The decoder and the writer share the database, the tile grid and the table of unused tiles. An error in those would
pass this check; the vendor files below are the check on them.

## What the vendor files show

`vendor_images.tsv` lists 274 published images from the vendor's tools, with address and SHA-256. They are not part of
this repository. They cover all 20 dies, the four small Spartan-3E included:

| Die | Images | Written again from the decoded frames |
|---|---|---|
| XC3S200, 400, 1000 | 4, 5, 14 | same bytes, 19 |
| XC3S50A, 200A, 400A, 700AN | 40, 6, 2, 6 | same bytes, all 54 |
| XC3S100E, 250E, 500E, 1200E | 54, 21, 88, 13 | same bytes, 172 |
| XC3S1600E | 5 | same bytes, 4 |
| XC3S2000, XC3S1400A, XC3SD1800A, XC3SD3400A | 2, 2, 3, 3 | decoded only, 9 are compressed, which the writer does not do |
| XC3S50, 1500, 4000, 5000 | 1, 2, 2, 1 | decoded only, see below |

The same bytes include start-up settings that we never set ourselves, which the check copies from the file.

16 images are debug images of empty devices from the regression folder of Torc, one for each of XC3S50, 200, 400, 1000,
1000L, 1500, 1500L, 2000, 4000, 4000L, 5000 and the five Spartan-3E. They name the address of every frame, in our order,
and have no bit outside the tiles that we expect. **For XC3S50, 1500, 4000 and 5000 they are the only images we found.**
So on these four dies the file format, the tile positions and the unused state are confirmed, but no wire or cell. All
their tile classes with wires or cells appear on other dies that were compared. XC3S4000, 4000L and 5000 were left out before,
because the unused state of one tile class (INT_DCM_S3_DUMMY) was not known. These images show it: all bits are 0. The class
is four tiles in the top and bottom rows of each of the three. No image shows its switches in use, so our router does not use
them, and a build that has a bit set there is refused.

The four XC3S1600E images with a design are two MicroBlaze systems of one project, two files each, with up to 11,244
tables, 9,214 registers, 34 block RAMs and 10 multipliers. They were decoded, not simulated.

266 of the 274 decode to a netlist with one driver on each wire. The other eight use registers in the pads that the decoder
refuses: latches in six Spartan-3E images, linked registers for double data rate in USRP N200 r4 and N210 r4. In four files
the checksum is switched off. Many images also have settings in logic tiles that the decoder counts but does not follow.
In our own images that is an error; in these it was not analysed.

`vendor_simulation.tsv` has 40 of these images whose source is published beside them. Each decoded netlist ran beside
that source with random inputs, 51,225,457 output bits compared:

- 37 have no difference. The largest is an XC3S400 game with 6,646 tables, 399 registers and 15 latches: 900,006
  bits, 65,448 output changes.
- 3 differ only in the first 21 to 28 clock cycles, before their first reset. The source gives those registers no start value.
- The game has three registers without a start value. The comparison used the values in the image.
- Only 18 of the 40 had half of their outputs or more at both levels. The rest divide their clock by up to 24 million and
  hardly moved in the time simulated, so they show little.
- 18 are for XC3S50A, 2 for XC3S700AN, 1 for XC3S400, 2 for XC3S1000, 8 for XC3S100E, 3 for XC3S250E, 3 for XC3S500E and
  3 for XC3S1200E. The outputs of the two XC3S1000 designs did not move, so the XC3S400 game is the only such evidence
  for the older Spartan-3 dies. There is none for XC3S1600E.
- Two XC3S500E images (`256dc289cbd5`, `706c63a2a00f`) hold the IDEA cipher, with 6 and 1 multipliers. Each got a key and
  a block through its serial port. The first gave the published answer to the published example (11FB ED2B 0198 6DE5), the
  second the answer that a separate program calculates. This checks the multipliers of the vendor's images as well.

For the 17 Spartan-3E designs the source went through GHDL (VHDL only) and Yosys first, which set registers without a start
value to 0. Six more were tried and are not counted: two whose pin file does not name all ports, so that inputs were left
open or without effect and the outputs differed; one that uses shift registers in tables, for which we have no model; and
three whose published sources our tools did not accept as they are.

This comparison found one error in the decoder, now corrected: a latch is open while its clock pin is low. The writer
makes no latches. It was run by hand and is not part of the test file.

### Spartan-3E images of the other route

The Silinx tools write Spartan-3E images with other code and another data source. Seven images that they built from the
designs of the test file, for XC3S100E, 250E, 500E and 1200E, were read by our decoder and ran beside their sources: 64,000
comparisons, no difference. Among them are one with a block RAM of 36 bits, one with eight multipliers and one with both.
Each has 2 to 43 logic tiles with settings that the decoder does not follow. An eighth build, for XC3S1200E, did not
finish within 110 seconds and was not repeated. This was run by hand as well.

### Block RAM and multipliers in these files

63 of the 266 decoded images use them. They have 1,257 RAM ports of these widths:

| | 1 bit | 2 | 4 | 9 | 18 | 36 |
|---|---|---|---|---|---|---|
| Spartan-3 | 33 | | 16 | 56 | 43 | 18 |
| Spartan-3E | 88 | 330 | 43 | 20 | 44 | 80 |
| Spartan-3A, 3AN | 9 | 1 | 18 | 45 | 47 | 38 |
| Spartan-3A DSP | | | 64 | 32 | 112 | 120 |

- Address and output pins are wired as we wire them on all 1,257 ports. Outside Spartan-3E, where this was not counted, the
  data pins are on all 428 ports that can write, apart from the wires that a RAM shares with the multiplier beside it.
- Both write modes, new data first and old data first, are on ports that write in all four families.
- The images with most of them: XC3S2000 `79470462f3a1` (34 RAMs, 31 multipliers), XC3S1400A `c893066ad1ed` (31, 20)
  and `ad293da7316e` (25, 18), XC3S700AN `e29ac7fa4729` (16, 9), XC3S200 `d653dd7f78cb` (10, 8), and XC3SD1800A
  `936d8ce55c6e` and XC3SD3400A `9f84be1c4ca4` (41 RAMs, 30 DSP48A each). The names are the first digits of the SHA-256
  in `vendor_images.tsv`.
- Contents: two images have published memory files, and the decoded contents equal them. `d70c4a00dbd5` (XC3S50A) holds
  1,232 words of 3 bits in three RAMs of 1 bit; `7cda2263ce66` (XC3S400) holds 256 words of 16 bits in a RAM of 36
  bits. For the other widths the order of the bits follows the database only.
- Multipliers of Spartan-3 and 3A: 72 with the output register and 15 without. The enable is wired in 26 of the 72, the reset in 69.
- Spartan-3E: 328 RAMs and 98 multipliers, 54 of these with the output register and 44 without. Port A uses the falling
  edge once, port B never, so we do not use it there.
- DSP48A: 120, all with the register behind the multiplier. Its enable is wired in 40, its reset in 112. None is used
  without that register.

These images show which settings the vendor's tools write. Apart from the multipliers of the two IDEA images, none of them
was simulated with its blocks beside its source, so what a block does with a setting comes from the public description of the part, not from an image.

### Unknown bits

Four bits have no meaning in the database and are set in some images only: bit 142 of the pad tile IOB_S3A_W4 and bit 2830
of the clock tile CLK_W_S3A, in the two r4 images, and bits 281 and 346 of the pad tile IOB_S3E_W4, in six Spartan-3E
images, four of them for XC3S1600E. We leave them as in all other images.

## Data

Tile bits, wires, frame order and package pins come from Project Combine, `databases/spartan3.txt` at
`234343d23e737e57f2727630e19008b509d7d522`, licence 0BSD, SHA-256
`40802d9fa2c64a7b30911fe4a8246aaf443c43d5e383cba16dc788ad05983131`. To rebuild the tables:

```
python scripts/open_spartan3_tables.py [--database spartan3.txt] [--references FOLDER]
```

`lib/open_spartan3_blank.tsv` holds the bits of unused tiles, measured on the 274 images. So these images do not
independently confirm the unused tiles; they do confirm wires, cells and the file format.

## Tests

`tests/nextpnr/test_open_spartan3.py`, 2026-12-24, all passing:

- `sweep.csv` (`--sweep`, 187 builds, about 7 minutes with three processes): two designs for each of the 91 pairs. One
  uses all bonded I/O pads, 26,248 in all, in four clock domains; the other a block RAM and a multiplier. Five more
  designs fill XC3S50A to 92 %, XC3S1000 to 42 %, XC3S2000 to 24 % and XC3S5000 to 15 % of the slices, and use all 84
  block RAMs and 83 of the 84 DSP48A of XC3SD1800A. Each decoded image ran beside its source in Icarus Verilog with random
  inputs, 1,167,600 comparisons in all, with no difference. The new placement for large designs changed one of the 185 images
  published before, the one for XC3S1000 at 42 %. The other 184 are the same, byte for byte.
- The default run, 134 checks, about four minutes with three processes: random frames written and read for all 36 entries
  and the 8 of the small Spartan-3E, 868 damaged files refused, 28 kinds of unsupported input refused with no output left
  behind and an existing output folder left alone, 48 designs built and simulated, and 420 flipped bits, 240 of them in a
  design with a block RAM and a multiplier. The small Spartan-3E are test devices here: XC3S100E, 250E and 500E.
- With `--vendor FOLDER`, 274 more checks: all files of `vendor_images.tsv` are read, the 249 that are neither compressed nor
  debug images give the same bytes again, and two of them have the published memory contents.
- By hand, larger designs: all 36 block RAMs and 35 of the 36 multipliers of XC3S1600E, and 33 % of its slices.
- By hand, 360 random single-bit changes in the settings and wires around a block RAM and a multiplier, with correct
  checksums, on XC3S50, XC3S50A and XC3SD1800A: 329 were refused, 31 behaved the same in simulation. Bits of the
  memory contents were not part of this; every build compares those with the netlist.
- By hand, before block RAM was added, 1,400 random single-bit changes in other tiles on XC3S50, XC3S50A and XC3S200A:
  1,328 were refused. 72 keep the function: one gives the same netlist, the others behaved the same in simulation.

`top.v` and `blocks.v` have the same ports, so both go with the pin files in this folder. With Yosys as shipped with
this project they give:

| Part | Bytes | Source | SHA-256 of `design.bit` |
|---|---|---|---|
| XC3S200-FT256 | 131,017 | `top.v` | `d875e1705a6e1ce87f00d40da9083c75e1addbfe59d5c5e08775fc44fc83abe6` |
| | | `blocks.v` | `149a3cbaea30b045760811c2bb63074567be2346fdc6cc9f0b8950598bb99b9d` |
| XC3S5000-FG900 | 1,659,058 | `top.v` | `6df5aa743478a3fb6e8c106b58d7cdc3c928fdeff17a3232a3c6124a7e28ee4c` |
| | | `blocks.v` | `0ca651ebec497ddf8c734e5e2e096b247719578f364021477b540e9650be2def` |
| XC3S1600E-FG320 | 746,279 | `top.v` | `f8210c142a0237d4870d7fff5c6331dcdbbe0e2bc62a963d9ac45538cfaa4353` |
| | | `blocks.v` | `0abda20105560628dab277eeb355720cf466b1176bb126c03f587d242bfa157a` |
| XC3S50AN-TQG144 | 54,731 | `top.v` | `9d3df103f9eb52ce504f085b03b272230c4fefafe1b78cb8f2c06a4a22030fad` |
| | | `blocks.v` | `5af16c77ecb8d94fd4e87bab3bfdd223fc557ee4ce18a99db72b025340497bfc` |
| XC3S700A-FG484 | 341,646 | `top.v` | `4bd3a1af54f61d0a3e1fa69ca8e79cfa4409419b1a4b59cd71dd29dd7bf73a3d` |
| | | `blocks.v` | `ff3c0bd511dc00d99e9a2e26f7a4e9d4c5bb142d7f4d7b041f64c65f4a27399d` |
| XC3SD1800A-CS484 | 1,024,728 | `top.v` | `c6a456622b627d9d3fd23f1728c366ab5bdfa73103adbfbe84c3b1636acbbfcf` |
| | | `blocks.v` | `fdf90662595c6469ef5b25f0f5c304ed00fdf21a121f198370ddf870786b07bd` |

`summary.json` counts them as `block_rams` and `multipliers`; `blocks.v` has one of each on all six parts.

### Time

A small design takes 3 to 6 seconds, most of it Yosys. Seconds for a whole build with all checks, on a computer that was
also doing other work. Before and after are the versions of 2026-12-24 without and with the new placement for large designs:

| Design | Part, slices used | Before | After | Routing alone, before and after | Wires before and after |
|---|---|---|---|---|---|
| `top.v` (3 runs) | XC3S200, 8 | 3.3 | 2.9 | 0.04, 0.04 | 221, 221 |
| `blocks.v` (3 runs) | XC3S1600E, 13 | 4.2 | 4.7 | 0.08, 0.09 | 522, 522 |
| 60 stages (3 runs) | XC3S1000, 1,958 of 7,680 | 19.3 | 13.4 | 6.9, 3.9 | 37,254, 33,033 |
| 150 stages | XC3S1600E, 4,883 of 14,752 | 95 | 36 | 69, 13 | 103,514, 83,044 |
| 150 stages (after: 3 runs) | XC3S2000, 4,883 of 20,480 | stopped after 600 | 38 | not finished, 15 | none, 83,369 |
| 150 stages (after: 3 runs) | XC3S5000, 4,883 of 33,280 | stopped after 600 | 38 | not finished, 14 | none, 82,539 |
| three PicoRV32 processors | XC3S2000, 4,513 of 20,480 | 98 | 46 | 56, 11 | 101,570, 81,532 |
| 200 stages | XC3S1000, 6,408 of 7,680 | stopped | 42 | not finished after 45, 17 | none, 111,198 |

With 3 runs the number is the median. The images of the two small designs are the same before and after; their times differ
by chance. A stage is 64 registers and an adder of 32 bits; the processors are PicoRV32 with registers in slices. Twice as
large, without Yosys and the checks: 300 stages on XC3S5000 (9,758 slices) took 42 seconds for placement and routing, six
processors on XC3S2000 (9,031 slices) 49.

What was wrong: the placer moved single slices at random from a start near the middle. For 5,000 slices it stopped long
before the nets were short: 119,000 tiles of net length on XC3S2000. With four times the moves it was 80,000, and the same
router finished. So the placement was the problem, not the router.

What changed, for designs of 1,500 slices or more:

- The first placement comes from equations that pull connected slices together, in turns with a step that spreads them so that
  no part of the device is too full. It takes 2 to 5 seconds and gives 39,000 tiles for the same design. Random moves over
  short distances then bring it to 36,000.
- If the nets are long for the area, as in a random network, the slices are spread further. A random network of 2,500 cells on
  XC3S2000 was still in routing after 50 seconds without this step, and needs 10 with it.
- Smaller designs are placed as before, so their images are the same.

The router was rewritten earlier on the same day. That took routing alone from 31 to 11 seconds for 42 % of XC3S1000, and from
2.7 to 1.3 for 92 % of XC3S50A.

The search for wires is now limited for designs of every size: 4,000,000 steps and 100 more for each connection, about one
minute for a small design that is far too dense. Then the build stops with the message `the design does not route: too many
wires in one place`. If only a few conflicts are left at that point, it tries up to two other placements first. A random
network that needs 93 % of XC3S200 was refused after 122 seconds, Yosys included.

None of this shows that our images work in a chip.
