# Vendor-free Virtex-4 bitstreams

The [catalog](../../lib/open_virtex4.tsv) covers all 17 commercial XC4V
models in the pinned database, 8 distinct package names and 29 pairs.
[sweep.csv](sweep.csv) gives the exact part, pin count, cells, switches,
size and SHA-256 for each build. **Unverified on hardware.** There is no
timing model. These examples do not describe board wiring or bank voltages.

## Build

Use a fresh output directory and substitute the path to Yosys.
For another device, use the lower-case part name plus `.pcf` in this folder
with the matching `--device`. Constrain each port bit with `set_io PORT BALL`.
Repeat `--source` for additional Verilog or SystemVerilog files.

```
python scripts/open_virtex4.py --device XC4VLX25-FF668 --source results/open-virtex4/top.v --pcf results/open-virtex4/xc4vlx25-ff668.pcf --top top --yosys YOSYS --out build-v4
python scripts/open_virtex4.py --device XC4VLX25-FF668 --source results/open-virtex5/dual.v --pcf results/open-virtex4/dual.pcf --iostandard LVCMOS33 --top top --yosys YOSYS --out dual-v4
```

Expected `design.bit` SHA-256 with Windows Yosys 0.70+post

| Example | SHA-256 |
|---|---|
| Counter | `252ca32278637591dc506ba9ad31848d6c5297e53c012b342c4b21528a0d1507` |
| Dual clock | `8f00129dc4220020b0d14e6aa0c6d04736d0f547f99b5e0c8646a526fc8cff45` |

The accompanying `summary.json` keeps `clock_pin` for the first clock
and adds `clock_pins` and zero-based `clock_regions`. A refusal returns
1 without creating an image. Each Yosys process has private TEMP and TMP.

## Placement and logic

LUT1 through LUT4 implement logic and arithmetic. Placement uses
CLB slices 0 and 2, which both have FF_SR_ENABLE, with one function
per slice. Routing uses OMUX, doubles and hexes common to ordinary
and break tiles. Dedicated carry is excluded.

Large designs walk adjacent sites in alternating column directions
across clock regions. PowerPC rectangles and GT columns are excluded
from data routing. Designs can still fail to fit or route. The driver
accepts up to 6,000 cells including pads, 1 MiB per source, 4 MiB total
source, 1 MiB PCF, 32 MiB Yosys JSON and 7 MiB per image.

FDRE, FDSE, FDCE and FDPE support both edges, enable and independent
initial and reset values. Yosys `_1` forms select the IMUX_CLK_OPTINV bit.
Unknown INIT bits become zero. IBUF, OBUF, OBUFT and IOBUF use CMOS inputs
and 12 mA slow outputs. Select a single design-wide `--iostandard` of
LVCMOS25 (default) or LVCMOS33, or write
`set_io -io_std LVCMOS33 PORT BALL` for every pad in the PCF. Project Combine PDRIVE/NDRIVE/PSLEW/NSLEW
values are 10/6/0/2 and 8/7/0/1 respectively. Verify bank supplies separately.

Wide muxes, latches, DCM/PLL, transceivers, alternate
startup settings, encrypted, partial or compressed images and speed-qualified
part strings are excluded.

## Inferred RAM and products

Use the same driver arguments as for the counter. This example writes
a signed 8 x 8 product to a 1,024 x 16 RAM and reads the old word on
a write. It uses one block RAM and one multiplier.

```
python -I -B scripts/open_virtex4.py --device XC4VLX25-FF668 --source results/open-virtex5/blocks.v --pcf results/open-virtex4/blocks.pcf --top top --yosys YOSYS --out blocks-v4
```

Expected `design.bit` SHA-256 with Windows Yosys 0.70+post
`759a50b3730028fa63813a70594ee0500c3a0202bc96cac661a7a8a9934555e8`. The summary reports `block_rams` and `multipliers` as
physical site counts, including zero for designs that use neither.

Each RAMB16 has 16,384 data bits and supports 1, 2, 4, 8, 16 or 32
data bits per port. DSP48 has 18 x 18 signed inputs.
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
Windows machine were 2.480 s before and 2.009 s after the block work,
with the same 139 switches and SHA-256. These measurements include
variable synthesis time. An isolated CLI run with the files listed for
deployment built the block example in 1.957 s with 793 switches.

### ML401 block evidence

Put `ml401_caches_synplify.bit` from the Milkymist revision linked below
in the test folder. Its 35 used RAMs contain zero data. Thirty have a
9-bit A port and four have a 36-bit A port. At X5Y32, both clocks select
HCLK0, both enables tie high, and address bits 3 through 13 are routed.
This is consistent with the byte memories and registered addresses in
[fmlbrg_datamem.v](https://raw.githubusercontent.com/tmatsuya/milkymist-ml401/8886e6385eebdccdbd7be792fc3ea2c52bbcfbac/cores/fmlbrg/rtl/fmlbrg_datamem.v)
(SHA-256 `0fe8f0e1d26165f9a75c8be16e84466845cbd44046ba8ddc814362773d6be1d8`).
The image also has four enabled DSP48s. Three have unregistered P and
OPMODE bits 0 and 2 tied high. The design includes a pipelined word product in
[lm32_multiplier.v](https://raw.githubusercontent.com/tmatsuya/milkymist-ml401/8886e6385eebdccdbd7be792fc3ea2c52bbcfbac/cores/lm32/rtl/lm32_multiplier.v)
(SHA-256 `da99771d6a8784908b20ac02b766fab928a12c29855301355059b505d12be762`).
These observations do not identify individual RTL instances. The driver
sets Project Combine's `UNK_ENABLE` as on the four active sites.
Nonzero startup data follows the pinned DATA vector and the existing
Virtex-4 bottom-half reversal. Frame parity masks block data and the
mutable subset of minor 19. ML401 cannot independently confirm the
nonzero data permutation or the parity of filled RAM frames.

## Clock evidence

[clocks.csv](clocks.csv) lists 640 package/ball combinations. Up to two
BUFGs may use distinct dedicated input-only pads.

The ML401 image confirms AE10 via south cell 2, BUFGCTRL0, GCLK0 and
west HCLK_ROW[3] in region 3. The second clock uses HCLK_ROW[2].
Project Combine also specifies IMUX_SPEC and OUT_BUFG wire support,
both CLK_TERM ends of the global spine and HCLK_TERM on the active
side of each used row. ML401 has all these bits. Adding eleven missing
support bits changed all four previously published hashes. The new
sweep rechecks all four with the same placement and mux counts.
Only global-capable rows of the 16-cell CLK_IOB tiles are eligible,
giving 16 or 32 dedicated balls per part.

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
LX, SX and FX12 have zero unused payload. FX20, FX40, FX60, FX100 and
FX140 have minor 19 values 0xc080 and 0x198 at offsets 10 and 18 in
each 32-row group on both GT columns. All other unused payload is zero.

No corresponding debug image was found for XQ4VLX25, XQ4VLX40, XQ4VLX60, XQ4VLX100, XQ4VLX160, XQR4VLX200, XQ4VSX55, XQR4VSX55, XQ4VFX60, XQR4VFX60, XQ4VFX100, XQR4VFX140.
These qualified models remain excluded.

Readback walks selected routing muxes from sinks to sources, compares
logic, clock, pin and control fields to Yosys and rejects unexplained bits.
The writer and reader share placement, database and connector maps.
Their common errors could survive readback. Simulation uses the decoded
muxes and logic fields.

## Measurements and sources

The XC4VLX25-FF668 [TORC debug image](https://raw.githubusercontent.com/torc-isi/torc/731b5a07af7ad5c7207916f1b457a41a948c41ae/src/torc/bitstream/regression/xc4vlx25.debug.bit)
and [ML401 Milkymist image](https://raw.githubusercontent.com/tmatsuya/milkymist-ml401/8886e6385eebdccdbd7be792fc3ea2c52bbcfbac/ml401_caches_synplify.bit)
both round-trip byte for byte with 5,892 addressed frames and 36 row pads
of 41 words. The lower half reverses the 1,280 tile data bits. The center
word holds HCLK data and 12-bit ECC. ML401 has SHA-256
`f838ae4361badbba120f027d3f446dbc5058735fcdede906d36b2ea5aa9392c0`,
3,977 nonzero frames, 84,366 active INT muxes and ten matching output
drive and slew profiles on outer columns. The tests also check selected
OLOGIC D1/T1, clock and FF fields. The 19 initial parity differences were
resolved with DRP, system monitor and BRAM masks. Unsupported functions
are retained as tile bits. This does not establish their semantics.

[Project Combine virtex4.txt](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/virtex4.txt)
(0BSD, SHA-256 `5cd6f14149e77b16001da400d2e63507c1e628f7e7cc9f75540c056a3d8f4662`)
provides device, package, speed, routing and electrical data. Geometry follows
[virtex4.rs](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/virtex4/src/expand/virtex4.rs)
(SHA-256 `f9e3ef815a7582b55bb962522bb3d6b83220bda6719574c8934efbae7fb40a43`).
The shared expanded.rs, packet.rs and parse.rs sources and hashes are
listed in the [Virtex-5 report](../open-virtex5/README.md).

The I/O geometry also follows [chip.rs](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/virtex4/src/chip.rs)
(SHA-256 `4d8a64daa95fb9520c614eef1443aea48be434af93b85d968c4f5284786f01dd`).

## Tests and performance

```
python scripts/open_virtex4_tables.py --database virtex4.txt
python tests/nextpnr/test_open_virtex4.py --yosys YOSYS --iverilog IVERILOG --vvp VVP --sweep --scale --every-bit --vendor FOLDER
```

The generator reads the pinned text database and `references.csv`.
For offline smoke tests omit the last four options and folder. The
default run took 13.59 seconds and compared 5,010 simulation vectors.
`--sweep` builds every catalog part with the public driver, reopens
and simulates each, checks the CSV and checks distinct clock selections
for every listed ball. Add `--all-clocks` to `--sweep` to place, route,
encode and read back the synthesized counter again on each listed clock
ball. The separate check reused one synthesized module and passed all
640 combinations. `--csv FILE` writes a candidate sweep instead.
`--vendor FOLDER` checks the original published files linked above,
plus every debug image in the manifest when combined with `--sweep`.

On 2026-12-24 Windows Python 3.13.5 and Yosys 0.70+post passed 63,039
simulation comparisons with the sweep. All 1,831 tested single-bit changes
in the counter's programmed fields, active mux fields and enabled clocks
were rejected after transport checks. Three changes also received fresh
ECC and CRC. Other tests cover damaged packets, truncation, dual-clock
fields, falling edges, unsupported parts, invalid pads and three clocks.
Different synthesis versions may change the hashes.

Single wall-clock measurements for XC4VLX25-FF668, including synthesis,
went from 1.856 to 1.843 s for the counter and 1.831 to 1.858 s for wide.
The machine was shared. Profiling identified repeated search of unrelated
IMUX endpoints and CRC work on empty frames. Filtering terminal edges,
reusing verified routing trunks and tabulating 32-frame zero runs retain
all readback checks. High fanout routing starts with nearby branches and
retries from the entire tree if necessary.

The `--scale` shift registers on XC4VLX25-FF668 include pads and BUFG.
The old profile could not place 500 registers in its single region and
refused over 512 total cells. These are regular pipelines, with no claim
that arbitrary designs of the same size will route.

| Cells | Regions | Muxes | Total s | After synthesis s |
|---:|---:|---:|---:|---:|
| 500 | 6 | 1,038 | 1.816 | 0.118 |
| 2,000 | 6 | 4,047 | 2.327 | 0.417 |
| 5,000 | 6 | 12,392 | 4.021 | 1.662 |
| 5,000 with shared enable | 6 | 19,017 | 4.691 | 2.033 |

The shared-enable case drives 4,995 registers from one enable. In a
separate 1,000-register test the nearby-branch search reduced single-run
post-synthesis time from 455 to 241 ms with 3,688 muxes in both runs.

## Integration

Ship `scripts/open_virtex4.py`, `scripts/open_virtex4_codec.py`,
`scripts/open_virtex5.py`, `scripts/open_virtex5_codec.py`,
`scripts/open_virtex5_route.py`, `scripts/open_virtex5_check.py`,
`scripts/open_virtex5_blocks.py`, `scripts/open_tristate.py`,
`lib/open_virtex4.json.gz` and `lib/open_virtex5.json.gz`.
The standalone driver runs with `python -I -B`. The CLI catalog is
`lib/open_virtex4.tsv`. The driver does not read the TSV.
