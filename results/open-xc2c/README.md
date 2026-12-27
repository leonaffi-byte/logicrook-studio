# Xilinx CoolRunner-II (XC2C, XA2C)

`scripts/open_xc2c.py` turns Verilog into a JEDEC image for the 100 targets in `lib/open_xc2c.tsv`: every
device, speed grade and package that `lib/coolrunner2.tsv` lists for the OpenFPGA route. It needs Python and
Yosys only, without WSL or a C++ build. It was tested on Windows with Yosys 0.70 and on Ubuntu 24.04 with the Yosys 0.33
of the distribution; nothing in it is specific to them, but macOS has not been tried. No image has been loaded into a chip.

```
python scripts/open_xc2c.py --yosys YOSYS --device XC2C64A-7-VQ44 --top top \
    --source results/open-xc2c/top.v --pcf results/open-xc2c/xc2c64a-7-vq44.pcf --out build
```

`--source` may repeat. `--out` must not exist. On success it has `design.jed` and `summary.json`; on any failure it
has at most `yosys.log`, and the exit status is 1. `--mhz N` refuses an image that is estimated to be slower.

## Pins

```
set_io [-io_std LVCMOS15|LVCMOS18|LVCMOS25|LVCMOS33|LVTTL] [-pullup yes|no] [-keeper yes|no]
       [-schmitt yes|no] [-slew fast|slow] PORT PIN
```

A pin is `5`, `P5` or a ball such as `B3`.

| Setting | Default | Note |
|---|---|---|
| `io_std` | LVCMOS18 | It sets the threshold range of the whole bank: low for 1.5 V and 1.8 V, high for 2.5 V and 3.3 V. **A board with 2.5 V or 3.3 V pads must say so.** A bank has one supply, so standards of different voltages in one bank are refused, also LVCMOS25 with LVCMOS33 and LVCMOS15 with LVCMOS18. LVTTL and LVCMOS33 both use 3.3 V. Only a pin without `io_std` may stand beside LVCMOS15 |
| `pullup`, `keeper` | no | One kind for the whole chip |
| `schmitt` | no | Inputs only |
| `slew` | fast | Outputs only |

Unused pads are inputs with the pull-up on. Unused macrocells are filled as ISE fills them.
The JTAG pins are never used as I/O, so the chip stays programmable. HSTL, SSTL, data gate, open drain and the
read protection are not available.

## What is supported

- Combinational and registered macrocells, on pads or buried. D, T, D with clock enable, and transparent latches.
- The three global clocks and product-term clocks, on either edge, and registers that use both edges.
- Set, reset and output enable from the global nets, a block-wide product term or the macrocell's own.
- Registers that start at 0 or 1, tri-state and bidirectional pads, and the XOR of a sum with one product term.
  A `z` may come through a `case`, a nested choice, a default or part of a word.
- Registers that load an input pin directly. This saves the product term. By the data sheets the setup time is then
  shorter on some grades and longer on others (2.2 instead of 2.6 ns on XC2C32A-6, 3.3 instead of 2.5 ns on XC2C64A-7).
- The clock divider of the parts with 128 macrocells or more, on the third clock pin.

Clock, reset and output enable signals take a global net when their pin has one. The pins are in the data
sheet as GCK, GSR and GTS.

Dual-edge registers and the divider are primitives with the names of the Xilinx library: `FDD`, `FDDC`, `FDDP`,
`FDDCP`, `FDDCE`, `FDDPE`, `FDDCPE`, and `CLK_DIV2` to `CLK_DIV16` with an `R` form that has a reset.
`lib/open_xc2c_prims.v` declares them and holds simulation models. The phase of the divider after power-up is an
assumption there.

Refused: combinational loops, nets tied to a constant and driven as well, undriven nets, outputs on the input-only
pin, and designs that do not fit. [High-impedance values](../native/README.md#high-impedance-values) has the rules for `z`.

## Timing

`summary.json` has `estimated_mhz` and a `timing` object, as described in `results/open-xpla/README.md`. The
numbers are the published worst case for the decoded image, with the slower of 2.5 V and 3.3 V pads. The sheets give
no delay for the clock divider, so a divided clock has no clock-to-output figure. Nothing was measured on a chip.

## Compared with the OpenFPGA route

`compare.v` has 11 small designs. Both routes got the same source, part and pins, with the clock on GCK0 and the
reset on GSR. This fitter built all 11. The OpenFPGA route built five; its placer stopped with an internal error on
`counter16`, `pwm8`, `bus_port`, `quadrature` and `spi_slave`, and `uart_tx` needed more product terms than the chip has.

| Design | Part | Macrocells / product terms | Estimated MHz | Clock to output | Pin to pin |
|---|---|---|---|---|---|
| `counter8` | XC2C64A-7-VQ44 | 8 / 12 → 8 / 8 | 140.84 → 158.73 | 15.4 → 8.0 ns | |
| `shift8` | XC2C64A-7-VQ44 | 8 / 24 → 8 / 16 | 126.58 → 140.84 | 15.4 → 8.0 ns | |
| `lights` | XC2C32A-6-VQ44 | 8 / 25 → 8 / 9 | 114.94 → 181.81 | 12.8 → 6.5 ns | 13.6 → 7.3 ns |
| `compare8` | XC2C32A-6-VQ44 | 2 / 25 → 2 / 24 | | 12.8 → 6.5 ns | 12.8 → 7.8 ns |
| `decoder` | XC2C32A-6-VQ44 | 7 / 21 → 7 / 21 | | | 12.8 → 7.8 ns |

5.0 ns of each gain at a pin is the slew rate: OpenFPGA writes slow outputs and this fitter fast ones, as ISE does.
`-slew slow` gives it back. The rest comes from the global clock nets, which the OpenFPGA route never uses. Input
setup is up to 1.6 ns longer for the same reason, because its later clock arrived after the data.

| Design | Part | Macrocells / product terms | Estimated MHz |
|---|---|---|---|
| `counter16` | XC2C64A-7-VQ44 | 16 / 63 | 140.84 |
| `uart_tx` | XC2C64A-7-VQ44 | 21 / 76 | 55.24 |
| `pwm8` | XC2C64A-7-VQ44 | 20 / 41 | 80.64 |
| `bus_port` | XC2C128-7-VQ100 | 32 / 70 | 140.84 |
| `quadrature` | XC2C32A-6-VQ44 | 15 / 39 | 108.69 |
| `spi_slave` | XC2C64A-7-VQ44 | 23 / 33 | 133.33 |

A build of these designs takes 0.2 to 1.1 s on Windows, best of three. The five that both routes build take 1.4 s in
all, against 2.6 s for the OpenFPGA route in WSL. Its time includes a second decoder and a proof of the image.

Against ISE, over the 14 published designs in `ise.csv`, this fitter uses 630 macrocells where ISE used 606, and 1,511
product terms where ISE used 1,161. The worst case is `count10` with 70 macrocells for 52. A dense design may fit in
ISE and be refused here.

## Checks

Each build decodes its own file and compares every macrocell function, clock, set, reset, enable and pad enable
with the Yosys gate netlist, for all values of that function's inputs. This does not cover Yosys's own reading of
the source; the simulation does.

`tests/nextpnr/test_open_xc2c.py`, 2026-12-24:

- 1,064 images in `sweep.csv`, on all 100 targets, all passing. Each target has a combinational, a registered, a
  bidirectional, three tri-state and a global-net design, and one that uses every pad. Up to 480 of 512 macrocells are
  used. Dual-edge registers and the clock divider are built on the 50 targets that have the divider and its pins.
- Project Combine's own disassembler read every file and agreed with our decoder on every setting. A Verilog model made
  from its output ran beside the source for 4,000 or 12,000 random input edges per image (10,984,000 in all) with no
  difference.
- The decoder and Yosys proof of `openfpga_verify.py` ran on 864 of the images and proved 399 again. For 209 the full proof did
  not finish, and it only holds for the first 12 time steps. The other 256 use something that it does not model, such as global reset
  and output enable nets.
- OpenFPGA's own `xc2jeddump` and `xc2jedroundtrip` read 59 images on 7 targets. Every fuse came back, and 170,177
  settings (clocks, edges, resets, start values, enables, feedback, slew, termination) had the meaning we gave them.
  This was a single run and is not part of the test script.
- 14 images written by Xilinx ISE, see below.
- Single wrong fuses in five images: every programmed fuse that is ever read and up to 200 blank literals in each. The
  check rejects them, or simulation shows no difference.
- Plain designs show the data sheet's external delays on four grades, within 0.11 ns.
- 18 designs that must be refused leave no image.

The encoder, our decoder and Project Combine's disassembler share one database. The OpenFPGA decoder and the ISE
images are independent of it.

```
python tests/nextpnr/test_open_xc2c.py --yosys YOSYS --iverilog IVERILOG --vvp VVP \
    [--xc2c-dis coolrunner2_dis --combine coolrunner2.zstd] [--database coolrunner2.txt] \
    [--ise DIR --ghdl GHDL] [--full] [--csv DIR] [--only REGEX]
```

Without `--full` it builds a sample of parts and takes over a minute. `coolrunner2_dis` comes from
`cargo build --release -p prjcombine-coolrunner2` in Project Combine at the revision below.

### Images written by Xilinx ISE

`ise.tsv` lists 14 published images with their sources, constraint files, commits and hashes. The files are not
stored here, because they have licences of their own; `--ise DIR` downloads what is missing. Each image runs beside its
own source in a Verilog model of the chip that is made from the disassembler's text. `ise.csv` has the results.
`moving` counts the outputs that were seen at both levels: `intro` and `conled` only show constant outputs in a run
of this length, so they say little.

- The `shift` image does not follow its constraint file. Its pins were read out of the image.
- Registers without a start value start at 0 in the reference, as ISE does.

## Data

Fuse order, input multiplexers, package pins and macrocell behaviour come from Project Combine,
`databases/coolrunner2.txt` at `234343d23e737e57f2727630e19008b509d7d522`, licence 0BSD (no notice required),
SHA-256 `0689cda6447bd8ffd9c2e8903a155e4c78b1ce85e7c1eb7fd7bc31d34955710c`. To rebuild `lib/open_xc2c.json.gz` and
`lib/open_xc2c.tsv`:

```
curl -LO https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/coolrunner2.txt
python scripts/open_xc2c_tables.py coolrunner2.txt 234343d23e737e57f2727630e19008b509d7d522
```

The database also has delays for an XC2C32 of grade -3. It is left out, because no source shows that it was sold.
