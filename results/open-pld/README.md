# Xilinx XC9500, XC9500XL and XC9500XV

`scripts/open_pld.py` turns Verilog into a JEDEC image. It needs Python and Yosys only. `lib/open_pld.tsv`
lists the 55 part and package pairs. No image has been loaded into a chip.

| Family | Devices | Pairs | Compared with images from Xilinx ISE |
|---|---|---|---|
| XC9500 (5 V) | XC9536, XC9572, XC95108, XC95144, XC95216, XC95288 | 19 | 35 |
| XC9500XL (3.3 V) | XC9536XL, XC9572XL, XC95144XL, XC95288XL, XA9536XL, XA9572XL, XA95144XL | 22 | 29 |
| XC9500XV (2.5 V) | XC9536XV, XC9572XV, XC95144XV, XC95288XV | 14 | none |

```
python scripts/open_pld.py --yosys YOSYS --device XC9572-PC84 --top top \
    --source results/open-pld/top.v --pcf results/open-pld/xc9572-pc84.pcf --out build
```

`top.v` also builds with `--device XC9572XL-VQ44` and `xc9572xl-vq44.pcf`, and with `--device XC95144XV-TQ100`
and `xc95144xv-tq100.pcf`. It is a counter with asynchronous reset, an enabled pad and a falling-edge register.

A part may carry a speed grade (`XC9572-10-PC84`). It selects the delays of the timing estimate and goes into
the device note. Without one, the slowest grade sold is assumed and `summary.json` says so. Pins are `set_io PORT 5`, `P5` or a ball such as `B3`. On success `--out` has `design.jed` and
`summary.json`; on any failure it has at most `yosys.log`, and the exit status is 1.

In the integrated CLI use the package code without a speed grade:

```sh
fpgaflow build --native --device XC9572XL-VQ44 --top top --constraints results/open-pld/xc9572xl-vq44.pcf results/open-pld/top.v -o xc9500-test
```

The CLI returns 3 and labels the software-checked image **Unverified**.

## Timing

`summary.json` has `estimated_mhz` for a design with a path between registers of one clock, and a `timing`
object: the slowest register-to-register path of every clock, input setup, clock-to-output and pin-to-pin
delay, the critical path step by step, and the data sheet with its revision, pages and hash. The numbers are
the published worst case for the decoded image. Nothing was measured on a chip.

- `--mhz N` asks for a clock rate. A design that misses it leaves no image. Without it, timing never stops a build.
- Paths between different clocks are listed and not timed. No hold, pulse width or board delay is checked,
  except that a period is never shorter than two clock pulses of the minimum width.
- `lib/open_cpld_timing.tsv` covers every grade in `lib/open_pld.tsv`. XC95288XL-10 (from Project Combine) has
  no figure for a product-term set or reset. Such a path is reported under `not_covered`.
- The internal delays reproduce the tPD, tSU, tCO, fSYSTEM and fCNT that each sheet publishes, within 0.1 ns or
  1 MHz. The 5 V sheets contradict themselves on the product-term output enable. The slower Project Combine
  value is used there, and `notes` in the table says so.

When the slowest path goes through the logic array twice, the fitter also tries wider functions and repeated
pin functions, and it keeps another fit only when it is at least 1 % faster. On XC9572 to XC95288 it also tries the fast local
feedback. Before and after, in the slowest grade (macrocells / product terms, estimate):

| Design | Part | Before | After |
|---|---|---|---|
| `hard` in the sweep | XC9572-TQ100 | 55.55 MHz | 90.90 MHz, same size |
| `mixed` in the sweep | XC9572-PC44 | 27.77 MHz | 47.61 MHz, same size |
| 16-bit loadable up/down counter | XC9572-PC84 | 20 / 85, 28.57 MHz | 17 / 80, 55.55 MHz |
| the same | XC9572XL-VQ64 | 56.49 MHz | 100 MHz |
| 8-bit accumulator | XC9572XL-VQ64 | 30.21 MHz | 46.08 MHz |
| 16-bit timer with compare | XC9572XL-VQ64 | 38 / 112, 37.87 MHz | 40 / 110, 52.35 MHz |
| two 14-bit counters and a shift register (`dense`) | XC9536XL-VQ44 | refused, 38 macrocells | 36 / 146, 100 MHz |
| four 15-bit counters and a shift register (`dense`) | XC9572XL-VQ44 | refused, 76 macrocells | 72 / 308, 100 MHz |

## What is supported

- Combinational and registered macrocells, on pads or buried, D or T, with either startup value.
- Either clock edge, from a global clock pin or a product term. Asynchronous set, reset and clock enable.
- Tri-state and bidirectional pads, and the XOR product term.
- The global clock, set/reset and output enable nets, used when a control comes from their pin. A control
  from any other pin, or one that does not fit, uses a product term.
- Product terms borrowed along a chain of neighbouring macrocells, up to the 90 of the block.

XC9500 has no clock enable and no clock or enable inverter in the macrocell. The enable is built into the
data, and inversion is done in the global net, a product term or an extra macrocell.

Refused: latches, combinational loops, undriven nets, power and JTAG pins, and designs that do not fit.
Tri-state nets inside the design become logic. [High-impedance values](../native/README.md#high-impedance-values) has the rules for `z`.

Not used: on XC9500, the wired AND of several macrocells. ISE may therefore fit a dense XC9500 design that is
refused here. All macrocells use high power and fast slew.

Unused pads are inputs. XC9500XL and XC9500XV keep them at a level with the bus keeper. **XC9500 has no bus
keeper, so unused and undriven XC9500 pads float: tie them on the board.**

### XC9500XV

- An XC9500XV keeps its outputs off until its `DONE` fuse is programmed. Project Combine documents it at row
  11, column 6, bit 6 of the first block (`DONE: R0.F11.B6`). Every XV image sets it, and an image without it
  is rejected. The programmer should write this fuse last.
- XC95144XV has two I/O supply banks and XC95288XV has four. Bank voltages are not checked.
- No ISE image for an XV part was available. The evidence is Project Combine's data and disassembler, and
  simulation. Apart from `DONE`, its fuse table is the same as that of XC9500XL.

## Data

Fuse positions, input multiplexers, package pins and macrocell behaviour come from Project Combine,
`databases/xc9500.txt`, `xc9500xl.txt` and `xc9500xv.txt` at `234343d23e737e57f2727630e19008b509d7d522`,
licence 0BSD (no notice required). `scripts/open_pld_tables.py DATABASES_DIR REVISION` converts them to
`lib/open_pld.json.gz`, which records the revision and the hash of each file.

XC95180 is left out: there is no data for it. XPLA3 is a different architecture and is not handled here.

## Checks

28 XC9500 images in `sweep.csv` changed when the timing search was added. They have the same macrocells and
product terms as before and a higher estimate. Eight `wide` rows, one of them among the 28, had held hashes
that the scripts no longer produced. All images were built and checked again.

Each build decodes its own file and compares every macrocell function, clock, set, reset, enable and pad
enable with the Yosys gate netlist, for all values of that function's inputs. `combinations` in the summary
is the number of input values compared. This does not cover the reading of the Yosys netlist itself; the
simulation below does.

`tests/nextpnr/test_open_pld.py`, 2026-12-24, all passing:

- 227 images in `sweep.csv` (82 XC9500, 90 XC9500XL, 55 XC9500XV) on all 55 pairs, with every bonded I/O pad
  used once, every global net kind, up to 280 of 288 macrocells, and two designs that fill their part. Project Combine's own disassembler read
  each file and agreed with our decoder on every setting it prints. A Verilog model made from its output ran
  beside the source for 12,000 random input edges per image with no difference.
- 60 images made by ISE P.20131013, from the FuseCraft test suite: 35 for XC9500 and 25 for XC9500XL. Our codec
  reads and rewrites each with every fuse unchanged, and the model made from each behaves like its source.
  We then built the same source on the same pins, and FuseCraft `jedcompare`, a separate decoder, proved all 60
  pairs equivalent, two of them with a three-state bus inside the design. Unused pads are not compared for the two images where ISE was told to ground them. Two of the XC9500 images use the
  fast local feedback, so ISE confirms how it is read.
- Four more ISE images for XC9536XL-PC44, compared in the same way, all equivalent.
- Single wrong fuses in two images for each family: every programmed fuse with a logic function and 150 random
  others. The check rejects them, or simulation shows that the fuse makes no difference.
- `tests/nextpnr/test_open_cpld_timing.py` compares plain designs with the external figures of six data sheet
  grades and checks the path search, missed `--mhz` targets and the faster fits.
- Ten invalid designs on each family leave no image.

The disassembler does not print the XC95288 input buffer fuses. They are covered by the two ISE images for
that device, where they are on for exactly the pads that the blocks read, and by `jedcompare`.

`--only` and `--shard` split the test into parts that can run at the same time; its header has examples.

The FuseCraft images are in `tests/xc9500` and `tests/xc95xl` of that project (BSD-2-Clause); `--reference`
takes its `tests` folder. The four others have no licence. They are in
`moustafa-git/Xilinx_XC9536XL_CPLD_FT232RL_JTAG_PROGRAMMER` on GitHub; `--ise` takes a folder with
`and_`, `or_`, `led_` and `frequency_` as `.jed`, `.v` and `.ucf`. None of them is stored here.
