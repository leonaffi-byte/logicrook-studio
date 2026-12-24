# Virtex-II and Virtex-II Pro

**Unverified on hardware.** The standalone driver uses Python and Yosys. It
does not invoke ISE or program a board. Project Combine has no delay data
for these devices, so there is no clock frequency or timing estimate.

## Coverage

The previous route covered zero pairs. Each row in [sweep.csv](sweep.csv)
represents a Verilog build, byte readback, logic comparison and simulation
on the named model and package. Three final sweeps produced identical CSVs.

| Family | Model/package pairs | Models | Distinct packages | Listed speed combinations |
| --- | ---: | ---: | ---: | ---: |
| Virtex-II | 32 | 11 | 10 | 94 |
| Virtex-II Pro | 25 | 9 | 10 | 73 |
| Combined | 57 | 20 | 14 | 167 |

The XC2V models are 40, 80, 250, 500, 1000, 1500, 2000, 3000, 4000,
6000 and 8000. The XC2VP models are 2, 4, 7, 20, 30, 40, 50, 70 and 100.
See [the catalog](../../lib/open_virtex2.tsv) for exact package and speed
availability. Speed grades are accepted as aliases and were not exercised
individually. No XQ, QR or PX variants are listed.

The driver packs LUT4s, carry chains and flip-flops with enables, initial
values, synchronous or asynchronous set/reset and either clock edge.
It routes dedicated and fabric clock sources to global buffers. There are
16 buffer sites with regional connectivity constraints. Input, output,
three-state and bidirectional pads use one standard per build, LVCMOS33
by default or LVCMOS25 with `set_io -io_std LVCMOS25 PORT PIN` for every pad. Drive is fixed at 12 mA, slow slew, no pull.
The family-specific PDRIVE, NDRIVE, SLEW and OUTPUT_MISC values come from
Project Combine IOB_DATA, including its separate 3V3 and LV slew rows.
Tri-state processing uses open_tristate.resolve. Each Yosys invocation
uses a private working directory, TEMP and TMP.

Memories and products use RAMB16 and MULT18X18 as far as the device has
them. If a design asks for more, its products become logic, then its memories.
The mapper handles single and dual ports of widths 1, 2, 4, 9, 18 or 36,
data and parity initialization, output initialization, synchronous reset
and WRITE_FIRST, READ_FIRST or NO_CHANGE. Multiplication uses the signed
combinational 18x18 primitive. One function occupies a tile to avoid
shared inputs. The tests exercised initialized 1024x16 memories and
signed and unsigned 16x16 arithmetic. They do not establish every port
combination, parity mode or cross-port collision behavior.

PowerPC, RocketIO, DCM, I/O registers, DDR, SRLs, distributed RAM,
wide-mux mapping, registered multipliers and latches are outside the
build subset. Dense designs can fail placement or routing. Only the
tested full uncompressed packet formats are implemented. Board voltages,
bank compatibility, signal integrity and timing remain unchecked.

## Build examples

Run from the repository root and set `$bin` to the folder with
`fpgaflow-synth.exe` from the Windows release. Each
output directory must be new. Repeat `--source` for additional standalone
.v or .sv files. The PCF uses `set_io port package_pin` for each port bit.
These sample pins are for testing and have no board assignment.

```powershell
$bin = 'PATH_TO_LOGICROOK/toolchain/bin'
$r = 'results/open-virtex2'
foreach ($part in 'XC2V40-CS144','XC2V1000-FG256','XC2VP30-FF896') {
    python -I -B scripts/open_virtex2.py --device $part --top top --source "$r/top.v" --pcf "$r/$($part.ToLowerInvariant()).pcf" --yosys "$bin/fpgaflow-synth.exe" --out "out-$part"
}
python -I -B scripts/open_virtex2.py --device XC2V250-FG256 --top top --source "$r/blocks.v" --pcf "$r/xc2v250-fg256.pcf" --yosys "$bin/fpgaflow-synth.exe" --out out-blocks
```

Each success writes `design.bit` and `summary.json`. The summary includes
build times, pin and pad maps, resources, image and reference hashes and
the number of functions compared. Refusals return 1 before keeping an image.

| Device and example | Bytes | SHA-256 of design.bit |
| --- | ---: | --- |
| XC2V40-CS144 top | 42436 | `1ea79a4c9e59ed09b2fc0fa604bde95b962e559fb252a56432124bc49d5b77b4` |
| XC2V1000-FG256 top | 510390 | `f63e515d2761877db6691ecf3a27e573d5f84f4d3525fa1e8ca67d72d7d9e6ad` |
| XC2VP30-FF896 top | 1448805 | `b2a4a9b314945c0f56743882caf93342e832ca6f6421caf2d0b789bf49e63ef1` |
| XC2V250-FG256 blocks | 199269 | `2a1e4d8b959f7407b6d60d7bfa4016b732289b112a236b814e6f792e21e5bb33` |

## What readback establishes

The checker parses the resulting bytes, checking part, IDCODE, packet
lengths, frame addresses, CRCs, padding, startup and any repeated writes.
The XC2V1000, 3000, 4000 and 6000 require two GRESTORE commands and a
reload of minors 1 and 2 of each CLB column. The checker reconstructs
drivers from pad outputs and inputs, follows clocks and data through
routing, compares the recovered functions, sequential controls, pad
settings and block pins and parameters with the synthesized design, and
rejects unexplained frame bits. It also checks the processor input
selectors and inversions, GT inputs and GT configuration masks against
the zero baseline. General wires may pass through these regions.

The decoder traces the bytes without the router's paths. It shares tile
data, geometry and some block conventions with the writer. Errors common
to both can survive readback. For example, comparing an outside VGA image
with its source exposed incorrect slice numbering. Virtex-II carry goes
from slice 0 to 1 and 2 to 3. The corrected mapping is used in both final
sweeps. External source comparisons and simulation complement readback.

## Published evidence

[Architecture sources](architecture.tsv), [image sources](vendor_images.tsv)
and [HDL and memory sources](vendor_sources.tsv) record pinned URLs and
SHA-256 digests. The architecture database is Project Combine (0BSD),
revision `234343d23e737e57f2727630e19008b509d7d522`. No external images
or vendor libraries are shipped.

All 20 dies have their own TORC debug null image at revision
`731b5a07af7ad5c7207916f1b457a41a948c41ae`. The generator requires the
correct hash, null design name, device, frame sequence, byte-exact rebuild
and all-zero configuration frames for each die. This includes unused
PowerPC and RocketIO resources. The additional normal XC2V40 TORC
reference is also empty. These establish the unused state per die.
They provide no active design or package pin test.

All 26 images passed packet and frame decoding and byte-exact rebuilding
including headers and CRCs. The five active images were also traced from
outputs. Reconstruction retains frame data, including untraced bits.
Consequently the following results do not establish a full semantic
decode of the active images. The stricter zero-unexplained-bit rule applies
to generated designs.

| Published image | Device | Decoded cells | Untraced bits | Source comparison |
| --- | --- | ---: | ---: | --- |
| PS2-keyboard.bit | XC2VP30-FF896 | 61 | 411 | 22,000 keyboard clocks, 997 changes, all four LED bits matched |
| Text-Display.bit | XC2VP30-FF896 | 175 | 622 | 160,000 clocks, all 29 bits matched, 120 red samples |
| Low-Pass-Filter.bit | XC2VP30-FF896 | 375 | 1,977 | Not possible, the published source is another version. RAM contents matched |
| tmb.bit | XC2V4000-FF1152 | 77,951 | 48,268 | No paired simulation. One extra single-frame rewrite was preserved and applied for tracing |
| nf2.bit | XC2VP50-FF1152 | 44,393 | 149,710 | No paired simulation |

The remaining 17 models have only null-image evidence from outside the
route. The VGA comparisons hold keyboard input inactive, initialize
unspecified counters and outputs to zero and substitute synchronous
behavioral memory using each published MIF for the generated IP wrapper.
The filter image was not built from the source beside it. The synthesis
report of that source, mylab4.syr in the same folder, counts 64 block RAMs
and 146 flip-flops. The image has 32 block RAMs, one array instead of two,
and 92 flip-flops. In simulation it rewrites its picture memory from
power-up on, while the source waits for a key. Its video therefore cannot
be compared. The 32 decoded 16Kx1 data arrays match the 32 published bit
planes as a multiset with the last unused byte zero-filled. This checks
contents only.

## Reproduction and performance

Use the same PowerShell variables as above. For the optional reference
checks, download the files in both vendor TSVs to one directory using
the first column as the local filename. The generator needs only the
20 debug images and the architecture database. It verifies the database
digest and emits the catalog and a deterministic gzip file. Regeneration
on this machine reproduced both files byte for byte.

```powershell
$test = @('-I','-B','tests/nextpnr/test_open_virtex2.py','--yosys',"$bin/fpgaflow-synth.exe",'--iverilog',"$bin/iverilog.exe",'--vvp',"$bin/vvp.exe")
python @test
python @test --sweep --csv sweep-check.csv
python @test --benchmark
python @test --vendor refs
python -I -B scripts/open_virtex2_tables.py --database virtex2.txt --references refs --out lib
```

The vendor run checks all packet round trips, RAM contents and the two
simulations.

The standard suite passed 14 builds including five-clock logic, a 48-bit
carry chain, two designs of 1,958 slices on XC2V500 and XC2VP4, falling and derived clocks, LVCMOS25 and LVCMOS33, the RAM
and multiply cases and designs using all 88 XC2V40-CS144 and all 204
XC2VP2-FF672 bonded I/Os. One design asks for six blocks on a part with
four, so its products become logic. Twelve invalid requests returned 1 without creating
output. The checks detected 60 damaged streams, one unexplained frame
bit and seven valid-CRC changes covering FF initialization, drive, slew,
RAM data and multiplier registration. Three more valid-CRC changes to
the processor inputs and north and south GT settings were refused by
the idle-state check. The full sweep uses top.v and
generated PCFs, 10 LUTs, 13 registers, 8 carry stages, one global clock,
111 functions checked per part, 21,888 simulation samples and 11,913
output changes across 57 builds.

There was no earlier end-to-end Virtex-II baseline. The benchmark compares
the initial shared Router with FastRouter using the same synthesized
netlist and first placement. The optimized search caches wire prices and
looks back from sinks. Both runs write and check each image. Times below
measure routing alone on a shared Windows i7-14700 and vary with load.

| Part and design | Router seconds | FastRouter seconds | Wire nodes before / after | Slices both |
| --- | ---: | ---: | ---: | ---: |
| XC2V40-CS144 top | 0.0512 | 0.0351 | 161 / 160 | 8 |
| XC2V250-FG256 five clocks | 0.5269 | 0.3496 | 2877 / 2878 | 191 |
| XC2VP40-FF1152 top | 0.2237 | 0.1255 | 226 / 213 | 8 |

The four CLI examples above took 3.14, 7.50, 9.28 and 9.49 seconds
respectively by summing the reported stages. Synthesis accounted for
2.60, 6.03, 7.79 and 7.59 seconds.

Designs of 1,500 slices or more get their first placement from equations,
as [Spartan-3](../open-spartan3/README.md#time) does. A design of 4,883
slices on XC2V2000-FG676 now takes 36.7 seconds with all checks instead
of 52.2, routing alone 12.7 instead of 27.9, with 78,143 instead of 104,351
wire nodes. The 57 images of the sweep are unchanged. A design with too many
wires in one place is now refused after a limited search.

## Runtime inventory

Include `lib/open_virtex2.tsv`, `lib/open_virtex2.json.gz` and the following
Python modules from `scripts` in addition to the Yosys toolchain.

- open_virtex2.py, open_virtex2_blocks.py, open_virtex2_codec.py,
  open_virtex2_decode.py, open_virtex2_grid.py
- open_spartan3.py, open_spartan3_blocks.py, open_spartan3_decode.py, open_spartan3_grid.py,
  open_spartan3_route.py
- open_virtex.py, open_virtex_check.py, open_virtex_decode.py,
  open_virtex_grid.py, open_virtex_pack.py, open_virtex_route.py
- open_gal.py, open_tristate.py

The tables generator and open_virtex2_sim.py are offline tools. The test
script uses test_open_virtex.py, Icarus Verilog and vvp.
