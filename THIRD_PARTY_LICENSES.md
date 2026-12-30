# Third-Party Licenses & Attribution

LogicRook Studio (`fpgaflow-studio`, `fpgaflow`) includes and/or invokes modified builds of the following open-source EDA tools and FPGA device databases. Each upstream component retains its original copyright and license.

The [license inventory](licenses/README.md) records source revisions, lockfile checksums, supplemental notices and pending binary checks. Each component keeps the terms of its copyright holders.

## License scope and upstream exceptions

The Studio application and CLI use [MPL-2.0](LICENSE). The portable IP library, its generated HDL and original example designs use [ISC](licenses/ISC.txt). The [license inventory](licenses/README.md) describes the file boundaries and preserves the previous ISC notice. The following third-party components retain their own licenses. See the additional asset, font, board and tool notices below.

- designs/*/picorv32.v: PicoRV32, ISC, Copyright (C) 2015 Claire Xenia Wolf (header in the file).
- designs/vox_ul1k: VoxLink, MIT (designs/vox_ul1k/LICENSE, origin in SOURCE.txt).
- tools/icebox_vlog.py: from Project IceStorm (ISC, Claire Xenia Wolf) with the ice40ul series and SB_MAC16 changes.
- lib/ecp5/*.v, tools/machxo_slice_sim.v, tools/machxo_ebr_sim.v: built from the behaviour of Yosys' cell models and memory maps (Yosys: ISC, Claire Xenia Wolf and contributors).
- patches/nextpnr, patches/nextpnr-ecp5, patches/nextpnr-machxo2, patches/nextpnr-nexus, patches/ul1k/nextpnr-ul1k.patch,
  tools/machxo_nextpnr_dcc.patch: changes to nextpnr (ISC), distributable under its licence.
- patches/icestorm, patches/ul1k/icestorm-ul1k.patch: changes to Project IceStorm (ISC), distributable under its licence.
- patches/yosys: changes to Yosys (ISC), distributable under its licence.
- patches/trellis-db: a change to the Project Trellis database (CC0).
- lib/ice40/extra_packages.txt and the iCE40LM timing of patches/icestorm/0001: data from Project Combine
  (https://github.com/prjunnamed/prjcombine, 0BSD or Apache-2.0), converted by tools/pc2ice.py.

Not in this tree, fetched by scripts/install_deps.sh under their own licences: Yosys, nextpnr, Project IceStorm, Project Trellis (ISC; a few files MIT),
Project Oxide (ISC), the Trellis and Oxide databases (CC0). Not distributed here: bitstreams and logs made with vendor tools.

## Source examples and patches

- [VoxLink](designs/vox_ul1k/SOURCE.txt) by Michal Varsanyi uses the [MIT license](designs/vox_ul1k/LICENSE). Retain its license with the Verilog and derived copies.
- The [IceStorm netlist reader](tools/icebox_vlog.py) retains Claire Xenia Wolf's ISC notice. The [core tool notices](licenses/notices/) cover the upstream projects modified by the patch series. See [pinned revisions](licenses/upstreams.csv) for their submodules.
- The [Trellis database](licenses/notices/prjtrellis-database.txt) and [Oxide database](licenses/notices/prjoxide-database.txt) have CC0 1.0 notices distinct from the ISC licenses for the tools.

## Optional Artix-7 tools

The native application can invoke an external [OpenXC7 distribution](https://github.com/openXC7/distribution). Its nextpnr-xilinx router, Project X-Ray database, FASM assembler and frame tools are installed separately. The pinned release and platform digests are in [the installer](scripts/install_openxc7.py). The extracted kit's BUILD-INFO.json identifies upstream revisions. Refer to the upstream projects for their respective notices and source code.

The [7-series delay table builder](scripts/build_series7_delays.py) measures the user's installed OpenXC7 graphs locally with nextpnr. The published catalog records hashes of the measurements. No chip database or prepared table is redistributed with the source.

The [optional optimized 7-series router](scripts/build_artix7_router.py) builds [OpenXC7 nextpnr at 7077312a](https://github.com/openXC7/nextpnr/tree/7077312a9a78169c8fc43bf104bebcf1c9928e05) with the [LogicRook router and FASM patches](patches/nextpnr-artix7/) and the [common JSON writer patch](patches/nextpnr-common/0006-buffer-routed-json.patch). Its installation includes nextpnr’s ISC notice and, on Windows, the MIT notice for the linked mimalloc v2.3.2 allocator. The OpenXC7 device databases come from the separate distribution.

The [registered multiplier timing patch](patches/nextpnr-artix7/0015-time-registered-products.patch) and [additional input and output register paths](patches/nextpnr-artix7/0016-time-input-registered-products.patch) use setup and maximum delays from the [Yosys 0.70 DSP48E1 simulation model](https://github.com/YosysHQ/yosys/blob/28ba3cb926fe376fa05ebfc1b921747d011d4557/techlibs/xilinx/cells_sim.v#L3291-L3523). The router builder includes the [ISC copyright and permission notice](patches/nextpnr-artix7/yosys-dsp-COPYING.txt) with the 7-series executable. The [product pairing pass](patches/yosys/0018-xc7-registered-product-pairs.patch) modifies the separately built ISC-licensed Yosys source.

The Basys 3 preset and example use pin locations from [Digilent's Basys 3 master constraints](https://github.com/Digilent/digilent-xdc/blob/master/Basys-3-Master.xdc).

### Series-7 bitstream writer

The [in-memory writer](gui/src/engine/artix7/frames/bitstream.rs) ports the uncompressed xc7frames2bit format, packet sequence, frame padding and error-correction rules from [OpenXC7 Project X-Ray](https://github.com/openXC7/prjxray/tree/930365e9b2b1f3e1b843f688e2598b532551eb3b). The following notice applies to this portion.

Copyright (C) 2017-2020  The Project X-Ray Authors.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

## Permissive (ISC License)
- **Yosys** (`fpgaflow-synth` — modified Yosys 0.70 with static `addsub1`/`shiftneg` passes and Nexus DSP fixes): Copyright (C) Claire Xenia Wolf and contributors, ISC License (`https://github.com/YosysHQ/yosys`).
- **nextpnr** (`fpgaflow-pnr-ice40`, `fpgaflow-pnr-ecp5`, `fpgaflow-pnr-machxo2`, `fpgaflow-pnr-nexus` — modified nextpnr with flat SoA router1, fast placement/timing, UL1K/LM4K, and MachXO2/3/3D/Nexus enhancements): Copyright (C) Gatecat and YosysHQ contributors, ISC License (`https://github.com/YosysHQ/nextpnr`).
- **Project IceStorm** (`fpgaflow-pack-ice40`, `fpgaflow-time-ice40`, `icebox` — modified with UL1K/LM4K/iCE5LP support): Copyright (C) Claire Xenia Wolf and contributors, ISC License (`https://github.com/YosysHQ/icestorm`).
- **Project Trellis** (`fpgaflow-pack-ecp5`, `libtrellis` — modified for MachXO2/3/3D and ECP5 coverage): Copyright (C) Gatecat and YosysHQ contributors, ISC License (`https://github.com/YosysHQ/prjtrellis`).
- **Project Oxide** (`fpgaflow-pack-nexus`): Copyright (C) Gatecat and contributors, ISC License (`https://github.com/gatecat/prjoxide`).

## Berkeley ABC
- **ABC** (`yosys-abc`), copyright (c) The Regents of the University of California. The Windows version includes changes to truth table construction and SAT solver allocation. The Windows bundle includes ABC's original notice in `toolchain/abc-copyright.txt`.

## Libraries inside the packaged tools
- **Yosys** contains MiniSat, SymFPU, json11, fmt, cxxopts, toml++, BigInt, SHA-1, the FST library and FlexLexer.h. On Windows it also contains dlfcn-win32. See [their notices](licenses/notices/yosys-libs.txt).
- **ABC** contains CaDiCaL, Kissat, Glucose, MiniSat, Satoko, xSAT, CUDD, the Boolector BTOR format, bzip2 and zlib. See [their notices](licenses/notices/yosys-abc-libs.txt).
- **nextpnr** contains json11 and the Ooura FFT package. See [their notices](licenses/notices/nextpnr-libs.txt). It also uses [Eigen](https://gitlab.com/libeigen/eigen) headers under MPL-2.0.
- **Boost** is used by nextpnr, Project Trellis and Yosys under the [Boost Software License 1.0](licenses/notices/boost.txt).

## Windows runtime libraries
The Windows bundle includes DLLs from MSYS2: the GCC runtime, winpthreads, Boost, zlib, bzip2, xz and Zstandard (plus Readline and Termcap when bundling MSYS2 Icarus Verilog). The [notices script](scripts/windows_notices.py) copies the license files of their packages, and of the simulators, to `licenses/msys2/`. `PACKAGES.csv` in that folder gives the package, version, license and checksum of each file. The Linux bundle uses the libraries of the system it runs on. The macOS bundle uses system libraries and contains a static Boost.

## Windows C++ allocator (MIT License)
- **mimalloc** v2.3.2, copyright (c) 2018-2025 Microsoft Corporation, Daan Leijen. The Windows builder links it into Yosys and nextpnr by default. The bundle includes the [upstream license](https://github.com/microsoft/mimalloc/blob/v2.3.2/LICENSE) in `toolchain/mimalloc-LICENSE.txt`.

## Copyleft / External CLI Simulators (Invoked as Separate Subprocesses)
- **Icarus Verilog (`iverilog`, `vvp`)**: GNU General Public License v2 or later (`https://github.com/steveicarus/iverilog`).
- **GHDL (`ghdl`)**: GNU General Public License v2 or later (`https://github.com/ghdl/ghdl`).
- **Verilator (`verilator`)**: GNU Lesser General Public License v3 / Perl Artistic License 2.0 (`https://github.com/verilator/verilator`).

The Windows workflow collects version-matched MSYS2 source archives for Icarus, GHDL, GNU Readline and Termcap in a separate download. The [collection script](scripts/windows_sources.py) matches installed package versions and verifies the source signatures. Review the packaging recipes and collect any additional upstream files needed to reproduce each build. See [release instructions](docs/releasing.md) for the scope of the core Git snapshot. Retain the notices and corresponding source downloads with the binaries.

## Rust GUI & CLI Dependencies
- `egui`, `eframe`, `serde`, `serde_json`, `sha2` — MIT / Apache-2.0 dual-licensed (see `gui/Cargo.lock`).
- `rfd` 0.15 uses the MIT license. The [Rust inventory](licenses/rust.csv) lists the full dependency graph across lockfiles.
- **serialport** (serial ports for the live analyzer): MPL-2.0 (`https://github.com/serialport/serialport-rs`), built without its optional libudev feature. Its dependency `unescaper` offers MIT or GPL-3.0-only. LogicRook uses it under MIT.
- **egui-phosphor** (icon font integration for egui): MIT OR Apache-2.0 (`https://github.com/amPerl/egui-phosphor`).

## Fonts & Icons (bundled in the GUI, `gui/assets/fonts/`)
- **Inter** v4.1 (`Inter-Regular.ttf`, `Inter-Medium.ttf`, `Inter-SemiBold.ttf`): Copyright (c) 2016 The Inter Project Authors, SIL Open Font License 1.1 (`https://github.com/rsms/inter`; full text in `gui/assets/fonts/Inter-OFL.txt`).
- **JetBrains Mono** v2.304 (`JetBrainsMono-Regular.ttf`): Copyright 2020 The JetBrains Mono Project Authors, SIL Open Font License 1.1 (`https://github.com/JetBrains/JetBrainsMono`; full text in `gui/assets/fonts/JetBrainsMono-OFL.txt`).
- **Phosphor Icons** (the icon font shipped by `egui-phosphor`): Copyright (c) 2020-2021 Phosphor Icons, [MIT license](licenses/notices/phosphor-icons.txt), as linked from the egui-phosphor crate.

## Artix-7 I/O package data

The user I/O assignments in `lib/artix7_io.tsv` and site index in `lib/artix7_small.tsv` are derived from
[Project Combine](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/databases/virtex7.txt), copyright Project Combine contributors.
LogicRook uses the [0BSD license](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/LICENSE-0BSD.txt)
from the project's [dual license](https://github.com/prjunnamed/prjcombine/blob/234343d23e737e57f2727630e19008b509d7d522/Cargo.toml#L75).
The [importer](scripts/artix7_io.py) keeps the Artix-7 model, package, user I/O pin and bank number. The 12T and 25T index also retains the I/O site. The [router builder](scripts/artix7_fabric.py) combines these sites with the installed OpenXC7 chip database and Project X-Ray package data locally. The generated database and package CSVs are separate from the source tree.

## Spartan-7, Kintex-7 and Zynq-7000 programmable logic

The [catalog importer](scripts/series7_catalog.py) derives the user I/O and bank
index from the same 0BSD Project Combine revision as Artix-7. It checks the
available order codes against the OpenXC7 inventory and [Project X-Ray
database](https://github.com/openXC7/prjxray-db/tree/76db1a7bd2503f9e25abcb0c06a6d73a472fe5a9)
(CC0-1.0). The [optional database builder](scripts/build_series7_databases.py)
uses a [newer X-Ray revision](https://github.com/openXC7/prjxray-db/tree/8a0a5e656e49d292fd845bceab11401158aa2559)
and [Xilinx metadata](https://github.com/openXC7/nextpnr-xilinx-meta/tree/6a3545861879366eba686aabf45a447d1fc7dfcf)
(both CC0-1.0) with the same pinned ISC nextpnr source as the router. It
applies the memory usage patch only to a private source export. The builder
installs license files beside the generated databases.

The [Kintex generator](scripts/kintex_layout.py) and [additional package
maps](scripts/series7_pins.py) use Project Combine under 0BSD for fabric
descriptions, order codes, identifiers and pin positions. Grid templates,
configuration metadata, tile definitions and site functions come from
the pinned CC0 X-Ray revision above. The optional [RapidWright
comparison](tests/nextpnr/check_kintex_layouts.py) runs against a
user-supplied JAR and local device cache. Neither the JAR nor its
device data is included or used to generate the routing databases.

The shared-device mappings check X-Ray pins against Project Combine bonds.
The Zynq device identifiers agree with the [OpenOCD device list](https://sourceforge.net/p/openocd/mailman/openocd-devel/thread/20221130024621.F316C64%40openocd.org/).
The resource limits refer to the [Zynq-7000 product table](https://www.myirtech.com/download/Zynq7000/zynq-7000-product-selection-guide.pdf#page=2).
These are references for part specifications. The implementation does not
include OpenOCD code or vendor documents.

## Gowin pin and part data

The Gowin order codes, package pins, functions and bank numbers in
`lib/gowin*.tsv` are derived from [Project Apicula](https://github.com/YosysHQ/apicula/tree/924a00aff)
and [Apicula 0.18](https://pypi.org/project/Apycula/0.18/#files) using the [current](scripts/gowin_catalog.py) and [historical](scripts/gowin_legacy.py) catalog scripts. Its MIT license follows.
LogicRook invokes nextpnr-himbaechel and gowin_pack from an external OSS CAD
Suite installation. These tools and their databases are distributed separately.

The [standalone-grade router](scripts/build_gowin_router.py) uses
[nextpnr 43d068fb](https://github.com/YosysHQ/nextpnr/tree/43d068fb38303d5b03f6c03e438f70b33508784c)
under its [ISC license](https://github.com/YosysHQ/nextpnr/blob/43d068fb38303d5b03f6c03e438f70b33508784c/COPYING).
The builder applies the JSON writer, exact-grade parser,
[untimed routing](patches/nextpnr-gowin/0005-untimed-parts.patch),
[indexed wire lookups](patches/nextpnr-gowin/0006-index-global-routes.patch),
[placement and routing cost reuse](patches/nextpnr-gowin/0010-placement-and-routing-costs.patch),
[hypothetical timing paths](patches/nextpnr-gowin/0011-model-paths.patch),
[model setup and hold checks](patches/nextpnr-gowin/0012-model-margins.patch)
and [shared clock and segment searches](patches/nextpnr-gowin/0013-share-source-search.patch)
to a private Gowin-only source copy. The untimed mode adds no vendor delay data.
The optional area build also applies the arithmetic register placement patch
and the [untimed GW5A register patch](patches/nextpnr-gowin/0014-untimed-gw5a-oreg.patch).
The GW5A-25A combinational model follows the
[Apicula timing analysis](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/doc/agent/timing.md#gw5a-dsp).
The graph builder reads timing data from the installed Apicula package.
The [timing experiment](scripts/study_gowin_timing.py) uses an additional
[ISC nextpnr patch](patches/nextpnr-gowin/study-post-route-timing.patch) in
a temporary build. It reads only the existing Apicula models and does not
install a router or distribute new delay data.
It installs the nextpnr notice alongside the executable and includes the
mimalloc notice on Windows. The router reads the external suite databases.

The [GW1N-1P5C graph builder](scripts/build_gowin_databases.py) uses the same
ISC nextpnr revision with a [generator patch](patches/nextpnr-gowin/0003-gw1n2-no-pll.patch)
that omits unmodeled PLL sites and filters suspect VCC connections.
[Apicula issue 607](https://github.com/YosysHQ/apicula/issues/607)
and the [MIT-licensed slice 3 analysis](https://github.com/deOliveira-R/apicula/blob/7b483c4d354d796ee2ac26794057e4e45f88e9f1/doc/agent/gw1n2-slice3.md)
document the problem. LogicRook excludes these routes without importing
vendor data or assuming alternative fuse settings. It uses the MIT Apicula GW1N-2 database
and installs both license notices with the generated graph.
The [packing adapter](gui/src/engine/gowin/gw1n2_pack.py) invokes the
GW1N base class, bitstream writer and decoder from that Apicula installation.

With `--die GW5A-25A`, the same builder uses a
[multiplier timing patch](patches/nextpnr-gowin/0004-product-delays.patch).
It adds paths from both multiplier inputs to the unregistered output
using the `mult.mdia_mout` and `mult.mdib_mout` values from the pinned MIT
Apicula database. The generated directory contains the ISC nextpnr and
MIT Apicula notices alongside the graph and version manifest.

For GW1N-4, GW1N-9, GW1N-9C, GW1NS-4, GW2A-18 and GW2A-18C, the
[product graph patch](patches/nextpnr-gowin/0008-multiplier-delays.patch)
uses the pinned MIT Apicula MULT records. The
[router patch](patches/nextpnr-gowin/0009-output-register.patch)
selects the registered timing variant in the ISC nextpnr build. Generated
graphs carry both copyright notices and a version manifest. The added
setup allowance is a LogicRook modeling choice. See the
[Apicula field descriptions](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/doc/agent/timing.md).

The [optional accelerated packer](scripts/build_gowin_packer.py) installs
a local copy of Apicula, its compiled Python modules, its MIT notice and binary wheels for
[msgspec](https://pypi.org/project/msgspec/0.23.0/) (BSD-3-Clause),
[fastcrc](https://pypi.org/project/fastcrc/0.5.0/) (MIT) and
[NumPy](https://pypi.org/project/numpy/2.4.1/) with bundled libraries.
Retain all `*.dist-info/licenses` folders and review the notices in
the actual platform wheels before redistributing a built toolchain.
The [batched frame writer](gui/src/engine/gowin/preload.py) adapts the
plain configuration format and CRC sequence from Apicula's
[bslib.py](https://github.com/YosysHQ/apicula/blob/924a00aff3ced4f7ac9b61c0cca9295b44ae8afb/apycula/bslib.py).
The MIT notice below covers this adaptation.

```text
MIT License

Copyright (c) 2019 Pepijn de Vos

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```


## Board profiles and virtual I/O

The board tables in `lib/boards.tsv` and `lib/virtual_io.tsv` record selected hardware facts and pin assignments. The source column of the physical table links each ID to its upstream revision. The virtual table shares the same IDs. Additional Tang Primer 20K UART data comes from LiteX-Boards. LogicRook's simulation adapters and examples are original code. Upstream notices follow.

### MicroZed carrier board

MicroZed Rev.4 carrier pin assignments and polarity follow [Viktor Nikolov's CC0-1.0 hardware design](https://github.com/viktor-nikolov/MicroZed-carrier-board/tree/0dd0b815d4a9cd19bb2844d35ede2a7a61338a63). The module part and package follow the Amaranth Boards MicroZed platforms.

### Simulation-only boards

The [additional panel table](lib/virtual_boards.tsv) links to the specific board descriptions and constraint files used for clock and signal facts. The [board report](results/boards/README.md#simulation-only) explains modeled external signals and virtual probes. These entries include LiteX Boards, Amaranth Boards, Xilinx IIoT-SPYN, MIPSfpga, basics-graphics-music, w11, Sys_MicroBasic, A-Z80 and zuboard_simple_LED_flashing. The simulator does not redistribute those constraint files.

### Processor examples

The RISC-V starter and every project of the System builder embed [PicoRV32](designs/rv32i_ecp5/picorv32.v), copyright (C) 2015 Claire Xenia Wolf. The complete ISC permission and disclaimer are preserved in the emitted Verilog. Keep that notice in all copies. See the [firmware notes](results/firmware/README.md#versions-and-licenses) for the external compiler, linker and ARM emulator.

### Cyclone V previews

The Cyclone V part and pin tables include data from Mistral, copyright (c) 2020-2021 Olivier Galibert. The [BSD 3-Clause notice](results/cyclonev/LICENSE.mistral) is included in releases as `licenses/Mistral-BSD-3-Clause.txt`.

The five Terasic profiles reference Amaranth Boards, the DE0-CV manual, the DE0-Nano-SoC default QSF and the schoolMIPS DE10-Standard assignments. See [Cyclone V installation](results/cyclonev/README.md) for the exact external nextpnr (ISC) and Mistral (BSD-3-Clause) revisions, build adjustments and notices.

### Additional open programming formats

The [ispMACH installer](scripts/setup_lc4k.py) fetches [Zig-LC4k](https://github.com/bcrist/Zig-LC4k/tree/1e32e187ec9946e7dd012370211fd5bce6d30c5b) and [Zig-ConsoleHelper](https://github.com/bcrist/Zig-ConsoleHelper/tree/5e62f78e284b6c37e0a6e8e6d3526e2da6312b0d) separately and installs both license files alongside the local helper. The device data comes from [RE4k](https://github.com/bcrist/re4k).

The [XC9500, XC9500XL and XC9500XV tables](scripts/open_pld_tables.py), [XPLA3 tables](scripts/open_xpla_tables.py) and [Spartan package data](results/open-spartan/README.md) use [Project Combine](https://github.com/prjunnamed/prjcombine) data under 0BSD. The [regression notes](results/open-pld/README.md) describe optional external comparisons with FuseCraft. No vendor tool or reference design is included.

The [iCE65](results/open-ice65/README.md), [XC2000 through XC5200](results/open-xc4k/README.md), [Virtex and Spartan-II](results/open-virtex/README.md), [Spartan-3](results/open-spartan3/README.md), [Virtex-II](results/open-virtex2/README.md), [Virtex-4](results/open-virtex4/README.md), [Virtex-5](results/open-virtex5/README.md), [Virtex-6](results/open-virtex6/README.md), [Virtex-7](results/open-virtex7/README.md), [Spartan-6](results/open-spartan6/README.md) and [CoolRunner-II](results/open-xc2c/README.md) tables also use Project Combine data under 0BSD. Their guides name the pinned revision.

The [PAL16 and PAL20 fitter](scripts/open_pal.py) uses published [package and array diagrams](results/open-pal/README.md). The optional validation suite calls MAME jedutil separately. The MAME binary and source are not distributed.

The [GAL and ATF fitter](scripts/open_gal.py) has an optional regression comparison against [Galette](https://github.com/simon-frankau/galette/tree/af529870729b1da8794b002cd522f5bf2d53f230). Galette is installed separately. See the [device references](results/open-gal/README.md) for the order-code sources.

The [GreenPAK patch](lib/openfpga/slg46140.patch) applies to the [OpenFPGA GreenPAK router](https://github.com/azonenberg/openfpga/tree/f9ae535d0372c246075d1bb05a409adaed0135e7). The modified sources are copyright 2016–2017 Andrew Zonenberg and contributors, licensed under the [GNU Lesser General Public License 2.1](licenses/OpenFPGA-LGPL-2.1.txt) or any later version. The [setup notes](results/openfpga/README.md) describe the affected sites and configuration bits.

The [ATF1502 and ATF1504 data](scripts/open_atf15_tables.py) use [Project Bureau](https://github.com/whitequark/prjbureau/tree/8b8a97122ec238b6a09868a4bc7def20acef798c) under the [0BSD notice](results/open-atf15/LICENSE.bureau). The optional Linux ATF1508 kit builds [max7000dump](https://github.com/PabloArcade/max7000/tree/07d13f7190bd60598c5636851af9bbcbe8d18cf7) separately under GPL-3.0 and uses the CC0 MAX fuse map.

The MAX II and MAX V implementation uses [MAX II](https://github.com/emtenet/max-ii-fuse-map/tree/7110ec91f4fd1e7eee70f94d078a73a56464cc7e) and [MAX V](https://github.com/emtenet/max-v-fuse-map/tree/162c6a72b1be12fcdf7d6bf4621f495b3c45b0cb) tables under the [ISC notice](licenses/MAX-II-V-ISC.txt). Two input polarity bits in `lib/open_virtex7.json.gz` and the cross-check of the Virtex-7 package tables use [OpenXC7 data](https://github.com/openXC7/database-virtex7/releases/tag/device-db-2026-07-14) under the [Project X-Ray ISC notice](licenses/Virtex7-XRay-ISC.txt). The MachXO3LF package generator uses the [Lattice boundary scan descriptions](results/open-lattice/README.md).

The CoolRunner-II, Virtex-7 and Certus-NX pin tables use [Project Combine](https://github.com/prjunnamed/prjcombine) data under the [0BSD option](results/openfpga/LICENSE.combine). Releases include `licenses/Project-Combine-0BSD.txt`. The [Certus-NX generator](results/open-lattice/README.md) also uses Project Oxide package data. The [MAX parts](results/open-intel/README.md) reference the CC0 max-cpld-fusemap package table.

The [open flows](results/native/README.md) use separate installations. These include OpenFPGA (xc2par and xc2bit under BSD-2-Clause, gp4par under LGPL), Silinx (Apache-2.0), OpenXC7, c10lp (GPL-3.0), nextpnr (ISC) and the DE0-Nano project (Apache-2.0 code and CC BY 4.0 data). The setup guides identify upstream projects and revisions. Tool distributions and downloaded device databases keep their own terms.

### GateMate EVB

The CCGM1A1 EVB pin mapping follows the LiteX-Boards platform by Gwenhael Goavec-merou (2023, BSD-2-Clause). The [GateMate build notes](results/gatemate/README.md) describe the user-provided OSS CAD Suite tools. The external programs and device database are not copied here.

### LiteX-Boards

```text
BSD 2-Clause License

Copyright (c) Copyright 2012-2026 Enjoy-Digital.
Copyright (c) Copyright 2012-2026 / LiteX-Hub community.
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### Amaranth Boards

```text
Copyright (C) 2019-2023 Amaranth HDL contributors

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

### Digilent XDC

```text
MIT License

Copyright (c) 2017 Digilent

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Apicula

```text
MIT License

Copyright (c) 2019 Pepijn de Vos

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
