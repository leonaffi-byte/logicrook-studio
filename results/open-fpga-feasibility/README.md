# Ca LogicRook target other vendors with open tools?

Software feasibility study • 14 December 2026 • No Studio device support added

**Start with one Artix-7 part.** Our bundled synthesizer and a prebuilt open Windows toolchain produced three bitstreams, including a design using eight DSP blocks. Cyclone V is also plausible. Its experimental router needed a more expensive workaround for the multiplier design. For Renesas ForgeFPGA I found an open wrapper with a remaining vendor dependency. I would wait for an open implementation path before treating it as an open backend.

## What actually ran

I used the Verilog from [CRC](../../designs/crc8_hx1k/crc8.v), [accumulator](../../designs/acc8_ecp5/acc8.v) and [FIR](../../designs/fir_ecp5/fir.v). Each trial used a 50 MHz software target, temporary physical pin assignments and one routing invocation per mapping. No Vivado, Quartus, board, proprietary synthesis or Studio device override was involved. The [measurement record](trials.json) includes input hashes, package pins, tool identifiers, raw clock names, used resources, sizes and output hashes. The images are test artifacts and should never be loaded on hardware. They are excluded from the repository.

| Target and experiment | CRC | Accumulator | FIR |
|---|---|---|---|
| Artix-7 `xc7a35tcpg236-1` | .bit, 556 slice LUTs | .bit, 888 slice LUTs | .bit, 36 slice LUTs and 8 DSP48E1s |
| Cyclone V `5CEBA4F23C7` | .rbf, 560 MISTRAL_COMB | .rbf, 822 MISTRAL_COMB | Default mapping failed placement. With `-nodsp`, .rbf and 5,587 MISTRAL_COMB |
| Cyclone IV E | Synthesized | Synthesized | Synthesized |

All nine default synthesis runs completed Yosys `check -assert`. That checks structural consistency. Only the first two targets went through routing and image generation. Cyclone IV E uses a different architecture from Cyclone V. A Yosys mapper alone cannot supply the missing implementation stages.

**Artix-7 image check.** I decoded each .bit file with the packaged X-Ray reader and compared the sets of frame address, word index and set-bit index against the pre-pack frame files. CRC had 31,421 set bits, the accumulator 32,173 and FIR 14,042. All three had zero missing and zero extra set bits. This checks that the packer and reader agree on the configuration data. They share a toolchain and database.

**Limits.** These are separate resource definitions. A slice LUT and a MISTRAL_COMB cannot be compared one for one. The FIR fallback moved multiplication to fabric. The Cyclone V tool reported 54.17 MHz for that fallback. Treat all clock results as exploratory, especially the Xilinx reports with automatically named internal clocks. A single frequency argument does not constrain every path. No independent equivalence proof, bitstream decode comparison, board pin validation, vendor timing correlation, device programming or hardware operation was tested.

## Which components can be reused?

| Component | Evidence and practical limits |
|---|---|
| Existing front end | Retain the editor, project system, Icarus/GHDL RTL simulation, log handling, seed scheduling and report shell. The local [Yosys](https://github.com/YosysHQ/yosys) already exposes [Xilinx](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_xilinx.html) and [Intel ALM](https://yosyshq.readthedocs.io/projects/yosys/en/latest/cmd/index_techlibs_intel_alm.html) synthesis. |
| AMD/Xilinx 7-series | The [FPGAwars OpenXC7 release](https://github.com/FPGAwars/tools-openxc7/releases/tag/2026-09-24) provides per-device databases, nextpnr-xilinx and X-Ray utilities. Use a matched chip database, part, architecture data and converter. The [OpenXC7 installer](https://github.com/openXC7/toolchain-installer) describes other distributions and newer assembly tools. Pin one complete set. This experiment covers one Artix-7 package only. |
| Altera Cyclone V | [nextpnr](https://github.com/YosysHQ/nextpnr#nextpnr-mistral) has an experimental Mistral backend. [Mistral](https://github.com/Ravenslofty/mistral/tree/nextpnr-latest) supplies the device and bitstream model. The [QSF reader](https://github.com/YosysHQ/nextpnr/blob/main/mistral/qsf.cc) accepts only a subset. I observed a refusal when pins were missing. Do not promise Quartus project compatibility. Native Windows packaging remains untested for this path. |
| Renesas ForgeFPGA SLG47910 | [shrike-gen](https://github.com/trholding/shrike-gen) is an MIT-licensed, alpha command-line integration. Its prerequisites include `eda-placer` from [Go Configure](https://www.renesas.com/en/software-tool/go-configure-software-hub), including for its experimental VHDL path. The [configuration guide](https://www.renesas.com/en/document/mah/forgefpga-configuration-guide) describes loading images. Loading an existing image does not solve generating it. I could not verify a complete open place, route and pack toolchain for this part. No Renesas experiments ran. |
| Programming | [openFPGALoader](https://github.com/trabucayre/openFPGALoader) is a candidate for specific boards and cables. Keep all programming controls unavailable for new targets until the exact combinations and image types have been validated. |

**License inventory.** The project uses ISC. Check the pinned [nextpnr license](https://github.com/openXC7/nextpnr/blob/main/COPYING), [X-Ray implementation](https://github.com/openXC7/prjxray) (ISC), [OpenXC7 X-Ray database](https://github.com/openXC7/prjxray-db/blob/master/LICENSE) (CC0) and [Mistral](https://github.com/Ravenslofty/mistral/blob/nextpnr-latest/LICENSE) (BSD-3-Clause). Distribution scripts, generated chip databases, binary dependencies, bundled Python packages and board constraint files need their own provenance and notice review before redistribution. For example, [OpenXC7 distribution](https://github.com/openXC7/distribution) has its own GPL-3.0 license. Prefer user-installed external tools for the first experiment. No external code, binaries or databases were added to the product.

## Reproduce the tests

Use a clean directory without spaces for the work and temporary directories. Use the bundled `fpgaflow-synth` (Yosys 0.70+post) and its matching `share/yosys` and ABC. Substitute the source and top name from the measurement record. The examples below use CRC, copied into the work directory. Run the first command separately for each mapping.

```sh
fpgaflow-synth -p 'read_verilog crc8.v; synth_xilinx -family xc7 -top crc8; check -assert; write_json xc7-crc8.json'
fpgaflow-synth -p 'read_verilog crc8.v; synth_intel_alm -family cyclonev -top crc8; check -assert; write_json cyclonev-crc8.json'
fpgaflow-synth -p 'read_verilog crc8.v; synth_intel -family cycloneive -top crc8; check -assert; write_json cycloneiv-crc8.json'
```

**Pin inputs.** Enumerate the top module's `ports` in JSON file order. Expand each bus from bit zero upward. Pair these names in order with `test_pins_in_port_order` in the corresponding trial. The sets draw from the [Basys 3 XDC](https://github.com/Digilent/digilent-xdc/blob/master/Basys-3-Master.xdc) and a [DE0-CV QSF](https://github.com/menotti/aoc/blob/main/labs/DE0_CV.qsf). They are artificial assignments for placement, including extra I/O for the wider accumulator. They do not reproduce either board's functions or oscillator timing.

For Xilinx emit `set_property PACKAGE_PIN W5 [get_ports {clk}]` and `set_property IOSTANDARD LVCMOS33 [get_ports {clk}]` for the first pair, substituting each pin and port thereafter. For Altera emit `set_location_assignment PIN_M9 -to clk` and repeat for the other pairs.

**Artix-7.** On Windows I verified the release archive and device pack against their published SHA-256 digests and checked the unpacked chip database against `XILINX-PARTS-INDEX.json`. The commands below use shell notation with `DB` pointing to `share/nextpnr/external/prjxray-db/artix7`. Set PATH to include the package's `bin`. Its `fasm2frames` wrapper needs Python and the supplied site-packages. The tool and chipdb revisions must match.

```sh
nextpnr-xilinx --chipdb xc7a35tcpg236.bin --json xc7-crc8.json --xdc crc8.xdc --fasm crc8.fasm --freq 50 --report crc8-timing.json
fasm2frames --part xc7a35tcpg236-1 --db-root "$DB" crc8.fasm crc8.frames
xc7frames2bit --part_name xc7a35tcpg236-1 --part_file "$DB/xc7a35tcpg236-1/part.yaml" --frm_file crc8.frames --output_file crc8.bit
bitread --part_file "$DB/xc7a35tcpg236-1/part.yaml" -z -y crc8.bit > crc8.decoded
```

For the image check, parse the `bit_<hex address>_<decimal word>_<decimal bit>` rows in the decoded file. For each line in the frames file, split the address from the comma-separated 32-bit words. Enumerate words from zero and bits from the least significant bit. Compare the complete sets of triples in both directions, ignoring zero words.

**Cyclone V.** I built [nextpnr main](https://github.com/YosysHQ/nextpnr/tree/8120238e2882b5817ae932870f76057ff124e774) with [Mistral nextpnr-latest](https://github.com/Ravenslofty/mistral/tree/6a97d3e7e89d9830018904f184d4780b7bdae204) using Ubuntu 24.04 in WSL. Branch archive hashes are recorded separately. Use sibling source folders and the [upstream build prerequisites](https://github.com/YosysHQ/nextpnr#building-nextpnr).

```sh
cmake -G Ninja -S nextpnr -B build -DARCH=mistral -DMISTRAL_ROOT="$PWD/mistral" -DBUILD_GUI=OFF -DBUILD_PYTHON=OFF -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O1 -DNDEBUG" -DUSE_IPO=OFF
cmake --build build -j 4
build/nextpnr-mistral --device 5CEBA4F23C7 --json cyclonev-crc8.json --qsf crc8.qsf --rbf crc8.rbf --freq 50 --report crc8-mr.json
```

Repeat with the other tops. For `fir`, keep the failed `MISTRAL_MUL18X18` placement log and repeat synthesis with `synth_intel_alm -family cyclonev -nodsp -top fir`. Use a new output name and rerun placement with the original FIR QSF. Compare status, actual resource classes and constraints. Artifact hashes identify this run and may differ on a repeat.

## What it would cost to add support

Planning estimates for one engineer familiar with this codebase, one build platform and one part per family. These are estimates of additional effort, assuming the above toolchains remain available and compatible.

| Increment | Estimated effort | Acceptance test |
|---|---|---|
| Shared backend boundary and first Artix-7 CLI build | 1–2 weeks | Isolate target resolution, synthesis, route, pack and report parsing in `gui/src/engine.rs`. Recognize one exact part. Reject missing XDC pins. Reproduce the three designs and surface errors. |
| Studio pilot for that part | 1–2 more weeks | Add tool detection, device picker, project persistence and report display. Hide unsupported Lattice IP, pin and chip views, proof and programming. Preserve existing Lattice tests. |
| Cyclone V implementation pilot | 2–4 more weeks | Add exact device and QSF validation, a Mistral build, resource parsing, explicit fallback and regression tests. Include the DSP failure as a negative case. |
| Comparable verification, timing and visualization | Several additional months across families | New primitive models, routed simulation, equivalence coverage, timing correlation, package maps and cross-platform builds. Validate real boards separately. |

Use an explicit capability table per target. Changes reach [device data](../../lib/devices.tsv), [databases](../../gui/src/chipdb.rs), [build orchestration](../../gui/src/engine.rs), [verdicts](../../gui/src/core.rs), [CLI](../../gui/src/bin/fpgaflow.rs) and [Studio](../../gui/src/main.rs). Include tool and database identities in cache keys. Never fall back silently to a Lattice flow. An experimental image with missing checks should stay **Unverified**. Declaring support comparable to the current families requires more than populating a device table.

Without hardware, automate successful and failing trials, validate expected part IDs, missing pins, unsupported constraints and stale database rejection, compare RTL and mapped simulations, decode sample images independently where possible, and record tool revisions in CI. Invite board owners to validate exact devices, startup, resets, external clocks, I/O, programming and persistence separately. Keep those claims out of the software check result.
