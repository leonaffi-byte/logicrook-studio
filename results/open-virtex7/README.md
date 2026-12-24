# Single-die Virtex-7 bitstreams

**Unverified on hardware.** These are offline configuration and readback tests.
The example PCFs use bonded balls chosen for routing tests. They are not board
constraints. No speed-grade timing, board voltage or external connection has
been checked. Do not use the examples to program a board.

## Build

Run from the repository root with Python 3.12 and the synthesis tools on PATH.
Use a fresh output directory. Repeat `--source` to add standalone Verilog or
SystemVerilog files.

```text
python -I -B scripts/open_virtex7.py --device XC7VX690T-FFG1761 --source results/open-virtex7/top.v --pcf results/open-virtex7/top.pcf --top top --yosys fpgaflow-synth.exe --out build/v7
python -I -B scripts/open_virtex7.py --device XC7VX980T-FFG1930 --source results/open-virtex7/top.v --pcf results/open-virtex7/xc7vx980t-ffg1930.pcf --top top --yosys fpgaflow-synth.exe --out build/v7-large
python -I -B scripts/open_virtex7.py --device XC7V585T-FFG1761 --source results/open-virtex7/small.v --pcf results/open-virtex7/hr.pcf --top top --yosys fpgaflow-synth.exe --out build/v7-hr
```

Success writes `design.bit` and `summary.json`. The following image hashes were
measured with the Windows Yosys 0.70+post executable (SHA-256
`d6e4f037fe9566d8f61461bfcb3cff062742d3a2934851a57c077f934969b5e0`).

| Part | Bytes | Switches | SHA-256 |
| --- | ---: | ---: | --- |
| XC7VX690T-FFG1761 | 28734903 | 168 | `20d159a43bf3a498a5e02298467aa9ae725ee0a5ead637b8c622e7e7ddd6b877` |
| XC7VX980T-FFG1930 | 35315255 | 552 | `cb64d1fc4e565e34851141eb7df7a91fe1b10fc18a199c8108f475a1c3784da9` |
| XC7V585T-FFG1761 | 20174950 | 138 | `8fc3f17ca4e0a36b70560862a58b4dc580b0fce6bc72ed3a54f69f44e213a514` |

Other Yosys versions can produce different netlists. The first command with
WSL Python 3.12.3 and Yosys 0.33 passed readback with 167 switches and hash
`7250450b9d0f11070d847f2344658ca376f58ce261c7b69681ea105049055ba1`.

## Scope

The catalog in `lib/open_virtex7.tsv` has 32 model/package pairs, 10 models
and 15 package names. Its columns are `family device part package luts ios
clocks block_rams speeds`. The speed lists are database metadata. Select a
model and package without a speed suffix. LUT, I/O, clock and block RAM counts
describe the silicon. The driver uses a subset of these resources.

| XC model | XC pairs | XQ pairs |
| --- | ---: | ---: |
| XC7V585T | 2 | 2 |
| XC7VX330T | 4 | 2 |
| XC7VX415T | 6 | 0 |
| XC7VX550T | 2 | 0 |
| XC7VX690T | 6 | 4 |
| XC7VX980T | 3 | 1 |

* Each PCF line is `set_io [-io_std STANDARD] PORT BALL`. Cover every port
  bit exactly once. Use a single standard throughout a design. LVCMOS18 is
  the default for HP and HR banks. LVCMOS25 and LVCMOS33 require all HR pads.
  Outputs use 12 mA and slow slew. The low-voltage HR setting applies to
  the entire bank. Inputs and bidirectional pads require paired sites.
  Single sites at bank ends can be outputs.
* LUT1 through LUT6, CARRY4, both edges of FDRE/FDSE/FDCE/FDPE, enables,
  tri-state outputs, bidirectional pads and two global clocks are supported.
  Use `--widemux` for MUXF7/MUXF8 inference. The shared synthesis front end
  resolves high-impedance choices and isolates each Yosys temporary directory.
* Each clock needs its own single-ended input. The fabric routes it to the
  I0 input of a southern BUFGCTRL, followed by global repeaters, a BUFHCE
  and a leaf shared by two adjacent columns. The input path has no dedicated
  clock routing or timing guarantee.
* Placement uses one slice per logic cell and limits each carry chain to
  one 50-row region. Simultaneous use of a bit's sum and carry through the
  same output mux is refused. The router avoids bidirectional long wires,
  edge reflections, PCIe and configuration cutouts. Routing may fail well
  below the 6000-cell input limit. VX550T shares VX690T frame geometry.
  Its smaller capacities come from DS180 v2.6.1 page 5. Placement and
  routing stay within the span of regions with bonded I/O on that package.
* No LUT RAM, SRL, transceiver, PLL/MMCM or differential primitive
  mapping. Synthesis may implement inferred functions with ordinary logic.
  Multi-die V2000T, VX1140T, VH580T and VH870T are excluded because the
  configuration streams for all dies could not be verified. XC7VX485T and
  XQ7VX485T remain on the separate OpenXC7 route.

## Block RAM and multipliers

```text
python -I -B scripts/open_virtex7.py --device XC7VX690T-FFG1761 --source results/open-virtex5/blocks.v --pcf results/open-virtex7/blocks.pcf --top top --yosys fpgaflow-synth.exe --out build/v7-blocks
```

This builds one RAMB36E1 and one DSP48E1. The 49 cells use 797 switches.
The SHA-256 of `design.bit` is
`9cb6cc18c0a1fe6f3d3a16b74267ee8a4dbf1b6ad6097763b676d9a0fd992710`.
The summary reports physical counts in `block_rams` and `multipliers`.

Each RAM holds 32,768 data bits. Both halves are active. Supported widths
are 2, 4, 8, 16 and 32. Unknown initial bits become zero. Each port uses
a rising edge and an enable. Widths 16 and 32 allow one write enable per
byte. Single-port, simple dual-port and true dual-port RAMs can share a
clock with `READ_FIRST` or `WRITE_FIRST`. Simple dual-port RAM also supports
separate write and read clocks. Independent clocks use `WRITE_FIRST`.
Yosys gets no cross-port collision guarantee in this mapping. Avoid
simultaneous access to one address across clocks when either port writes.
Simultaneous writes to one address are undefined even with a shared clock.

The DSP implements a signed 25 by 18 product. Yosys can extend unsigned
inputs or split larger products. Registers use slices. On overflow the
driver retries synthesis with fewer inferred blocks. Placement starts
near the median pad. Some designs still exceed routing or logic limits.
Explicit primitives, parity data, built-in FIFO mode, RAM ECC, cascades,
internal registers and DSP accumulation are unsupported.

The standalone driver needs these files in their relative locations.

* `scripts/open_virtex7.py`, `scripts/open_virtex7_codec.py`,
  `scripts/open_virtex7_check.py`, `scripts/open_virtex7_route.py`
* `scripts/open_virtex6.py`, `scripts/open_virtex6_codec.py`,
  `scripts/open_virtex6_check.py`, `scripts/open_virtex6_route.py`
* `scripts/open_virtex5_blocks.py`, `scripts/open_tristate.py`
* `lib/open_virtex7.json.gz`, `lib/open_virtex6.json.gz`

The CLI catalog is `lib/open_virtex7.tsv`. The driver does not read the TSV.

## Readback and evidence

Every build reconstructs and compares the header, packet sequence, IDCODE,
FAR writes, FDRI length, both CRCs and startup sequence. It checks 101-word
frames, two pad frames per row, the 13-bit ECC in word 50 and a byte-exact
frame re-encoding. The decoder masks LUT RAM/SRL contents and checks for
zero ECC on block RAM frames. Each RAM column has 128 data frames.
The decoder interleaves the two data halves and skips word 50. It checks
the contents, widths, modes, address muxes, clocks, enables, write lanes,
data pins and power gating. It also checks DSP operand and result pins,
control inputs and register bypasses.

A fresh placement from the synthesized module identifies the used sites.
The checker recovers selected switches from the bytes, walks every sink to
its driver, checks pin and clock selections, evaluates local truth tables
and checks for unexplained bits. The writer and reader share the generated
tables and placement rules. The test harness simulates the recovered Verilog
beside the input RTL. A round trip alone cannot validate a shared table error.

`sources.csv` records the URLs, revisions and file hashes. The table generator
uses Project Combine's 0BSD database, the DS180 capacity exception above,
and two ILOGIC input-polarity locations from Project X-Ray. The latter are
also visible in vendor images. The independent checks cover the following.

* VC709 `vc709_10g_interface.bit` and NetFPGA-SUME `reference_nic.bit`
  (XC7VX690T-FFG1761) round-trip byte for byte. They contain 940 and 2274
  memory-mode LUTs respectively, each with one nonzero block RAM column in
  one region. The latter image also verifies right-bank input polarity.
* The VC709 RAM at X31Y185 matches all 128 data INIT vectors in the
  published PicoBlaze `clock_control_program.vhd` from the same revision.
  The comparison covers 32,768 data bits, including 1,273 ones. It also
  checks both ports' widths, write modes and power gating. It excludes
  parity bits. No matching program was established for the SUME image.
  Neither image independently verifies the multiplier.
* VC707 `ip_clk.bit` (XC7VX485T-FFG1761) round-trips byte for byte. The
  checker traces all eight LED pads to registers and verifies their initial
  and asynchronous reset pattern against `ip_clk.v` and `ip_clk.xdc`.
  A VC707 Ethernet image that ISE wrote in 2014, also listed in the CSV,
  has one frame of 6,683 whose ECC does not match, FAR `00424c9f` in a
  transceiver column. The difference is exactly one bit, the clock output
  selection of the reference clock buffer (`MUX_CLKOUT` in `GTX_COMMON`),
  which is set but not counted in the ECC. The decoder refuses the image.
  The driver never writes transceiver columns.
* No vendor image was checked for XC7V585T, XC7VX330T, XC7VX415T,
  XC7VX550T, XC7VX980T or any XQ device. Only XC7VX690T-FFG1761 had
  vendor-image evidence among catalog entries.
* The pinned OpenXC7 XOR from `results/open-xc7/top.v` and `pins.xdc`
  passed the separate xc7frames2bit decoder. The test checks the payload
  hash excluding the date-bearing header, all three routes, the 64-entry
  truth table and 88 set bits. That reference uses CRC resets. The driver
  always emits and requires CRC writes.
* 2886 comparisons check shared CLB, INT, BUFG, HROW, repeater, HCLK,
  IOB18 and OLOGIC features against the VC707 Project X-Ray database.
  Another 23 check the shared HR fields, including the bank bias, against
  the Artix-7 database. This checks selected features, not every routing arc.

## Reproduce

```text
python -I -B scripts/open_virtex7_tables.py --database PATH/virtex7.txt --out lib
python -I -B tests/nextpnr/test_open_virtex7.py --yosys fpgaflow-synth.exe
python -I -B tests/nextpnr/test_open_virtex7.py --yosys fpgaflow-synth.exe --sweep --jobs 3
```

The tests require Icarus Verilog and vvp on PATH or `--iverilog` and `--vvp`.
The full sweep synthesizes the common design once, then places, routes,
encodes, decodes and simulates it separately for all 32 pairs. The other
seven builds exercise the two-stage carry chain, rising and falling edges,
two clocks, nested floating outputs, LUT widths, HR voltages and wide muxes.
The suite compares against `sweep.csv`. To record a fresh candidate use
`--sweep --csv PATH`. The worker limit is four. The 39 simulations make
68,313 comparisons. Negative tests include damaged packets, clocks,
LUTs, pins and routes, a third clock, bad PCFs and unsupported primitives.

Optional checks take local files only. Pass `--vendor DIR` with the three
passing images above, `--xray DIR` with the 14 Virtex-7 segbits files,
`--hr-xray DIR` with the three Artix-7 segbits files, and
`--openxc7 PATH/design.bit` with the independent XOR image. The input
filenames match `sources.csv`. No vendor images are distributed here.

Use `--blocks` for the full RAM and DSP tests. This adds random initial
data at every width, both single-port modes, simple and true dual ports,
byte writes, two clocks, corrupted images and a capacity retry. The retry
limits the inventory to one RAM and two DSPs. The first mapping uses two
RAMs and three DSPs. The second fits and passes simulation. Combining
`--blocks --sweep` also builds and simulates the block example on all 32
model/package pairs, including HP and HR banks and both die halves. For the independent
program comparison, pass `--block-vendor DIR` with `vc709_10g_interface.bit`
and `clock_control_program.vhd` from `sources.csv`.

## Measurements

On the shared machine the VX690T counter took 3.73 s before block support
and 2.05 s in the final isolated build. Both used 20 cells and 168 switches.
The block example took 2.17 s in isolation. Placing blocks near the pads
reduced its switch count from 2,902 to 797. These are individual runs.
Machine load varied.


On the shared Windows i7-14700 the first registered-XOR build on
XC7VX980T-FFG1930 took 3.39 s and 258 switches. Profiling found 2.84 s
of 3.31 s waiting for subprocess output. Moving the starting placement
near the median pad reduced the same seven-cell design to 88 switches
in 3.33 s. Its ports clk, a, b and q used J21, J20, K21 and H20.
The larger 20-cell counter example above took 5.76 s, with a peak driver
working set of 139.3 MiB and a sampled process-tree peak of 176.2 MiB.
These are individual wall times under shared load.
