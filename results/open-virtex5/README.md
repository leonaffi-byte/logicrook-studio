# Vendor-free Virtex-5 bitstreams

The [catalog](../../lib/open_virtex5.tsv) covers all 26 commercial XC5V
models in the pinned database, 10 distinct package names and 41 pairs.
[sweep.csv](sweep.csv) gives the exact part, pin count, cells, switches,
size and SHA-256 for each build. **Unverified on hardware.** There is no
timing model. These examples do not describe board wiring or bank voltages.

## Build

Use a fresh output directory and substitute the path to Yosys.
For another device, use the lower-case part name plus `.pcf` in this folder
with the matching `--device`. Constrain each port bit with `set_io PORT BALL`.
Repeat `--source` for additional Verilog or SystemVerilog files.

```
python scripts/open_virtex5.py --device XC5VLX110T-FF1136 --source results/open-virtex5/top.v --pcf results/open-virtex5/xc5vlx110t-ff1136.pcf --top top --yosys YOSYS --out build-v5
python scripts/open_virtex5.py --device XC5VLX110T-FF1136 --source results/open-virtex5/dual.v --pcf results/open-virtex5/dual.pcf --iostandard LVCMOS33 --top top --yosys YOSYS --out dual-v5
```

Expected `design.bit` SHA-256 with Windows Yosys 0.70+post

| Example | SHA-256 |
|---|---|
| Counter | `1761c29d98dc4bde6fc06d1c8380f5a5b6887c6ccc4ce3d6cbca5ea82cc5628d` |
| Dual clock | `a087d56867bc4378136d4f7129923442a29691c9c944c68ded26d456846363d6` |

The accompanying `summary.json` keeps `clock_pin` for the first clock
and adds `clock_pins` and zero-based `clock_regions`. A refusal returns
1 without creating an image. Each Yosys process has private TEMP and TMP.

## Placement and logic

LUT1 through LUT6 implement logic. CARRY4 uses four pairs of O5 and O6
functions for DI and S. Each chain fits within 20 consecutive sites in
one region. An individual stage cannot expose both sum and carry on
the same output mux. Placement uses one function per CLB tile and
routing uses double and pent wires.

Large designs walk adjacent sites in alternating column directions
across clock regions. PowerPC rectangles and GT columns are excluded
from data routing. Designs can still fail to fit or route. The driver
accepts up to 6,000 cells including pads, 1 MiB per source, 4 MiB total
source, 1 MiB PCF, 32 MiB Yosys JSON and 12 MiB per image.

FDRE, FDSE, FDCE and FDPE support both edges, enable and independent
initial and reset values. Yosys `_1` forms select the slice CLK inversion bit.
Unknown INIT bits become zero. IBUF, OBUF, OBUFT and IOBUF use CMOS inputs
and 12 mA slow outputs. Select a single design-wide `--iostandard` of
LVCMOS25 (default) or LVCMOS33, or write
`set_io -io_std LVCMOS33 PORT BALL` for every pad in the PCF. Project Combine PDRIVE/NDRIVE/PSLEW/NSLEW
values are 9/7/0/0 and 8/8/1/3 respectively. Verify bank supplies separately.

Wide muxes, latches, DCM/PLL, transceivers, alternate
startup settings, encrypted, partial or compressed images and speed-qualified
part strings are excluded.

## Inferred RAM and products

Use the same driver arguments as for the counter. This example writes
a signed 8 x 8 product to a 1,024 x 16 RAM and reads the old word on
a write. It uses one block RAM and one multiplier.

```
python -I -B scripts/open_virtex5.py --device XC5VLX110T-FF1136 --source results/open-virtex5/blocks.v --pcf results/open-virtex5/blocks.pcf --top top --yosys YOSYS --out blocks-v5
```

Expected `design.bit` SHA-256 with Windows Yosys 0.70+post
`5b10df05914c0bd8ad1d66f96441c1160561c39775914feb55114e09c18322d3`. The summary reports `block_rams` and `multipliers` as
physical site counts, including zero for designs that use neither.

The mapper uses both halves of a RAMB36 together for 32,768 data bits
at widths 2, 4, 8, 16 or 32. DSP48E has 25 x 18 signed inputs.
Single-port, simple dual-port and true dual-port RAMs use rising edges.
Each port has an enable. Widths 16 and 32 allow one write enable per byte.
With a shared clock the mapper offers `WRITE_FIRST` and `READ_FIRST`.
A simple dual-port RAM can use separate write and read clocks. The
independent-clock mapping uses `WRITE_FIRST` and promises no cross-port
collision result. Avoid simultaneous access to the same address when
either port writes. Yosys must preserve defined behavior in logic or
choose a different mapping. Initialization follows the synthesized bit
vector, with unknown bits set to zero. Simultaneous writes to the same
address have no defined result. The tests avoid that collision. The mapper
can split wider designs or leave logic in the fabric. It does not offer
parity lanes, hard output registers, FIFO mode, hardware cascades or ECC.

Products use the plain signed multiplier. Yosys extends unsigned inputs
and can decompose larger multiplies. Registered results use slice registers.
The DSP does not accumulate, cascade or use internal pipeline registers.
Explicit RAM and DSP primitives remain outside the input contract.
On capacity overflow the driver retries synthesis, lowering the relative
cost of logic for memory or increasing the minimum product width, then
disabling the exhausted resource if necessary. The cell and routing limits
still apply. The retry is a heuristic and does not guarantee a fit.

The readback compares RAM data, widths, mode, enable, clock, address,
data pins and write controls. It checks the DSP operation, register bypasses,
operand pins and outputs. The mapper and checker share the database,
site assignments and pin mapping. A common error could survive simulation.
Use `--blocks` on the family test for the full width and port matrix.
It tests 16- and 32-bit byte writes on both ports with one clock and
simple dual-port writes with two clocks. It changes each clock selector,
each port's write control and a mode bit in fresh images and requires rejection.
The smoke test covers one RAM case, the example above and all 65,536
input pairs for two 8-bit multipliers, one signed and one unsigned with
a registered result. Use `--block-vendor FOLDER` for the checks below.
No third-party bitstreams are distributed. **Unverified on hardware.**

The extended block run also tests all signed multiplier pins using
4,096 vectors, adjacent RAM sites on both sides of HCLK and the die
center, and an explicit registered-output RAM refusal with no image.
Add `--capacity` to constrain the synthesis inventory in a test to one
RAM and two DSPs. The first pass requested two RAMs and three DSPs.
The second used one RAM and two DSPs. The test then routed and
simulated the mixed block and logic implementation on the real model.

Single counter wall times with Python profiling and Yosys on a shared
Windows machine were 3.477 s before and 1.951 s after the block work,
with the same 213 switches and SHA-256. These measurements include
variable synthesis time. An isolated CLI run with the files listed for
deployment built the block example in 1.816 s with 1,300 switches.

The sparse frame writer skips unoccupied columns in a preallocated
buffer. The decoder skips whole empty columns. On the counter, cumulative
profiled encoding time fell from 41.0 to 14.2 ms and decoding time from
8.9 to 4.7 ms. Yosys accounted for most of the wall time in both runs.

### XUPV5 block evidence

Use the following two files from [grantea/mips32r1 at 12dd980c78cf170a283969970f11e79e7aa105e9](https://github.com/grantea/mips32r1/tree/12dd980c78cf170a283969970f11e79e7aa105e9/Hardware/XUPV5-LX110T_SoC).

| Download | SHA-256 |
|---|---|
| [MIPS32-Pipelined-Hw.bit](https://raw.githubusercontent.com/grantea/mips32r1/12dd980c78cf170a283969970f11e79e7aa105e9/Hardware/XUPV5-LX110T_SoC/MIPS32-Pipelined-Hw.bit) | `e6accef0997d2eb064f02b1d7da9d3165fdb4cd3ec25b6710459ffd8a0340ae7` |
| [Boot.coe](https://raw.githubusercontent.com/grantea/mips32r1/12dd980c78cf170a283969970f11e79e7aa105e9/Hardware/XUPV5-LX110T_SoC/MIPS32-Pipelined-Hw/src/BRAM/Boot.coe) | `755c35a56d7c391371061eed9ead78c8dd5cc7f99b538cf39ff3392976c8d117` |

The 148 configured RAMB36 sites have both halves set to width 4,
READ_MUX_UL and WRITE_MUX_UL set, WRITE_FIRST on both ports and
registered outputs. The latter are decoded for evidence only. The test
checks both clock and write-enable connections on the first bank.
The low-to-high byte banks at X52Y5, X41Y80, X62Y125 and X52Y35
recover all 1,033 boot words. All remaining data bits are zero.
This matches the dual 32-bit ports in
[BRAM_592KB_Wrapper.v](https://raw.githubusercontent.com/grantea/mips32r1/12dd980c78cf170a283969970f11e79e7aa105e9/Hardware/XUPV5-LX110T_SoC/MIPS32-Pipelined-Hw/src/BRAM/BRAM_592KB_Wrapper.v)
(SHA-256 `a11218dfc05954dedd95d6b7e5e51f63b8afcef0818da0293824fa587c1a546d`).
The eight active DSP48Es have AREG, BREG, MREG and PREG bypassed,
multiplication enabled and OPMODE bits 0 and 2 high. The
[ALU](https://raw.githubusercontent.com/grantea/mips32r1/12dd980c78cf170a283969970f11e79e7aa105e9/Hardware/XUPV5-LX110T_SoC/MIPS32-Pipelined-Hw/src/MIPS32/ALU.v)
(SHA-256 `9d398e5082a8d0f32e7e2851970ad96c10ac3f6a48176955fda4ff4243c278f3`)
computes signed and unsigned word products. The driver uses only direct
inputs. The vendor design also uses cascades.

Byte-exact reconstruction checks both CRCs, zero center words on block
data, DRP masks and the exclusion of RAM-mode LUT contents from frame ECC.
The full-width interleaving and width selections follow Project Combine's
[Virtex-5 BRAM collector](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/re/xilinx/ise-hammer/src/virtex5/bram.rs)
(SHA-256 `15afcddab8705f22885cc6fe7db6115f8dc1a61ed3e02b3981af08a848b7eb11`).

## Clock evidence

[clocks.csv](clocks.csv) lists 800 package/ball combinations. Up to two
BUFGs may use distinct dedicated input-only pads.

Blink confirms AH15 via south cell 4, BUFGCTRL0, GCLK0 and east
HCLK_ROW[0] in region 5. Serial loopback has the same spine and enables
this row selection in regions 3, 4 and 5. The second clock uses HCLK_ROW[1].
Each part has 10 or 20 eligible clock balls. All three original hashes
remain unchanged.

All other accepted paths follow the same Project Combine rule. Only
ILOGIC[1] exposes OUT_CLKPAD. Its CLK_IOB_S or CLK_IOB_N cell selects
lane 0 or 2 through CLK_PREV to BUFGCTRL I0. The first BUFG uses
index 0 (south) or 16 (north), the second 1 or 17. The database locates
S0, CE0, IGNORE1 and PRESELECT_I0, the corresponding GCLK buffer,
side-specific CLK_HROW selection, column HCLK buffer and IMUX_CLK.
Readback compares the complete clock pattern and decodes the register
mux and edge. Other clock pins and additional buffers are refused.

## Reference coverage

[references.csv](references.csv) records package, IDCODE, final FAR and
SHA-256 for each [TORC regression image](https://github.com/torc-isi/torc/tree/731b5a07af7ad5c7207916f1b457a41a948c41ae/src/torc/bitstream/regression).
Use the lower-case device name plus `.debug.bit` at that revision.
Each explicit FAR matches calculated order. The tests check frame count,
padding, defaults, ECC and CRC and reconstruct all bytes exactly.
Other packages use the same measured die and separate bond maps.
Every unused I/O pair, including unbonded sites, has minor 31 bits
0 and 63 set. The calculated configuration and CMT holes are excluded.
All other unused payload is zero.

No corresponding debug image was found for XQ5VLX85, XQ5VLX110, XQ5VLX30T, XQ5VLX110T, XQ5VLX155T, XQ5VLX220T, XQ5VLX330T, XQ5VSX50T, XQ5VSX95T, XQ5VSX240T, XQ5VFX70T, XQ5VFX100T, XQ5VFX130T, XQ5VFX200T.
These qualified models remain excluded.

## Evidence and readback

The 70 package builds across [Virtex-4](../open-virtex4/README.md) and
Virtex-5 share the method. Each build serializes the image, reads the header,
packets, two CRCs and all frames, checks Hamming ECC, decodes the tile words,
then reconstructs the bytes. Readback walks the selected muxes backwards
from the sink pins without using the router's paths. It checks the sources,
pin modes, clock, FF controls, LUT truth tables and carry functions against
the Yosys cells. Extra configuration bits are refused. The comparison uses
the deterministic placement to identify sites and the same Project Combine
tables, wire links and defaults as the writer. Errors in that shared mapping
can survive readback. The decoded simulation model uses the observed mux
selections and logic fields.

These published XC5VLX110T-FF1136 images were parsed and re-encoded byte
for byte, including the original metadata. Each contains 23,680 addressed
frames and 32 row pads of 41 words each. The TORC debug stream has an
explicit address for every frame. Its row pads have no FDRI packet header.
All three files passed both CRCs and all frame ECC checks.

| Published image | SHA-256 | Observations |
|---|---|---|
| [TORC empty debug](https://raw.githubusercontent.com/torc-isi/torc/731b5a07af7ad5c7207916f1b457a41a948c41ae/src/torc/bitstream/regression/xc5vlx110t.debug.bit) | `afe49554857a04517a299da25e9d3d09d8f4c2bb0bf22963d51e82dfab00acbf` | Every unused tile on this die. Exactly 400 I/O tile pairs have bits 0 and 63 set in minor 31 (IODELAY DELAY_SRC = DATAIN). All other payload bits outside ECC are zero. |
| [XUPV5 blink](https://raw.githubusercontent.com/tba109/xupv5-lx110t-blink/d696455ba3a8317197bec89f65f445f13b06c749/blink/blink_top.bit) | `60e657db32f0693b07d593def16d9850bc67abab3e6a7e8d41a9e7c0e3132458` | 256 active INT muxes, AH15 clock, E9 inverted reset, AF13 output, direct D1/T1 bypass, drive and slew, global clock path, counter LUT, carry cascade, XOR mux and FF fields. |
| [XUPV5 serial loopback](https://raw.githubusercontent.com/tba109/xupv5-lx110t-serial_comm/f85233c1d6eb76921b3d94782aa029d35892e760/loopback_top.bit) | `3577d598bf2cc7faf305205392bf08cc07349cc3c99e6602c1b336f5f185a006` | 734 active INT muxes. |

The [blink constraints](https://github.com/tba109/xupv5-lx110t-blink/blob/d696455ba3a8317197bec89f65f445f13b06c749/pin_assignments.ucf)
have SHA-256 `3ee992534e648e93f558f7461e5caf4e4c644d5cfff4f3c2f747fad32a8f5b9b`.
The measured output bits match the database's LVCMOS25 profile. That
match does not establish the actual board bank voltage. The tests check
all INT codes and selected active features. Other reference fields round-trip
as tile bits. No complete functional reconstruction of the published systems
is claimed. FF1738 uses the same die defaults and the separate BOND11 map.
The synthesized examples cover bidirectional operation and all four register control variants.

## Reproduction

The source for pin, device, speed, routing and electrical data is
[Project Combine virtex5.txt](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/virtex5.txt)
(0BSD, SHA-256 `17b65e5d9ae3a4edcd42c0133ec3becb7f6ae698548c5717e2bd6661c98aaeac`).
Frame order, FAR, bit placement, packet CRC and ECC follow the same
[revision](https://github.com/prjunnamed/prjcombine/tree/234343d23e737e57f2727630e19008b509d7d522/public).
The relevant files and SHA-256 hashes are

| Path under public | SHA-256 |
|---|---|
| virtex4/src/expand/virtex5.rs | `35436f915c922a0126cb3e2d4f7113f03dfa9e425ed33a5e57afaa188f7fe559` |
| virtex4/src/expanded.rs | `18e3572c3060ee04b2fddd3c0fcf5d2ab1db30444222d5a7bd92ea5f0c2a66f3` |
| xilinx-bitstream/src/packet.rs | `ab7ae3bb2a28725144b717a006b288a4bec991acef5ea4d50dd77cd48c760f79` |
| xilinx-bitstream/src/parse.rs | `b89558802625b14d783af834c0fda9154789c89d6ff5836e37505d3f4fe7ba84` |

The I/O geometry also follows [chip.rs](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/virtex4/src/chip.rs)
(SHA-256 `4d8a64daa95fb9520c614eef1443aea48be434af93b85d968c4f5284786f01dd`).

## Tests and performance

```
python scripts/open_virtex5_tables.py --database virtex5.txt
python tests/nextpnr/test_open_virtex5.py --yosys YOSYS --iverilog IVERILOG --vvp VVP --sweep --scale --every-bit --vendor FOLDER
```

The generator reads the pinned text database and `references.csv`.
For offline smoke tests omit the last four options and folder. The
default run took 21.15 seconds and compared 5,010 simulation vectors.
`--sweep` builds every catalog part with the public driver, reopens
and simulates each, checks the CSV and checks distinct clock selections
for every listed ball. Add `--all-clocks` to `--sweep` to place, route,
encode and read back the synthesized counter again on each listed clock
ball. The separate check reused one synthesized module and passed all
800 combinations. `--csv FILE` writes a candidate sweep instead.
`--vendor FOLDER` checks the original published files linked above,
plus every debug image in the manifest when combined with `--sweep`.

On 2026-12-24 Windows Python 3.13.5 and Yosys 0.70+post passed 87,051
simulation comparisons with the sweep. All 3,053 tested single-bit changes
in the counter's programmed fields, active mux fields and enabled clocks
were rejected after transport checks. Three changes also received fresh
ECC and CRC. Other tests cover damaged packets, truncation, dual-clock
fields, falling edges, unsupported parts, invalid pads and three clocks.
Different synthesis versions may change the hashes.

Single wall-clock measurements for XC5VLX110T-FF1136, including synthesis,
went from 2.898 to 2.755 s for the counter and 2.857 to 2.706 s for wide.
The machine was shared. Profiling identified repeated search of unrelated
IMUX endpoints and CRC work on empty frames. Filtering terminal edges,
reusing verified routing trunks and tabulating 32-frame zero runs retain
all readback checks. High fanout routing starts with nearby branches and
retries from the entire tree if necessary.

The `--scale` shift registers on XC5VLX110T-FF1136 include pads and BUFG.
The old profile could not place 500 registers in its single region and
refused over 512 total cells. These are regular pipelines, with no claim
that arbitrary designs of the same size will route.

| Cells | Regions | Muxes | Total s | After synthesis s |
|---:|---:|---:|---:|---:|
| 500 | 8 | 1,617 | 3.035 | 0.273 |
| 2,000 | 8 | 6,094 | 3.601 | 0.538 |
| 5,000 | 8 | 15,100 | 5.480 | 1.607 |
| 5,000 with shared enable | 8 | 28,267 | 6.442 | 2.703 |

The shared-enable case drives 4,995 registers from one enable. In a
separate 1,000-register test the nearby-branch search reduced single-run
post-synthesis time from 872 to 448 ms with 5,791 muxes in both runs.

## Integration

Ship `scripts/open_virtex5.py`, `scripts/open_virtex5_codec.py`,
`scripts/open_virtex5_route.py`, `scripts/open_virtex5_check.py`,
`scripts/open_virtex5_blocks.py`, `scripts/open_tristate.py`,
and `lib/open_virtex5.json.gz`. The standalone driver runs with
`python -I -B`. The CLI catalog is `lib/open_virtex5.tsv`. The driver
does not read the TSV.
