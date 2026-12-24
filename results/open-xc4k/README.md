# Open XC4K serial image builder

Experimental and **unverified on hardware**. The builder uses Yosys and its ABC
mapper, Python 3.12+ and a local 0BSD Project Combine table. It runs offline.
It has no vendor tool fallback and never programs a device.

## Reproduce a build

From the repository root, with a Yosys executable on PATH and a new output
directory, run

```text
python scripts/open_xc4k.py --device XC5202-PC84 --source results/open-xc4k/registered.v --pcf results/open-xc4k/registered.pcf --top top --yosys yosys --out build-xc5202
python scripts/open_xc4k_decode.py --device XC5202-PC84 --source results/open-xc4k/registered.v --pcf results/open-xc4k/registered.pcf --top top --yosys yosys --image build-xc5202/design.bin
```

The expected raw serial stream is 5,302 bytes with SHA-256
`ed9ea0a6c54174445927ebe93ba0c53246baeebd95492726352b517d328b4d65`.
The first bit on the wire is the high bit of byte zero. There is no Xilinx
BIT container, PROM formatting, bit reversal or daisy-chain concatenation.
The driver publishes `design.bin` and `summary.json` together after verification.
The summary includes the source database URL and SHA-256, pin assignments,
resource counts, timings, image hash and separate readback and hardware flags.
A failed build returns 1 and leaves any existing output directory unchanged.
Repeat `--source` for additional input files. Bind every top-level port bit
using `set_io signal package_pin` or `set_io bus[0] package_pin` in the PCF.
Package names and pin identifiers follow Project Combine. Verify board wiring,
voltages, configuration modes and shared configuration pins separately.

The same registered design has example constraints for XC2064-PC68
(`xc2064.pcf`), XC3020-PC68 (`xc3020.pcf`), XC4003E-PC84 (`xc4003e.pcf`)
and XCS05XL-PC84 (`xcs05xl.pcf`). The new grids have examples for
[XC4002XL-PC84](xc4002xl.pcf), [XC4028EX-HQ240](xc4028ex.pcf),
[XC4013XLA-BG256](xc4013xla.pcf) and [XC40250XV-BG432](xc40250xv.pcf).
See [sweep.csv](sweep.csv) for all six
pin assignments, resource counts, frame counts, image lengths and SHA-256s.

## Measured coverage

The catalogue grew from 353 to 489 verified model/package pairs, from
71 to 96 model strings and from 40 to 48 package names. The 136 additional
pairs cover every bond listed in the three new databases. Project Combine
specifies 883 speed combinations on 259 pairs. A blank speed column means
no combination was supplied. The TSV lists the pairs first, followed by
1,052 temperature-qualified order codes on 181 pairs (36 models and 30
packages). [orders.csv](orders.csv) lists each independent build and its
corresponding pair. The speed and temperature identify the part, and the
same package and placement use the same configuration bits.

| Project Combine database | Models | Packages within family | Pairs |
| --- | ---: | ---: | ---: |
| xc2000 | 4 | 9 | 15 |
| xc3000 | 11 | 18 | 67 |
| xc3000a | 16 | 18 | 82 |
| xc4000 | 8 | 15 | 41 |
| xc4000a | 4 | 9 | 18 |
| xc4000e, including Spartan | 16 | 21 | 68 |
| xc4000ex, including XL | 13 | 23 | 77 |
| xc4000xla | 8 | 11 | 45 |
| xc4000xv | 4 | 5 | 14 |
| xc4000h | 2 | 5 | 5 |
| spartanxl | 5 | 8 | 20 |
| xc5200 | 5 | 18 | 37 |

Each row used the registered XOR in [registered.v](registered.v), with an
active-high enable, asynchronous clear and pins on all four edges. Identical
pin-to-pad mappings on two packages can yield identical configuration bytes.
All 353 previously published hashes and switch counts are unchanged.
The largest XV device has a 92 by 92 CLB array, 4,407 frames and a
679,236-byte image. The XL geometry includes quarter and centre separators,
regional clock fanout, fast-clock pad exceptions and the EX/XLA padding.
The XV fanout uses four quadrant clock tiles. Configuration readback covers
the entire array even when the router only expands channels through occupied
rows and columns and the die perimeter.

## Mapping and verification

Yosys maps the flattened design to LUTs and flip-flops. The packer combines
a register with its input LUT when possible. Placement scores sites by
distance to fixed pads and occupancy. Routing grows a tree for each net,
raises the cost of congested wires and tries up to 16 iterations. Larger
designs can retry with a lower distance weight for 16 more iterations. It uses
global clock buffers and restricts the final clock mux to a global line.
XC5200 devices use four LCs per CLB with compatible shared controls.
XC4000 and Spartan can use both F and G with separate registers, shared
clock/enable/set-reset nets, and independent edge and initial-value bits.
Two private LUT results can feed H with an optional third input on C1.
The TSV counts F and G, excluding the restricted H function. XC2000 and
XC3000 use one F LUT per CLB. XC2000 uses three-input LUTs and lowers enables into
the D logic. On XC2000 a tri-state enable consumes an inverter LUT.

The separate decoder checks start and stop markers, lengths, fill, terminal
bits and CRCs on the families with CRC. It reads the physical tile words,
joins active bidirectional switches, checks for competing drivers and traces
active sinks backwards to actual pad and logic sources. It rejects open
paths, unexpected settings, changes outside supported fields and enabled
switches left outside traced paths. Unused muxes and reserved bits must
match the fixed idle template. Unassigned background bits are held high.
The decoder checks every LUT address and asks Yosys SAT to prove output
data, output enables, D inputs and register controls with arbitrary input
and Q values. This is a combinational transition check with corresponding
state bits, without timing or analog models. For an unsigned addition the
gold model uses Verilog addition. The decoded model checks the seed, the
physical carry column, the G2 selector in the tile to the south and each
sum LUT. It then implements propagate/generate as XOR and majority. For RAM,
the proof compares all read ports and all 16 next-state bits with arbitrary
current contents. Readback checks every initialization bit separately.

Readback uses the same Project Combine tables, tile layout, wire aliases,
idle templates and expected placement labels as the builder. The standalone
check re-synthesizes the supplied RTL and regenerates those labels. It does
not reroute or compare a regenerated byte stream. It cannot detect a shared
database error or establish electrical behavior. Use the same Yosys version
for hash comparisons and deterministic cell correspondence.

## Scope

All families accept rising and falling edge registers. XC2000 and XC3000
use one primary clock. XC4000, Spartan and XC5200 can use multiple primary
clocks when enough global clock paths are routable. The mapper supports
clock enables, active-high asynchronous clear and synchronous controls
lowered by Yosys. XC4000 and Spartan also support asynchronous set and
explicit power-up to one. Local set/reset and power-up use the same bit,
so a conflicting initial value is refused. An output or bidirectional
tri-state pad needs one driver. XC4000H pads with a common enable can use
the shared T line. A lone tri-state pad uses its independent IK/OK path.

The XC4000 and Spartan mapper preserves eligible unsigned additions,
including incrementers. One seed CLB precedes each upward carry column.
A carry crossing columns leaves through an F4 tap and enters the next seed
over ordinary routing. Other arithmetic uses generic synthesis. On devices
with synchronous RAM fields, a 16x1 array with a single clocked write and
asynchronous reads can use LUT RAM. A second independent read address uses
the G bank. Writes can use either edge. Unspecified memory bits become
zero. Other memory shapes use generic synthesis when possible. No dedicated
RAM or carry implementation is claimed for the XC2000, XC3000 or XC5200.

Routing uses direct connections and double-length wires where available.
The summary counts direct CLB output-to-input arcs and distinct double wires.
Shift registers follow neighbouring rows, alternating direction by column.
XC3000 can use its direct D input for a northbound stage. XC2000 avoids
direction-controlled repeaters and XC5200 leaves long-line splitters open.
Placement or routing can fail on a design that would fit with a different
mapping. Latches, arbitrary asynchronous control polarity and generated
clocks are outside the supported subset.

## Timing and order codes

For example, the following build selects a commercial grade and requires a
logic-only estimate of at least 50 MHz.

```text
python scripts/open_xc4k.py --device XC4003E-3PC84C --source results/open-xc4k/registered.v --pcf results/open-xc4k/xc4003e.pcf --top top --yosys yosys --mhz 50 --out build-xc4003e
```

This example produced a 6,748-byte `design.bin` and an estimate of
125 MHz, limited by the published toggle rate. Its SHA-256 is
`78e31cf86398ed9988d2c65798fe3765e4f7d884a829d763ddd093ea7bec5b0d`.
The optional target must be positive and finite. A failed or unavailable
estimate refuses publication. Without a target, unavailable estimates have
`estimated_mhz` set to null and a reason under `timing`. A qualified code
selects its speed. A bare pair selects the slowest matching listed grade.
Each estimate records the source URL, SHA-256, PDF page, grade and critical
limit. The estimator propagates clock-to-Q and LUT delays to setup checks
for data and enable. It treats opposite edges as half cycles, assumes
50 percent duty and zero input arrival, and caps frequency at the published
toggle limit. H is charged as cascaded LUTs. Carry chains use the operand,
bypass and sum guidelines, adding the dedicated net delay where provided.
Column bridges include a LUT and another carry entry.

The pinned text exports supply speed names without path delays. The data
sheets give representative worst-operating-condition CLB guidelines, with
limited wire examples such as TBUF longlines. They do not supply a complete
delay model for the routed switches. The estimate excludes general wiring,
IOBs, external loads, clock skew, hold and asynchronous paths. It can be
optimistic and cannot establish timing closure. Multi-clock designs, RAM,
missing grades, Spartan-XL carry/enable paths and designs with no register
endpoints have no estimate. No usable model is implemented for XC2000,
XC3000, original XC4000/A/H, XLA or XV.

The [availability matrix](availability.tsv) transcribes only the published
commercial and industrial entries. The table generator intersects them with
the pinned package and speed records. It preserves leading zeros and accepts
only complete codes in the resulting list. The availability charts describe
historical offerings, including discontinued packages. They give no assurance
of current supply.

## Tests and runtime

```text
python tests/nextpnr/test_open_xc4k.py --yosys yosys
python tests/nextpnr/test_open_xc4k.py --yosys yosys --full
python scripts/open_xc4k_sweep.py --yosys yosys --orders
python scripts/open_xc4k_bench.py --yosys yosys --csv density.csv
```

The normal check builds [counter.v](counter.v) on one package in each of the
twelve databases. The extended cases exercise both edges, power-up and set,
dual clocks, shared HIO enables, synchronous RAM, H logic, carry across
columns and timing refusals. Mutations regenerate CRCs before readback.
The normal check also covers positive and negative RTL cases, tri-state and
bidirectional IO, clocked logic, package constraints, duplicate and missing
drivers, cross-tile bit ownership, and corruptions including edits with
freshly generated CRCs. The full check rebuilds every row and compares the
pair CSV. The separate `--orders` check rebuilds all full order codes.
Only use `--write` on the sweep script for an intentional reference update.

The historical measurements below used Windows, Python 3.13.5 and
Yosys 0.70+post. Profiling the initial implementation identified
graph expansion and shortest-path search. After reusing tile arc templates,
adding a Manhattan estimate and fixing corner-wire reflection, one
XC5202-PC84 trial fell from 62 to 56 programmed switches and from 46 to
19 ms of routing with the original test pins. The final sweep uses a different pin spread. For the final table-loading
optimization, three serial builds per part used the sweep pins and the same
registered design. Medians in milliseconds include database and grid creation
under startup. Total includes Yosys, mapping, routing, encoding and verification
through the end of the proof, excluding interpreter launch and file publication.

| Part | Startup before / after | Routing before / after | Total before / after | Switches |
| --- | ---: | ---: | ---: | ---: |
| XC5202-PC84 | 78 / 26 | 21 / 19 | 438 / 352 | 54 |
| XC2064-PC68 | 67 / 18 | 9 / 5 | 590 / 521 | 24 |
| XC3020-PC68 | 63 / 31 | 8 / 8 | 393 / 347 | 34 |
| XC4003E-PC84 | 145 / 77 | 18 / 17 | 534 / 430 | 38 |
| XCS05XL-PC84 | 127 / 79 | 20 / 25 | 494 / 469 | 39 |

Loading only the selected family reduced median startup across all 15 builds
from 92 to 42 ms. Routing measurements vary with concurrent machine load.
The table-loading change preserved the five image hashes and switch counts.

For the expanded catalogue, profiling XC40250XV-BG432 identified graph
expansion, wire resolution, CRC and readback as the main costs. The encoder
now feeds whole bytes where possible, while the decoder retains independent
bitwise CRC division. Identical idle tile words reuse decoded switch lists.
Their physical endpoints are still resolved individually. Repeated tile
templates and delta-coded pad numbers reduced the enlarged gzip file from
454,514 bytes in the first grid implementation to 325,339 bytes including
order data. The old nine-database gzip was 243,222 bytes. The TSV uses
75,400 bytes including the temperature-qualified entries.

[large.csv](large.csv) records elapsed build times on the largest XL, XLA
and XV dies. Two workers built independent images with the database already
in memory. The three XC40250XV packages took 3.37 to 4.10 seconds per build.
This includes geometry, Yosys, placement, routing, encoding, readback and
proof. Reported times vary with concurrent work on the machine.

## Density measurements

See [before.csv](before.csv) and [after.csv](after.csv) for per-run wall
time, switch and LUT counts, routing time, SHA-256 or refusal. The workload
uses the same three package pins on each PC84 model, an incrementer, a
serial shift register and a seeded nonlinear feedback network. Each random
stage XORs the next bit with the AND of two other taps. Width counts state
bits. The driver must produce the image and pass readback and SAT within
20 seconds, including process launch. Tests stop at the first failed width.
These are the largest measured successes on the tested ladder. A timeout
does not establish physical capacity. Reproduce the baseline with the
previous checkout via `--driver` (original driver SHA-256
`396d6ad4ca4e3806f9cd90bf7e01714b0b7d3069c4007351aedc328304acc4d7`).

Largest successful state widths in bits, before / after

| PC84 part | Counter | Shift register | Random feedback |
| --- | ---: | ---: | ---: |
| XC4005E | 96 / 336 | 196 / 392 | 128 / 128 |
| XCS10XL | 96 / 336 | 196 / 392 | 128 / 128 |
| XC5206 | 64 / 96 | 196 / 784 | 96 / 96 |
| XC3042 | 16 / 32 | 64 / 144 | 32 / 32 |

On the same 64-stage shift register, wall time includes Python startup,
synthesis, routing, proof and file publication. These are single trials
under shared machine load. Counts and hashes are more reproducible than
elapsed times.

| PC84 part | Wall seconds before / after | Programmed switches before / after |
| --- | ---: | ---: |
| XC4005E | 1.399 / 0.522 | 438 / 223 |
| XCS10XL | 0.743 / 0.519 | 450 / 226 |
| XC5206 | 1.208 / 0.577 | 697 / 258 |
| XC3042 | 1.559 / 0.483 | 631 / 167 |

The tested widths were 8, 16, 32, 64, 96, 128, 144, 196, 256, 392, 512
and 784, capped at the number of available mapper slots for that model.
XC4005E and XCS10XL counters also tested 336, allowing space for the
carry entry, column bridges and constant generators.

## Manufacturer sources

The first column in [availability.tsv](availability.tsv) identifies the
following source and one-based PDF page. Each PDF was hashed as downloaded.
All times in the timing tables are in nanoseconds unless indicated otherwise.

| ID | Document | Relevant pages | SHA-256 |
| --- | --- | --- | --- |
| xc4 | [XC4000E and XC4000X v1.5, January 1999](https://www.asc.ohio-state.edu/physics/cms/cfeb/datasheets/xc4000e.pdf) | 6-16 for controls, RAM and carry, 68, 82, 96-97 for CLB timing, 147-148 and 150 for ordering | `0955c4220cbbb8be701f1a3484c0c261a7b7e5a694e93c886cc3e32eb1b49da1` |
| xc5 | [XC5200 v5.2, November 1998](https://media.digikey.com/pdf/data%20sheets/xilinx%20pdfs/XC5200.pdf) | 47 for CLB timing and 72 for ordering | `47b401fc1bb36578f334eea5458ada5ce5d9598cea3a80d78fe2669d56af4b99` |
| sp | [Spartan and Spartan-XL DS060 v1.8, June 2008](https://media.digikey.com/pdf/data%20sheets/xilinx%20pdfs/Spartan%20and%20Spartan-XL%20Families.pdf) | 44 and 55 for CLB timing and 81-82 for ordering | `678a103f3f602318e2499c070c6802e2d7674bcd0698e185a81d520d50e1aa9b` |

The XC4000 data sheet's Tables 5 and 6 describe the memory pins and
Figure 14 shows the carry inputs. The cited [Project Combine CLB field
collector](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/re/xilinx/ise-hammer/src/xc4000/clb.rs)
maps those controls to bit fields (SHA-256
`f346e72fa207915908c0dd1ecb3055ab9ecf6dc2c0b72a7fb222d5dd2d6aead5`).
See also the data sheet warning on page 9 about stopping the write clock
during a RAM write pulse. The builder does not validate board clocks.

## Sources and independent checks

[Project Combine](https://github.com/prjunnamed/prjcombine/tree/234343d23e737e57f2727630e19008b509d7d522/databases)
provided the 0BSD database exports, pinned to
`234343d23e737e57f2727630e19008b509d7d522`. The twelve database names above
are the input file stems. Place their unmodified .txt files together in a
directory and run `python scripts/open_xc4k_tables.py DIRECTORY`. The generator
checks each SHA-256 before compilation, records the URLs and hashes in the
embedded data, and sets the gzip timestamp to zero. See
[the generator](../../scripts/open_xc4k_tables.py) for the exact digest list.
Grid and framing conventions follow the pinned
[grid expansion](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/xc2000/src/expand.rs),
[rectangle mapping](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/xc2000/src/expanded.rs)
and [bitstream parser](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/xilinx-bitstream/src/parse.rs).
The [chip geometry](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/public/xc2000/src/chip.rs)
defines the quarter boundaries, dimensions and fast clock pad offsets.
SHA-256 values for chip.rs, expand.rs and expanded.rs respectively are
`8a35abb6cce96ea9f68ac813252ca8925e00a01398def20a558dcfd685f0563c`,
`79d43c1b1e568cd77a6ced14bd16d7a16afe54b1e191f0364e290b20c4770662`
and `120d361362fa2e2a12082a0e400b70b9c361f3d3915d32d596079edea7d7c5ed`.
XC2064 raw framing uses the XACT postamble convention below. Relevant data sheets
include [XC2000](https://hardwarebee.com/wp-content/uploads/2019/10/Xilinx-XC2000-Datasheet.pdf),
[XC3000](https://bitsavers.computerhistory.org/components/xilinx/fpga/XC3000/3000.pdf),
[XC4000E](https://www.asc.ohio-state.edu/physics/cms/cfeb/datasheets/xc4000e.pdf)
and [XC5200](https://media.digikey.com/pdf/data%20sheets/xilinx%20pdfs/XC5200.pdf).

The published [TEST1.RBT](https://raw.githubusercontent.com/shirriff/xc2064/4d35c218f50c1e340158c19d877eaa078751f888/obsolete/test/TEST1.RBT)
is an XACT 5.1.0 image for XC2064L-PC68. To repeat the check, download the raw
file and run `python scripts/open_xc4k_reference.py TEST1.RBT`. Its SHA-256 is
`2dcfe07eebb2bd8c82ba5b68a811045b6f495e10990336f8699ef6daa8a8d250`.
The [matching LCA design](https://raw.githubusercontent.com/shirriff/xc2064/4d35c218f50c1e340158c19d877eaa078751f888/obsolete/test/TEST1.LCA)
has SHA-256 `02ecdde55250e3ccdf08bca1f47653c53ae8a0260bf6c1ea296779d53eee274d`.
It exercises the eight three-input minterms in each LUT bank. The check
recovers the 12,045-bit length count, 160 frames, the CA-CH F bank and DA-DH G
bank values, and the input/tri-state selections on P6 through P9. It does not
check every route, establish functional equivalence of that test image or
validate other families. Neither vendor file is redistributed.

A second test reads raw XC3020 CLB coordinates directly using the independent
[Arisotura map](https://github.com/Arisotura/xc3000/blob/8563397909b54c6f5efdcd78eb8a1a3c6fd5b3d8/html/clb.js#L512-L570)
(SHA-256 `eff4627c1069d703ab18b2d04910f22e25bc20b37698da5ffcd989f51ccfbe9e`).
It checks the generated XOR table, F/G selection, Y register path, enable,
reset and clock edge. It covers one interior CLB and does not check routing.
