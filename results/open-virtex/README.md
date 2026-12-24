# Xilinx Spartan-II, Spartan-IIE and Virtex

`scripts/open_virtex.py` turns Verilog into a `.bit` file for 16 devices in 60 device and package pairs, listed in
`lib/open_virtex.tsv`. It needs Python and Yosys only. No image has been loaded into a chip.

```
python scripts/open_virtex.py --yosys YOSYS --device XC2S50-TQ144 --top top \
    --source results/open-virtex/top.v --pcf results/open-virtex/xc2s50-tq144.pcf --out build
```

`--source` may repeat. A part may carry a speed grade (`XC2S50-5TQ144`, or the order code `XC2S50-5TQ144C`). All
speed grades and temperature ranges of a pair get the same image. Pins are `set_io PORT 5`, `P5` or a ball such as
`B3`. `--out` must not exist. On success it has `design.bit` and `summary.json`; on failure it is not created and
the exit status is 1.

| Family | Devices | Pairs |
|---|---|---|
| Spartan-II | XC2S15, 30, 50, 100, 150, 200 | 20 |
| Spartan-IIE | XC2S50E, 100E, 150E, 200E, 300E | 16 |
| Virtex | XCV50, 100, 150, 200, 300 | 24 |

## What is supported

- 4-input tables, carry chains of any length, and flip-flops on either clock edge with clock enable and synchronous
  or asynchronous set or reset. The start value may differ from the reset value.
- The four global clock buffers. A clock may come from a clock pin, an ordinary pin or logic. If a design has more
  than four clocks, those with the fewest registers use ordinary wires.
- Input, output, three-state and bidirectional pins, all LVTTL, 12 mA, slow. Clock pins are inputs only.

Memories are built from flip-flops. Refused: latches, registers with both an asynchronous set and an asynchronous
reset, combinational loops, ports without a pin, other pin options, and designs that do not fit or do not route.

Not supported: block RAM, table RAM and shift registers, delay-locked loops, registers
in the pads, the wide multiplexers F5 and F6, other I/O standards, start-up options, encryption and readback.
Unused pads keep the pull-down that the vendor's tools give them.
Three-state buses inside the design are built as logic, not on the three-state lines of the chip.

There is no timing report. The database has names of speed grades, but no delays. Nothing here says how fast a
design can run, and clocks on ordinary wires can have a large skew.

## Checks in every build

The finished file is decoded again from its bytes: header, packets, both checksums, frame addresses and padding.
The decoder follows the switches back from each driven pad to a netlist. It refuses a wire with no driver or with
two, and any bit that differs from an unused device and is not explained by a followed wire or cell. The function
of each decoded cell is then compared with the Yosys netlist for all values of its inputs, and so are clocks,
enables, resets, start values and pad settings. The file is written only if all of this holds.

The decoder and the writer share the database, the tile grid and the table of unused tiles. An error in those would
pass this check; the vendor files below are the check on them.

## Not listed

Virtex-E, XCV400 to XCV1000, XC2S400E and XC2S600E have clock tiles that are in none of the published images we
found. The database gives the meaning of their bits, but not the value the vendor writes into an unused tile.

## Data

Tile bits, wires, frame order and package pins come from Project Combine, `databases/virtex.txt` at
`234343d23e737e57f2727630e19008b509d7d522`, licence 0BSD, SHA-256
`387f599c1b3bcf4f8e18010594caa983392bd313d9531ac667f27c9afb81ad27`. To rebuild the tables:

```
python scripts/open_virtex_tables.py [--database virtex.txt] [--references FOLDER]
```

`lib/open_virtex_blank.tsv` holds the bits of unused tiles. They were measured on 41 `.bit` files from the project
archives of `github.com/xesscorp/xesscorp.github.io` at `094cba208af437f5788be54b4f9acb94f6a1d509`
(`static/media/projects`): XC2S50, XC2S100, XC2S200, XC2S300E, XCV100 and XCV300. Those files are not part of this
repository. The other ten devices use the same tile classes and contributed nothing to this table. XC2S30 is compared below.

## Tests

`tests/nextpnr/test_open_virtex.py`, 2026-12-24, all passing:

- `sweep.csv`: one design for each of the 60 pairs. Together they use all 10,491 bonded I/O and clock pads, in four
  clock domains. Two more designs fill XC2S50 to 84 % and XC2S200 to 63 % of the slices. Each decoded image ran beside
  its source in Icarus Verilog with random inputs, 222,000 comparisons in all, with no difference.
- Seven smaller designs on five devices, with long carry chains, five clocks, a multiplier, a bus, a divided clock, a
  clock on an ordinary pin, and start values that differ from the reset value.
- Every one of the 2,878 bits that the readback of a small XC2S15 design looks at was flipped, one at a time, with correct
  checksums. 2,834 changes were refused. 44 keep the function: 42 give the same netlist through another wire of the
  same net, and 2 were simulated. 420 random flips on XC2S15 and XC2S50E were all refused.
- 640 damaged files, 40 for each device, and 16 kinds of unsupported input were refused. No output was left behind.

What the published vendor files show:

- All 41 decode with correct checksums, one driver on each followed wire and no undefined setting. Writing the
  decoded frames again gives the same bytes for 40. The other one sets the control register, which we leave at 0.
- The two XC2S30 images of `github.com/kekyo/Spartan2Bone` at `60de001ced6f5087f4d1cf298ebf7de18fb15cc9`, not used for
  the table of unused tiles, also give the same bytes. Their pads match the published pin file. Their decoded netlists
  ran beside the published Verilog with no difference: LedBrink for 9,000,000 clocks and FizzBuzz for 80,000,000, with 39
  output changes. FizzBuzz leaves two counters without a start value; the comparison used the one in the image.

The configuration data of all six Spartan-II devices has the length that DS001-2 states, 197,696 bits for XC2S15 to
1,335,840 for XC2S200.

Designs of 1,500 slices or more get a better first placement since 2026-12-24, described in the
[Spartan-3 README](../open-spartan3/README.md#time). A design of 1,958 slices on XCV300-FG456 needs 47,877 wires instead of
51,290; its time did not change much. The 62 images of the sweep are unchanged. A design with too many wires in one place is
now refused after a limited search.

None of this shows that our own images work in a chip. No published image was compared for nine of the 16 devices.
The XC2S30 comparison was run by hand and is not part of the test file. A set or reset that forces the opposite of the
start value uses the slice input BY as the Spartan-II data sheet describes (DS001-2, part on the CLB slice). Vendor images
use it too, but none of those was compared with its source.
