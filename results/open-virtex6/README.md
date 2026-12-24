# Vendor-free Virtex-6 bitstreams

The [catalog](../../lib/open_virtex6.tsv) contains all 84 model and package
pairs in the pinned database, spanning 36 models and 13 distinct package names.
There are 56 XC pairs and 28 XQ pairs. Each has a [counter build](sweep.csv)
and simulated readback. **Unverified on hardware.** No timing, board wiring,
supply voltage or speed-grade check is implied. Use the PCFs as examples only.

## Build and integration

Run from the repository root with Python 3.12 or later and a fresh output
directory. Substitute the executable path for YOSYS. Repeat `--source` for
multiple Verilog or SystemVerilog files.

```
python -I -B scripts/open_virtex6.py --device XC6VLX240T-FF1156 --source results/open-virtex6/top.v --pcf results/open-virtex6/xc6vlx240t-ff1156.pcf --top top --yosys YOSYS --out v6-counter
python -I -B scripts/open_virtex6.py --device XC6VLX240T-FF1156 --source results/open-virtex6/dual.v --pcf results/open-virtex6/dual.pcf --top top --yosys YOSYS --out v6-dual
python -I -B scripts/open_virtex6.py --device XC6VLX240T-FF1156 --source results/open-virtex6/mux.v --pcf results/open-virtex6/mux.pcf --top top --yosys YOSYS --widemux --out v6-mux
```

Expected `design.bit` SHA-256 on Windows with Yosys 0.70+post

| Example | SHA-256 |
|---|---|
| Counter | `5125b2ac1895c1ba3d91ce98e8eef44f097774216fb3ac69dff44744c25b6686` |
| Dual clock | `41e221e67a8e7c9c743a88a29023aaf1e0b14beec9e38c880c129a756377febb` |
| 16-to-1 mux | `39a13a097ef12c7428989799a992c7ae3f49b28fda17747f8fd248095ab797c4` |

For other parts use the lower-case catalog part plus `.pcf` with `top.v`.
Every port bit needs one `set_io PORT BALL`. The only supported standard
is LVCMOS25, also accepted via `--iostandard LVCMOS25` or
`set_io -io_std LVCMOS25 PORT BALL`. Outputs are 12 mA slow.
Each synthesis call gets private TEMP and TMP. The driver resolves tri-state
logic before synthesis. It writes `summary.json` and `design.bit` only after
readback succeeds. Refused builds return 1 and leave no image.

Ship these files in their relative locations

- `scripts/open_virtex6.py`
- `scripts/open_virtex6_codec.py`
- `scripts/open_virtex6_route.py`
- `scripts/open_virtex6_check.py`
- `scripts/open_virtex5_blocks.py`
- `scripts/open_tristate.py` (existing shared dependency)
- `lib/open_virtex6.json.gz`

The standalone driver runs with `python -I -B`. The CLI catalog is
`lib/open_virtex6.tsv`. The driver does not read the TSV.

The catalog columns are `family device part package luts ios clocks block_rams speeds`.
Capacities refer to the silicon. The 159 speed and package combinations are
metadata. The driver takes model and package only. The summary includes
`part`, `family`, `sha256`, `bytes`, `readback`, `pins`, `switches`, `cells`
by primitive, `clocks`, `clock_pin`, `clock_pins`, zero-based `clock_regions`,
`iostandard`, `drive_ma` and `slew`.

## Implementation and limits

The codec uses 81 big-endian words per frame, 40 rows per clock region,
the middle word for HCLK and 13 ECC bits, two zero pad frames per row,
and block, bottom, region and column starting at FAR bits 21, 20, 15 and 7.
It walks the upper regions first, then the lower regions outward from the
center. It checks the ID, both packet CRCs, frame ECC including applicable
DRP masks, and reconstructs the entire stream. Empty debug images set
BANK.QUIET at HCLK minor 41 bit 31 in each I/O bank. The active reference
designs clear this field. The writer uses the active COR0 profile and
leaves unused transceivers at the empty-image settings. It does not attempt
to reproduce vendor configuration of unused IP.

Placement uses one function per CLB tile and a subset of the available
slice registers. Routing uses single, double and quad wires, avoiding GT,
configuration and PCIe holes. LUT1 through LUT6, CARRY4, FDRE, FDSE, FDCE,
FDPE, falling-edge variants, enables, IBUF, OBUF, OBUFT and IOBUF are
supported. Unknown INIT bits become zero. Carry chains stay within 40
consecutive tiles of one column and region. A stage cannot expose both
the sum and carry on one output mux. Optional `--widemux` requests
Yosys wide-mux inference. MUXF7 takes D and C through CX. MUXF8 takes
the two F7 paths through BX with CX and AX high. Each external input
uses an identity LUT. This simple placement spends extra LUTs.
The PWM reference exercises F7. F8 relies on the database, UG364 and
simulation, without a matched vendor F8 design.

Up to two independent input-only clocks use the positive global pads in
[clocks.csv](clocks.csv). They select GIOB through southern BUFGCTRL0/1,
GCLK0/1, BUFHCE11/10 on the required side of the CMT, HCLK buffers and
LCLK7/6 in the selected half-column. Eight pads per pair were exercised.
The J9 reference checks a differential source's positive clock path.
The driver accepts single-ended LVCMOS25 inputs only.

Readback starts from the finished bytes and a fresh placement of the
synthesized netlist. It traces mux selections back from every sink, decodes
the bonded clock source, checks clock and pad settings, compares local
truth tables and register functions, and rejects extra configuration bits.
The simulation model uses these observed selections. The writer and
reader share placement, geometry, device tables and wire connectivity.
A shared error can survive these tests.

SRLs, latches, differential I/O, PLL/MMCM, GT,
PCIe, non-global clock routes, timing analysis, compression, encryption
and partial configuration are excluded.
The limits are 6,000 cells including buffers, 1 MiB per RTL file, 4 MiB
total RTL, 1 MiB PCF, 32 MiB netlist and 32 MiB image. Fit and routing
are design dependent.

## Inferred RAM and products

Use the same driver arguments as for the counter. This example writes
a signed 8 x 8 product to a 1,024 x 16 RAM and reads the old word on
a write. It uses one block RAM and one multiplier.

```
python -I -B scripts/open_virtex6.py --device XC6VLX240T-FF1156 --source results/open-virtex5/blocks.v --pcf results/open-virtex6/blocks.pcf --top top --yosys YOSYS --out blocks-v6
```

Expected `design.bit` SHA-256 with Windows Yosys 0.70+post
`a212d05d596c2eaddcdf3efe119ca1f35af07a77aae9377b179c4438bdae9628`. The summary reports `block_rams` and `multipliers` as
physical site counts, including zero for designs that use neither.

The mapper uses both halves of a RAMB36E1 together for 32,768 data bits
at widths 2, 4, 8, 16 or 32. DSP48E1 has 25 x 18 signed inputs.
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
Windows machine were 3.279 s before and 1.947 s after the block work,
with the same 129 switches and SHA-256. These measurements include
variable synthesis time. An isolated CLI run with the files listed for
deployment built the block example in 1.891 s with 684 switches.

When a RAM or multiplier is present, the route search accounts for
detours around hard blocks. The 32-bit dual-port test with enable at
A31 previously exhausted the search at X62Y122. It now routes and
passes readback with 3,189 switches.

### ML605 block evidence

Place `topv.bit` from the ML605 references below and the original
[Boot.coe](https://raw.githubusercontent.com/grantea/mips32r1/12dd980c78cf170a283969970f11e79e7aa105e9/Hardware/XUPV5-LX110T_SoC/MIPS32-Pipelined-Hw/src/BRAM/Boot.coe)
(SHA-256 `755c35a56d7c391371061eed9ead78c8dd5cc7f99b538cf39ff3392976c8d117`)
in the test folder. The [core settings](https://raw.githubusercontent.com/takagiwa/mips32r1_ml605/29d0f149469b158a13cc474df825d89d5d3de4f4/cores/BRAM_592KB_2R.xco)
(SHA-256 `9f9c7157bfa15427e776dfc6980d355fed0fbaf1e91557f75abb33eb8dca345e`)
specify true dual-port RAM, 151,552 x 32, WRITE_FIRST on both ports
and registered outputs. All 148 configured sites match the two four-bit
halves per byte and the write and register settings. The test checks
clock and write-enable selections on the first bank. Low-to-high byte
banks at X36Y165, X73Y150, X62Y210 and X73Y170 recover the same 1,033
words as the [XUPV5 design](../open-virtex5/README.md#xupv5-block-evidence).
The rest of the data is zero. Eight DSP48E1s have multiplication enabled,
OPMODE bits 0 and 2 high and AREG, BREG, MREG and PREG bypassed.
These checks do not reconstruct the complete processor or its cascades.

Project Combine supplies BRAM_F pins and the legacy BRAM attribute
table in the pinned database. The [Virtex-6 BRAM collector](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/re/xilinx/ise-hammer/src/virtex6/bram.rs)
(SHA-256 `9771e5aa5c83f64056aad7f6ef273299325112bec6b429a35cbd7f3a0c602e4b`)
gives the alternating low/high half data order and full-width controls.

## Evidence

[Project Combine virtex6.txt](https://raw.githubusercontent.com/prjunnamed/prjcombine/234343d23e737e57f2727630e19008b509d7d522/databases/virtex6.txt)
(0BSD, SHA-256 `54027585a9a90b86d542e782b93fd07debfd5cc3e68042ce2d1c2df872cda1f5`)
supplies the exact models, bonds, speed combinations, IDCODEs, tile
attributes, routing and drive codes. The implementation follows these
files at the [same revision](https://github.com/prjunnamed/prjcombine/tree/234343d23e737e57f2727630e19008b509d7d522/public).

| Path under public | SHA-256 |
|---|---|
| virtex4/src/expand/virtex6.rs | `1dcfaf207f6424d9fad3790389e73c49996bc1c710028bc46a130d8b8db93842` |
| virtex4/src/chip.rs | `4d8a64daa95fb9520c614eef1443aea48be434af93b85d968c4f5284786f01dd` |
| virtex4/src/expanded.rs | `18e3572c3060ee04b2fddd3c0fcf5d2ab1db30444222d5a7bd92ea5f0c2a66f3` |
| xilinx-bitstream/src/packet.rs | `ab7ae3bb2a28725144b717a006b288a4bec991acef5ea4d50dd77cd48c760f79` |
| xilinx-bitstream/src/parse.rs | `b89558802625b14d783af834c0fda9154789c89d6ff5836e37505d3f4fe7ba84` |

| Xilinx reference and use | SHA-256 |
|---|---|
| [UG360 v3.9](https://0x04.net/~mwk/xidocs/ug/ug360.pdf), pp. 87, 97, 111, stream lengths, LX/HX/SX IDs and frames | `21195b2efba0c3fbba7e07e6c50c1987508483530a76a2c985942c01b80bd3c5` |
| [UG361 v1.6](https://0x04.net/~mwk/xidocs/ug/ug361.pdf), SelectIO and LVCMOS25 | `0bf0e028f3f560e5326153c645e6bb5aba62d41783e6440390629b9e0e9976be` |
| [UG362 v2.5](https://0x04.net/~mwk/xidocs/ug/ug362.pdf), inner banks, eight global pin pairs and regional clock resources | `028d716ffb033da1eff6b2bbf6799fe20c0e15fd417fd7fb0137a1e7bad04e47` |
| [UG364 v1.2](https://0x04.net/~mwk/xidocs/ug/ug364.pdf), slice resources, carry, figures 20, 22, 23 and 25 for mux and select order | `9e04e4c022182af3661ccaa74739ce43def08415a7b0c95db3688b385e89254e` |
| [DS150 v2.5](https://0x04.net/~mwk/xidocs/ds/ds150.pdf), resource and package tables, four LUTs and eight registers per slice | `fd086068eb64895bb1ebb6155943f1dc4159b49758bd4d2d0db09747925e203b` |

## Vendor comparisons

[references.csv](references.csv) lists one ISE debug image per XC model,
including low-power and CX variants. Fetch `<lower-case device>.debug.bit`
from [TORC regression at 731b5a07af7ad5c7207916f1b457a41a948c41ae](https://github.com/torc-isi/torc/tree/731b5a07af7ad5c7207916f1b457a41a948c41ae/src/torc/bitstream/regression).
The tests verify SHA-256, every explicit FAR, unused tile settings, CRC,
ECC and byte-exact reconstruction for all 26. The normal empty image
[Virtex6UnitTest.reference.bit](https://raw.githubusercontent.com/torc-isi/torc/731b5a07af7ad5c7207916f1b457a41a948c41ae/src/torc/bitstream/Virtex6UnitTest.reference.bit)
for XC6VLX75T-FF484 has SHA-256
`5dae77759badcc71028a10b2f039c311e616759334ecc0a03e3e720a04446f7c`.
Its [XDL](https://raw.githubusercontent.com/torc-isi/torc/731b5a07af7ad5c7207916f1b457a41a948c41ae/src/torc/bitstream/Virtex6UnitTest.reference.xdl)
has no instances or nets, SHA-256
`c98d553129078b56b4539a6f70d21575f7875ba082be3a787acec32e318d2b2f`.

No vendor image was found for XQ6VLX130T, XQ6VLX130TL, XQ6VLX240T,
XQ6VLX240TL, XQ6VLX550T, XQ6VLX550TL, XQ6VSX315T, XQ6VSX315TL,
XQ6VSX475T or XQ6VSX475TL. These models are present in Project Combine
with the same die geometry and ID as the corresponding XC entries.
Every XQ build uses its listed bond. Alternate packages without a
reference image rely on the same die check and their own bond maps.

Three active XC6VLX240T-FF1156 images passed byte-exact reconstruction.
The matched source files and hashes below identify the designs.
The decoder checks selected active features, with no claim of complete
functional reconstruction of the PWM or ADC systems.

| File under [ML605 learning projects at c9f818ef0df38c20decc4fd0088b1fc31ced1661](https://github.com/DhiaKessad/Verilog-Virtex-6-ML-605-Learning-Projects/tree/c9f818ef0df38c20decc4fd0088b1fc31ced1661) | SHA-256 |
|---|---|
| fulladder/fulladder.bit | `f41322ecb22e998153168a41b79affdc034ae9161510dbbb823987938b457fd0` |
| fulladder/fulladder.v | `4b3e538de0322bf2a43b62e50e4630fe4f277f77d2a7dffe6ebd87b53d2396d4` |
| fulladder/fulladder.ucf | `20b0f3a13507b9239b1eea954e2025f8d05e79276d8315b3a2b8d7f005d52a7c` |
| PWM/pwm.bit | `94a9163164a4ee22d1a818a7e73b35ab9da44916eb2fb064ca0d59ab7bc0df85` |
| PWM/pwm.v | `db2eebab932899b803ddf2da6729c09d3d950644f6fc2f6ec0a7bd72e0eea5a8` |
| PWM/pwm.ucf | `b1fecf29fe8afe8697d1e15a4842a588c543865082799da9911770e9ec48404e` |

The full adder test traces both output paths, including the vendor's
vertical long wires, back to X40Y160 slice 1 and the LUT inputs back
to D22, C22 and L21. Its O5 sum and O6 carry match all eight inputs.
The PWM test checks J9 to GIOB3, BUFGCTRL0, west BUFHCE11 in region 2
and both observed F7 output selections.

| File under [ML605_AD9284 at 491699c0f6953d90fac2ccac597d221a5db0da51](https://github.com/kpos/ML605_AD9284/tree/491699c0f6953d90fac2ccac597d221a5db0da51/HDL/Test01) | SHA-256 |
|---|---|
| HDL/Test01/top.bit | `ecea0818071125d8e6f4e116a12f40138fbf0cb628ab1bb770a8603e4f7cb612` |
| HDL/Test01/top.v | `722c8222967908aaeebbbe2ee70a3ba705e9f28009d9a677d81fdc55898128c4` |
| HDL/Test01/ML605_FMCint_AD9284.ucf | `457a335847ba1b95bb2547abe2ab63cd693efe4435b4923798702fbd3288c0b0` |

The ADC example verifies 7,517 active INT codes, drive, slew, output
bypass, H10 CMOS input, carry and LUT fields, BUFG controls, west row
and south leaf clocks.

Two larger ML605 images also pass byte-exact reconstruction. They hold
684 LUTs in RAM or shift register mode and four filled block RAM columns.
Both show that the frame ECC leaves out memory that changes while the device
runs. It counts the contents of LUTs in RAM or shift register mode as zero,
and block RAM frames carry no ECC. The RAM writer uses the same rule.

| Image | SHA-256 |
|---|---|
| [topv.bit at 29d0f149469b158a13cc474df825d89d5d3de4f4](https://raw.githubusercontent.com/takagiwa/mips32r1_ml605/29d0f149469b158a13cc474df825d89d5d3de4f4/ise/topv.bit) | `5c02e2f688bf8f37330f602ce98447bfbb8f3f47cd1a2b4fd5ca9cec7cb68e6d` |
| [v6pcieDMA.bit at d4e4f5839fc55787bd73730302f9f19f20232632](https://raw.githubusercontent.com/vsilantiev/ml605/d4e4f5839fc55787bd73730302f9f19f20232632/v6pcieDMA.bit) | `5378fc52a5765cca07fee10002df0f164d075ea1bb50f7496170a2991befb4b6` |

## Tests and performance

```
python -I -B scripts/open_virtex6_tables.py --database virtex6.txt
python -I -B tests/nextpnr/test_open_virtex6.py --yosys YOSYS --iverilog IVERILOG --vvp VVP
python -I -B tests/nextpnr/test_open_virtex6.py --yosys YOSYS --iverilog IVERILOG --vvp VVP --sweep --all-clocks --vendor FOLDER --every-bit --scale
```

The generator checks the pinned database digest. Regenerating both tables
produced identical bytes. The vendor folder takes the 26 debug images,
`Virtex6UnitTest.reference.bit`, `fulladder.bit`, `pwm.bit`, `top.bit`,
`topv.bit` and `v6pcieDMA.bit` by base name. No vendor images ship in this tree. Omit `--vendor FOLDER`
for offline testing. `--csv FILE` with `--sweep` writes candidate hashes.
`--all-clocks` reuses a synthesized counter and rebuilds its physical
implementation for every clock ball. Tests also cover invalid parts and
pads, a third clock, unsupported voltage and latch, multiple sources,
constant outputs, case-based high impedance, malformed files, recomputed
packet CRC with stale ECC, and changed configuration with fresh ECC and CRC.

The combined run passed 174,182 simulation comparisons, 84 CLI builds,
672 clock-ball builds and 32 vendor byte comparisons. All 2,137
single-bit changes in the tested counter fields were rejected. The
offline smoke subset makes 6,098 simulation comparisons. A separate
isolated launch with the original seven runtime files reproduced
the counter hash.

On Windows, Python 3.13.5 and Yosys 0.70+post, the first working driver
and the optimized driver produced identical example hashes. The largest
image was 23,102,974 bytes on XC6VLX760-FF1760. Single wall times include
synthesis. Peak memory sums sampled working sets of the driver and children
every 30 ms. Yosys dominated runtime on the shared machine.

| Case | Cells | Switches | Before s | After s | After peak MB |
|---|---:|---:|---:|---:|---:|
| LX760 counter | 20 | 124 | 2.817 | 3.360 | 178 |
| LX240T counter | 20 | 129 | 2.642 | 2.977 | 181 |
| LX240T wide | 39 | 356 | 2.860 | 2.625 | 181 |

Profiling the LX760 build identified repeated zero-column allocation and
full-chip site enumeration. Preallocating the frame buffer and visiting
only active columns reduced cumulative frame encoding from 155 to 18 ms.
Starting small placements in one region reduced site enumeration from
41 to 2 ms. Profiled driver time excluding synthesis fell from 345 to
172 ms. End-to-end time varied with machine load.

The separate LX240T pipeline tests used all six clock regions. The
500, 2,000 and 5,000 cell builds took 2.743, 3.014 and 4.404 s with
1,440, 5,184 and 12,725 switches. The 5,000 cell shared-enable case
took 6.449 s with 27,287 switches. These regular pipelines measure
scaling only.

