# Xilinx XPLA3 (CoolRunner XCR3000XL)

`scripts/open_xpla.py` turns Verilog into a JEDEC image for XCR3032XL, XCR3064XL, XCR3128XL, XCR3256XL,
XCR3384XL and XCR3512XL: 22 part and package pairs, listed in `lib/open_xpla.tsv`. It needs Python and
Yosys only. No image has been loaded into a chip.

```
python scripts/open_xpla.py --yosys YOSYS --device XCR3064XL-VQ44 --top top \
    --source results/open-xpla/top.v --pcf results/open-xpla/xcr3064xl-vq44.pcf --out build
```

`--source` may repeat. A part may carry a speed grade (`XCR3064XL-10-VQ44`, or the order code
`XCR3064XL-10VQ44C`). It selects the delays of the timing estimate and goes into the device note. Without one,
the slowest grade sold is assumed and `summary.json` says so. Pins are `set_io PORT 5`, `P5` or a ball such as `B3`. `--out` must not exist. On success it has `design.jed` and
`summary.json`; on any failure it has at most `yosys.log`, and the exit status is 1.

## Timing

`summary.json` has `estimated_mhz` for a design with a path between registers of one clock, and a `timing`
object: the slowest register-to-register path of every clock, input setup, clock-to-output and pin-to-pin
delay, the critical path step by step, and the data sheet with its revision, pages and hash. The numbers are
the published worst case for the decoded image. Nothing was measured on a chip.

- `--mhz N` asks for a clock rate. A design that misses it leaves no image. Without it, timing never stops a build.
- Paths between different clocks are listed and not timed. No hold, pulse width or board delay is checked,
  except that a period is never shorter than two clock pulses of the minimum width.
- `lib/open_cpld_timing.tsv` covers every grade in `lib/open_xpla.tsv`. The internal delays reproduce the tPD1,
  tPD2, tSU1, tSU2, tCO and fSYSTEM that each sheet publishes, within 0.1 ns or 1 MHz.

When the slowest path goes through the logic array twice, the fitter also tries wider functions, repeated pin
functions and the direct way of a single product term past the OR array. It keeps another fit only when it is
at least 1 % faster. Before and after, in the slowest grade (macrocells / product terms, estimate):

| Design | Part | Before | After |
|---|---|---|---|
| `store` in the sweep, faster on all 22 parts | XCR3064XL-CP56 | 23 / 60, 54.94 MHz | 22 / 46, 95.23 MHz |
| 16-bit loadable up/down counter | XCR3064XL-VQ44 | 20 / 73, 54.94 MHz | 17 / 68, 95.23 MHz |
| 8-bit PWM | XCR3064XL-VQ44 | 19 / 55, 38.61 MHz | 20 / 42, 54.94 MHz |
| 8-bit accumulator | XCR3064XL-VQ44 | 10 / 92, 38.61 MHz | 10 / 165, 54.94 MHz |
| serial transmitter | XCR3064XL-VQ44 | 22 / 85, 54.94 MHz | 22 / 168, 95.23 MHz |
| address decoder with multiplexer | XCR3064XL-VQ44 | 25.4 ns pin to pin | 17.7 ns |

A faster fit may use more product terms, as two of these do.

## What is supported

- Combinational and registered macrocells, on pads or buried. D, T, D with clock enable, and transparent latches.
- Either clock edge, from a clock pin or a product term. Asynchronous set and reset, alone or together.
- Registers that start at 1. The chip starts every register at 0, so these are stored inverted.
- Tri-state and bidirectional pads, sharing of product terms in a block, and the XOR of a sum with one input.
  A `z` may come through a `case`, a nested choice, a default or part of a word.
- The four clock pins as clocks or as ordinary inputs.

Refused: combinational loops (also through an open latch and its own bus pin), nets tied to a constant and driven
as well, undriven nets, outputs on clock pins, and designs that do not fit. [High-impedance values](../native/README.md#high-impedance-values)
has the rules for `z`. The JTAG pins are never used as I/O, so the chip stays programmable.

Not used: foldback NANDs, universal control terms, the `STARTUP` net, direct input registers and the shift path.
A dense design, or one with many different output enables in one block, may fit in ISE and be refused here.
A block has 48 product terms, which wide counters use up well before its macrocells.
Unused pads are inputs with the pull-up on, as ISE leaves them. Outputs use the fast slew rate.
The read protection and user signature bits are not part of a JEDEC file and cannot be set.

## Data

Fuse order, input multiplexers, package pins and macrocell behaviour come from Project Combine,
`databases/xpla3.txt` at `234343d23e737e57f2727630e19008b509d7d522`, licence 0BSD (no notice required).
To rebuild `lib/open_xpla.json.gz` and `lib/open_xpla.tsv`, which record the revision and hash:

```
curl -LO https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/xpla3.txt
python scripts/open_xpla_tables.py xpla3.txt 234343d23e737e57f2727630e19008b509d7d522
```

## Checks

Until 2026-12-24 a `z` inside a `case`, or in part of a word, was built as a 0 without a message: the pin drove
when it should float. Images from such sources have to be built again. Designs with submodules were refused with
`unsupported cell $scopeinfo` by newer versions of Yosys, and Yosys 0.33 refused registers with an enable and an
active-low reset. All three are fixed. The 84 images that `sweep.csv` had before did not change; `float`
is new and covers the first.

30 images in `sweep.csv` changed when the timing search was added: `store` on all 22 parts and the eight `hard`
builds. Each has a higher estimate or a shorter pin-to-pin delay than before. Two `hard` images use one more product
term. All 84 were checked again.

Each build decodes its own file and compares every macrocell function, clock, set, reset, enable and pad
enable with the Yosys gate netlist, for all values of that function's inputs. `combinations` in the summary
is the number of input values compared. This does not cover Yosys's own reading of the source; the simulation does.

`tests/nextpnr/test_open_xpla.py`, 2026-12-24, all passing:

- 112 images in `sweep.csv`, on all 22 parts, with every usable pad of each part used once and up to 480 of 512
  macrocells. Project Combine's own disassembler read each file and agreed with our decoder on every setting.
  A Verilog model made from its output ran beside the source for 4,000 or 12,000 random input edges per image
  (1,064,000 in all) with no difference.
- Published images written by Xilinx ISE. Four designs for XCR3128XL-VQ100 were run through the same model beside
  their own VHDL for 40,000 bus steps each, with no difference. This tests our reading of the chip against the
  vendor's fitter: enables, latches, set and reset, local and universal control terms, and both clock nets. Three
  of the four were also rebuilt here on the same pins and passed the same run. The fourth has a loop through an
  open address latch and is refused.
- Single wrong fuses in two images: every programmed fuse that is ever read, and 200 random blank literals in each.
  The check rejects them, or simulation shows no difference.
- `tests/nextpnr/test_open_cpld_timing.py` compares plain designs with the external figures of three data sheet
  grades and checks the path search, missed `--mhz` targets and the faster fits.
- Designs that must be refused leave no image.

Only the 3064 and 3128 have been compared with ISE files. The other four sizes rest on the database, the
fuse count, the upstream disassembler and simulation. Two ISE images for XCR3064XL-VQ44 were only decoded and
encoded again, with every fuse unchanged; their source was not simulated.

The ISE files are not stored here. The XCR3128XL designs are GPL, in `jonsole/toyotune` on GitHub under
`hw/toyotune_lv_2p1/cpld/*/io_expander.{jed,vhd,ucf}` and `io_expander_lock.ucf`. `--ise` takes a folder with one
`NAME.jed`, `NAME.vhd`, `NAME.ucf` and `NAME.lock.ucf` for each. The copies under `hw/toyotune_lv_2p0` are the same
images, but one lock file there names a different clock pin from the one its image uses. The XCR3064XL images are
in `bkw777/REX_Classic` (`VHDL/rexbrd/rexbrd.jed` and `REF/*.jed`).

```
python tests/nextpnr/test_open_xpla.py --yosys YOSYS --iverilog IVERILOG --vvp VVP \
    [--xpla3-dis xpla3_dis --database xpla3.zstd] [--ise DIR --ghdl GHDL] [--csv FILE] [--only REGEX]
```

`xpla3_dis` comes from `cargo build --release -p prjcombine-xpla3` in Project Combine at the revision above.
