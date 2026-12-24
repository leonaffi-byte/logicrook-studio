# Vendor-free Spartan-6 bitstreams

The [catalog](../../lib/open_spartan6.tsv) has 91 model and package pairs of 29
models: LX25, LX25T, LX45T, LX75, LX75T, LX100, LX100T, LX150 and LX150T with
their XA and XQ versions, and the low-power LX4L to LX150L. Each pair has a
[counter build](sweep.csv) made through the command line, read back from the
file and simulated beside its source. LX4, LX9, LX16 and LX45 already have the
[older route](../open-spartan/README.md). They are not in the catalog, but the
driver accepts them and the tests use them.

**Unverified on hardware.** Nothing here checks timing, board wiring, supply
voltages or speed grades. The PCF files are examples, not board files.

## Build

Python 3.12 or later, from the repository root, into a folder that does not exist.

```
python -I -B scripts/open_spartan6.py --device XC6SLX25-FTG256 --source results/open-spartan6/top.v --pcf results/open-spartan6/xc6slx25-ftg256.pcf --top top --yosys YOSYS --out s6-top
python -I -B scripts/open_spartan6.py --device XC6SLX150T-FGG900 --source results/open-spartan6/regs.v --pcf results/open-spartan6/regs.pcf --top regs --yosys YOSYS --out s6-regs
python -I -B scripts/open_spartan6.py --device XC6SLX75-CSG484 --source results/open-spartan6/wide.v --pcf results/open-spartan6/wide.pcf --top wide --yosys YOSYS --out s6-wide
python -I -B scripts/open_spartan6.py --device XA6SLX100-FGG484 --source results/open-spartan6/clocks.v --pcf results/open-spartan6/clocks.pcf --top clocks --yosys YOSYS --out s6-clocks
python -I -B scripts/open_spartan6.py --device XC6SLX25T-CSG324 --source results/open-virtex5/blocks.v --pcf results/open-spartan6/blocks.pcf --top top --yosys YOSYS --out s6-blocks
```

The last one uses a block RAM and a multiplier. Its source is shared with other
families.

[sweep.csv](sweep.csv) lists the expected SHA-256 of `design.bit` for these and
for `top.v` with the PCF of every pair. The hashes hold for the Yosys of this
repository. Another Yosys version may map the logic differently.

Every port bit needs one line `set_io [-io_std STANDARD] PORT BALL`. The
standard is LVCMOS33 (default) or LVCMOS25, the same for all pads. Repeat
`--source` for more files. The driver writes `design.bit` and `summary.json`
only after the readback has passed. A refused build returns 1 and leaves no
output folder.

Ship these files together

- `scripts/open_spartan6.py`
- `scripts/open_spartan6_blocks.py`
- `scripts/open_spartan6_check.py`
- `scripts/open_spartan6_codec.py`
- `scripts/open_spartan6_pack.py`
- `scripts/open_spartan6_route.py`
- `scripts/open_tristate.py` (shared with other families)
- `lib/open_spartan6.json.gz`
- `lib/open_spartan6.tsv`

`scripts/open_spartan6_tables.py` is only needed to regenerate the two data files.

## What works

- LUT1 to LUT6, and CARRY4 chains of any length that fit in a column
- FDRE, FDSE, FDCE, FDPE on both clock edges, with clock enable
- Inputs, outputs, tri-state and bidirectional pins, 12 mA, slow slew rate
- Up to 16 global clocks from global clock pads
- Up to 6000 cells
- Block RAM and multipliers, see below

One bit of a Spartan-6 register holds both its start value and its set or reset
value (UG384). Yosys moves a synchronous reset into a table where the two differ.
An asynchronous reset with another start value is refused.

### Block RAM

A memory becomes a block RAM when its read data goes straight into a register and
it has more than 128 bits, or more than about 8000 bits if nothing writes it. Other
memories stay in slices, where a large one soon runs out of cells or wires. Each
block RAM is a whole RAMB16BWER of 18 Kbit.

- One port, one write and one read port, or two full ports
- Data widths 1, 2, 4, 9, 18 and 36 per port, also different ones on both ports.
  Larger memories take several blocks.
- Start contents in every bit, also from `$readmemh`. `fpgaflow` and
  Studio find a file beside the source. If you call this script yourself, give an
  absolute path, because Yosys runs in a temporary folder.
- Clock enable, and a write enable for each 9-bit byte
- A read during a write of the same port returns the old or the new data
  (READ_FIRST or WRITE_FIRST).
- One clock for both ports, or two independent clocks

When both ports meet at one address, the RAM only defines the result if the
writing port is READ_FIRST and both share a clock. Yosys knows this. It picks
READ_FIRST or adds logic if the source needs a certain result. READ_FIRST is
never used with two clocks. With two clocks, a read at the moment of a write to
the same address is undefined in the chip.

### Multipliers

A product with a result of at least 9 bits uses the 18 x 18 signed multiplier of a
DSP48A1. That covers signed factors up to 18 bits and unsigned ones up to 17 bits.
Wider products use several, joined in slices. Registers around a product,
pre-adders and accumulators also stay in slices.

### When the blocks run out

If a design needs more blocks than the device has, the smallest memories and the
narrowest products move to slices, step by step. A design whose remaining
memories cannot fit into 6000 cells is refused at once.

### Not supported

Everything else is refused with a message: latches, distributed RAM and shift
registers in tables (SRL), block RAM and DSP48A1 cells written by hand, memories
on the falling clock edge, FIFO, PLL, DCM, clocks from logic or ordinary pins,
clock pads that are also data, two clock pads of the same global buffer (an east
and a north pad, or a west and a south pad, can collide), other I/O standards,
differential pairs, pull resistors and location attributes. The 9 Kbit RAMB8BWER
is not used, because ISE itself warns that its start contents can be wrong. Wide
multiplexers use tables instead of MUXF7 and MUXF8.

Very dense designs can run out of wires. The router then stops after a fixed
number of steps, about a minute, with a message. A random network of 1900
registers fits an LX9L, one of 2900 does not.

Devices with all blocks in use were built for the LX4, LX9, LX25T and LX45L.

Things to know before trying a board

- Outputs use the drive codes that ISE writes with its default VCCAUX of 2.5 V.
  With 3.3 V on VCCAUX the low side drives harder than 12 mA.
- Unused pads keep the pull-down that is the default of the image format.
- XC, XA and XQ versions of a model have the same IDCODE and the same part name
  in the file, as in ISE. Their images are identical where the pins are the same.

## Evidence

**Data.** Devices, pins, IDCODEs, switches and settings come from
[Project Combine](https://github.com/prjunnamed/prjcombine) `spartan6.txt` at
revision `234343d23e737e57f2727630e19008b509d7d522` (0BSD), SHA-256
`013c6f0d3a3b7c1be6a345e522f8e0ad1f23ae1d5627b40c89dfb066358e46d9`.
`open_spartan6_tables.py` checks that hash and writes the data files. The frame
order and wire geometry follow the Rust sources of the same revision.

**Published images.** [references.csv](references.csv) lists 42 files from other
people's repositories with commit and SHA-256. None is stored here.

- 40 of them are taken apart into settings and rebuilt byte by byte, including
  both checksums. The other two are compressed, which the codec refuses.
- The 18 images with a design have 4.03 million active switches. All have a known
  code and lead back to a cell output, a constant or another active switch, except
  28 that read an open input. ISE uses those as a constant 1.
- Pad, carry, register and clock settings were compared with images whose
  constraints are published (LX25, LX45T, LX100 and LX150 boards).

| Models | Published images |
|---|---|
| LX25, LX45T, LX75, LX100, LX150 | With a design and without |
| LX25T, LX75T, LX100T, LX150T, all L models | Only without a design |
| All XA and XQ models | None. They share the chip data and IDCODE of the XC models |

**Block RAM and multipliers.**

- Seven of the published ISE designs hold 162 block RAMs with both halves in use.
  In 142 every setting is the one this driver writes. The other 20 differ only
  where their source says so: the output reset is off, or the clock of a port
  without data is connected.
- `hello_lx25.bit` and `hello_lx9.bit` hold a character table whose
  [source](https://github.com/Giako68/Hello) gives all 18432 bits. The decoder
  finds exactly these bits. This confirms the bit order for ports up to 18 bits.
- Silinx measured the RAMB16BWER and DSP48A1 on the LX9, LX16 and LX45 on its own.
  All 168 combinations of width and mode, both contents layouts (with and without
  a 36-bit port) and the multiplier settings agree with it bit by bit. No
  published image here uses a DSP48A1, and none has known contents next to a
  36-bit port, so for these two Silinx is the only independent source.
- The numbers of blocks agree with the data sheet (DS160) for every model.
- Two delay settings of the block RAM have another value on the L models. That
  value comes from Project Combine alone.

**Older route.** 36 images that Silinx built for LX9, LX16 and LX45 (XC and XA)
are rebuilt byte by byte too. Silinx uses other data and other code.

**Readback of each build.** The finished file is decoded, and pads, tables,
registers, carry chains, block RAMs with their contents, multipliers, clocks and
routes are rebuilt from the bits alone. They are compared with the netlist, and
every set bit has to belong to one of them. The readback uses the same database as
the writer.

**Second decoder.** `scripts/open_spartan_decode.py` was written before this
driver and shares no code with it, but it uses the same database. It knows
every bit in the twelve sample images. On devices without transceiver holes it
also traces every connection to the same source.

**Simulation.** The logic found in each image runs beside its source with 2000
random steps. A result that the block RAM does not define becomes unknown in this
model and fails the comparison.

## Tests

```
python -I -B tests/nextpnr/test_open_spartan6.py --yosys YOSYS --iverilog IVERILOG --vvp VVP
```

The normal run takes about a minute with four processes. It builds and simulates
28 images, flips setting bits and unused bits, damages files in other ways and
checks the refusals. Eleven of the images hold memories with random start
contents, on ten models. Together they cover every width, both write modes, and one
or two clocks. Planted errors in block RAMs and multipliers cover settings, routes,
contents, and complete images of a slightly different netlist. Options add more

- `--database spartan6.txt` regenerates the data files and asks the second decoder
- `--vendor FOLDER` checks the files of `references.csv`
- `--silinx FOLDER` checks `PART/out/design.bit` of the older route
- `--silinx-tables FOLDER` compares blocks with `bitdb/s6/xc6slx*-hard.json` of Silinx
- `--every-bit` flips every setting bit of two images
- `--scale` builds large designs, nearly full small devices and devices full of blocks
- `--sweep` builds every pair, `--all-clocks` also routes all clock pads of each
- `--csv FILE` stores the sweep, otherwise it has to match `sweep.csv`

## Build time

On the largest device, the XC6SLX150T, the counter takes about 3 s, a shift
register of 5900 stages 4 to 6 s and a random network of 5800 cells 15 to 20 s.
Yosys takes a third or more of that. The Python process stays below 200 MB.

[clocks.csv](clocks.csv) lists the global clock pads of each pair.
