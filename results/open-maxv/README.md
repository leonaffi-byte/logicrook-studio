# MAX V and MAX II images without Quartus

`scripts/open_maxv.py` turns Verilog or SystemVerilog and a pin list into a
`.pof` image. It uses Yosys, Icarus Verilog and public fuse tables, and no
vendor software.

**No image from this flow has been programmed into a real chip.** Timing is an
estimate from handbook figures. Hold time is not checked.

## Use

    python scripts/open_maxv.py --device 5M240ZT100C5 --top counter \
        --source results/open-maxv/counter.v --pins results/open-maxv/counter.pins \
        --out build/counter --toolchain /path/to/tools

- `--source` can be repeated.
- `--out` must not exist yet.
- `--toolchain` is a folder with `yosys` (or `fpgaflow-synth`), its ABC,
  `iverilog` and `vvp`. Leave it out if they are on `PATH`.
- The pin file has one `port pin` pair per line. Every port bit needs a pin.
- `--freq MHZ` sets a clock target. A design whose estimate is slower is refused.

The output folder gets `design.pof` and `summary.json`, which holds the device
and the image's SHA-256. If any check fails, no output folder is written.

To read an image back as Verilog:

    python scripts/open_maxv_image.py design.pof --verilog readback.v

## Coverage

`lib/open_maxv.tsv` lists 138 accepted software part codes. There are 78 MAX V
(C4, C5, I5 and nine A5) and 60 MAX II (C3, C4, C5, I5 and four A5).
[The part list](parts.tsv) records a source for each code. [The sweep](sweep.tsv)
records 521 passing builds. All 138 codes built the counter, mixed and latch
designs. The 107 codes with enough pins and cells also built the arithmetic
design with 60 carry cells.

[Altera TB-088, table 3](https://docs.altera.com/api/khub/documents/OB1YduJS64k6zO55LMRJPw/content#page=7)
lists the software codes for all 14 industrial MAX II packages. The
[ASSET support matrix](https://www.asset-intertech.com/wp-content/uploads/2023/08/FFP_FPGA_Support_matrix.pdf#page=41)
lists the nine MAX V A5 codes. Altera's
[PCN1705](https://docs.altera.com/api/khub/documents/6M~dmzBwX~tZs4XINtnbMA/content)
lists the four MAX II A5 codes. The additional grades use existing package maps.
No independent A5 reference image was available. Passing the software tests
does not certify operation at a particular temperature.

All grades of a package use the same pins and fuse tables. Only the name in the
image differs. The Quartus images for C3, C4, C5 and I5 parts all fit those
tables. The speed grade selects the delays for the timing estimate.

The following codes are outside the tested list.

- MAX IIG and MAX IIZ. The handbook says MAX IIG has the same pin-outs.
- Other A5 combinations.
- Codes with the lead-free `N` ending. Use the same code without the `N`.

The fitter handles logic, carry chains, registers with either clock edge, clock enables,
asynchronous clear, preset or both, latches, start values, and output, tri-state
and bidirectional pins.

Adders, counters and comparators of 4 bits or more can use the carry chain.
Chains are split every 32 bits. Groups of 4 or more registers can share a
hardware clock enable. The fitter maps each design with and without both, and
takes the smallest result that fits. `arith.v` needs 77 logic cells this way
and 135 with plain LUTs.

Shift registers can connect directly inside a ten-cell LAB. The fitter groups
five to ten consecutive stages with matching controls, then checks whether a
middle stage can use its LUT for independent logic. An external tap on that
register keeps its output selectors. A second mapping keeps ordinary routing
available when a chain cannot fit. This uses the layout in the upstream
[register-chain experiment](https://github.com/emtenet/max-v-fuse-map/blob/162c6a72b1be12fcdf7d6bf4621f495b3c45b0cb/experiments/src/lc_register_chain_experiment.erl).

[The 40-stage shift example](shift.v) uses [these pins](shift.pins) on the
5M40ZE64A5. With ordinary routes it takes 44 cells. With 36 direct links and
four independent LUTs beside registers it takes 40. The regression also maps
the example to EPM240T100I5 and breaks a chain fuse on each device. Both
correct images passed the proof and 9,000 vectors, and both changes were detected.

    python scripts/open_maxv.py --device 5M40ZE64A5 --top shift \
        --source results/open-maxv/shift.v --pins results/open-maxv/shift.pins \
        --out build/shift --toolchain /path/to/tools

**Latches and registers with set and clear.** The chip has neither. A latch is a
LUT that reads its own output. A register with both set and clear becomes two
registers, a latch and a selector, so each bit takes about four cells. Neither has
a defined value at power-up, so one with an initial value is refused. The setup
and hold time of latches is not checked. [This example](latch.v) with
[these pins](latch.pins) has four plain latches, one with a reset, and five
registers with set and clear. It takes 36 cells.

Synchronous load and clear are built from LUTs. The user flash block and its
oscillator remain unsupported. The public tables name their connections on all four
dies, but only two public images, both for the smallest die, could confirm them.

## Timing

`summary.json` gives `estimated_mhz` and a `timing` section for the routed design:
register to register, setup, clock to output, pin to pin, and the slowest path.
Delays are worst-case figures of the part's speed grade:

| Family | Source | SHA-256 |
|---|---|---|
| MAX II | Handbook chapter MII51005, August 2009, tables 5-15, 5-16, 5-22 to 5-26, 5-31 | `11ae3b5531ef04e1f384c6f53cb79eae8495445edb845a4a098146499ab4830b` |
| MAX V | Handbook, May 2011, tables 3-18, 3-19, 3-25 to 3-31, 3-36 | `2ae47a9d1476fffb22421b991bac59c06b9a93de2d4770d709123914be298dbc` |

The handbooks do not cover everything a routed design uses. The estimate treats
those parts like this:

- Every wire segment is charged in full, however far along it a signal leaves.
- The carry chain has no printed delay. The figure used is what the published
  16-bit counter speed leaves for each step.
- The global clock delay is printed for the smallest device. Larger devices add the
  difference between the published clock-to-output limits.
- No result is better than the published limits: 304 MHz, tPD1, tSU and tCO.

Clock skew inside the global network is not published and not counted. Compared
with Quartus on the same design, the estimate can be off in either direction. No
such comparison was made.

Placement and routing use the same delays. Up to twelve placements of the smallest
mapping are tried, and the fastest is kept. The table compares the previous fitter
with this one, both measured with the present timing model.

| Design | Clock MHz | Setup ns | Clock to output ns | Pin to pin ns |
|---|---|---|---|---|
| counter, 5M240Z C5 | 140.27, 140.27 | 20.5, 15.1 | 33.8, 25.9 | 34.9, 27.4 |
| mixed, 5M240Z C5 | 86.87, 86.87 | 9.1, 7.1 | 41.7, 34.6 | 18.1, 19.5 |
| arith, 5M240Z C5 | 33.89, 41.53 | 12.1, 11.4 | 27.3, 21.9 | 31.8, 30.6 |
| crc, 5M240Z C5 | 13.71, 18.78 | 36.9, 42.4 | 19.8, 16.9 | none |
| counter, EPM240 C5 | 287.19, 287.19 | 7.7, 5.8 | 14.2, 11.4 | 14.5, 10.6 |
| mixed, EPM240 C5 | 261.03, 261.03 | 3.2, 2.7 | 17.1, 13.4 | 8.9, 9.4 |
| arith, EPM240 C5 | 99.89, 126.17 | 6.8, 6.8 | 12.6, 12.3 | 14.1, 14.5 |
| crc, EPM240 C5 | 39.92, 50.24 | 12.2, 12.1 | 9.8, 9.3 | none |

## How full a chip can get

Routing uses only the connections in the public tables, so a very full design may
not route. `--fill` builds a design with registers, logic and adders that fills a
given share of each die, with all checks. A result depends on the design.

| Die | Fullest design that passed | Smallest that failed |
|---|---|---|
| EPM240 | 161 of 240 cells in 14 s | 85% requested |
| EPM570 | 548 of 570 cells in 32 s | none seen |
| EPM1270 | 755 of 1,270 cells in 53 s | 75% requested |
| EPM2210 | 1,110 of 2,210 cells in 81 s | 75% requested |

The previous fitter failed at 148 cells on EPM240 and at 92% on EPM570.

Unused pins of the package are inputs with a weak pull-up. Pads that the package
does not bring out keep the setting found in Quartus images.

## Checks on every build

1. The image is read back from its bytes by a separate decoder. It refuses any
   burned fuse it cannot explain, and any pin driving that should not be.
2. Yosys proves that the decoded logic equals the synthesized netlist.
3. Icarus Verilog compares the decoded image with the original source on
   random inputs.

The fitter and the decoder share the same fuse tables, so these checks cannot
find an error in the tables. The next section covers that.

## Checks against Quartus images

`references.tsv` lists 138 public Quartus images by commit and SHA-256. They are
downloaded for the test and are not copied here.

- Every burned fuse is known, and the fixed fuses match, in all 138.
- 60,294 of 60,326 routing inputs that the tables cover lead to a driven source.
  The other 32 have not been explained one by one. Another 13,368 inputs in
  these images use connections the public tables do not list.
- 15 clock, clear, clock-enable and output-enable settings match the published
  source.
- 3,766 of 3,767 links between neighbouring adder cells follow the carry polarity
  rule used here. The other one has not been explained.

These images corrected two things:

- **Clear polarity.** A clear line clears on 0 unless its invert fuse is burned,
  on both global and local paths. An early version had the local path reversed
  in both the fitter and the decoder, so its own readback passed.
- **MAX II routing.** The MAX II project's own routing files do not fit Quartus
  images for EPM240 and EPM570. The MAX V tables do fit, on all four die sizes,
  so they are used for both families.

## Run the tests

    python tests/nextpnr/test_open_maxv.py
    python tests/nextpnr/test_open_maxv.py --toolchain DIR
    python tests/nextpnr/test_open_maxv.py --sweep DIR
    python tests/nextpnr/test_open_maxv.py --fill DIR
    python tests/nextpnr/test_open_maxv.py --references

With `--toolchain`, the ten images in `samples` are rebuilt byte for byte, and a
set of single-fuse changes must each be caught. The eight older samples have new
hashes because the fitter now places for speed.

## Source of the tables

The `lib/open_maxv*.tsv` files come from
[max-v-fuse-map](https://github.com/emtenet/max-v-fuse-map) at `162c6a7` and
[max-ii-fuse-map](https://github.com/emtenet/max-ii-fuse-map) at `7110ec9`.
`scripts/open_maxv_tables.py` regenerates them. Both projects use this license:

    Copyright (C) 2022  Michael Taylor <michael@emte.net.au>

    Permission to use, copy, modify, and/or distribute this software for any
    purpose with or without fee is hereby granted, provided that the above
    copyright notice and this permission notice appear in all copies.

    THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
    WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
    MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
    ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
    WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
    ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
    OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
