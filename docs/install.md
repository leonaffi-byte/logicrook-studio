# Installing

The quickest way to start is a release bundle for your platform from the [GitHub releases](https://github.com/leonaffi-byte/logicrook-studio/releases). To run the virtual FPGA from source instead, install stable Rust, Icarus Verilog and the native GUI build dependencies. For Ubuntu 24.04, install `build-essential pkg-config libxkbcommon-dev libgl-dev libx11-dev libwayland-dev iverilog ghdl`. Windows needs a linker for your chosen Rust toolchain. On macOS, use the Xcode Command Line Tools. Ensure `iverilog` and `vvp` are available on PATH. Run the [source quick start](../README.md#try-it-without-hardware). Building bitstreams also needs the family tools and matching databases.

For a complete build flow, choose one of the following options.

- the **release bundles** (Windows x64, Linux x86_64, macOS arm64 and x86_64): LogicRook Studio and the native `fpgaflow`
  command with a toolchain built for them. Download one from the GitHub releases, or build it with the scripts below;
- the **Python command `bin/fpgaflow`** in a source tree (Linux; WSL works), with the tools built by
  `scripts/install_deps.sh`. This is the flow the results in `results/` were measured with, and the one whose checks
  decode the bitstream ([`checks.md`](checks.md)).

Both use the same upstream commits and the same patches (`patches/`), which `scripts/fetch_sources.sh` clones and applies.

> **Naming note:** LogicRook Studio keeps the original `fpgaflow-studio` and `fpgaflow` executable and archive names, the `FPGAFlow Studio` / `fpgaflow-studio` per-user data folders, and `FPGAFLOW_*` environment variables for backward compatibility.

## Release bundles

The [Studio setup walkthrough](guide/setup.md) shows the device picker and chip database installer.
After installation, [build the FIR example](guide/first-build.md) without a board.

| Platform | Install | Build from source |
|---|---|---|
| Windows x64 | unzip `fpgaflow-studio-<version>-windows-x64.zip`, run `fpgaflow-studio.exe` | `scripts/build_win64_backend.sh` in an MSYS2 MINGW64 shell, then `cargo build --locked --release --manifest-path gui/Cargo.toml --bins` |
| Linux x86_64 | `scripts/install.sh --from-archive fpgaflow-studio-<version>-linux-x86_64.tar.gz` | `scripts/build_linux_backend.sh --package` |
| macOS | open the `.dmg` | `scripts/build_macos_backend.sh --package` |

The Linux bundle is built for Ubuntu 24.04 and uses its libraries. Other distributions need the same versions
(Boost 1.83, glibc 2.39 or later). Install them together with the simulators:

    sudo apt install libboost-filesystem1.83.0 libboost-iostreams1.83.0 libboost-program-options1.83.0 libboost-thread1.83.0 iverilog ghdl

Each bundle comes without chip databases (`fpgaflow-studio-<version>-<platform>`) and with every family's
(`...-full`). The chip databases are per family: nextpnr's (`share/nextpnr/<arch>/chipdb-*.bin`) and the bitstream
databases (`share/icebox`, `share/trellis/database`, `share/oxide`). `scripts/package_release.sh --db-packs` packs them
as `fpgaflow-db-{ice40,ecp5,machxo,nexus}-<version>.tar.gz`, the same for every OS, and lists them with their size and
SHA-256 in `fpgaflow-db.json`. The app installs a pack into a per-user folder (`fpgaflow db path`:
`%LOCALAPPDATA%\FPGAFlow Studio\databases\<version>` on Windows, `~/Library/Application Support/FPGAFlow Studio/...` on
macOS, `~/.local/share/fpgaflow-studio/...` on Linux; `FPGAFLOW_DB_DIR` overrides it), from the release it was built for
(`FPGAFLOW_DB_URL`, set by the release workflow; at run time it overrides the built-in address and can be `https://`,
`file://` or `http://` on this computer) or from a file, `.tar.gz` or unpacked `.tar`:

    fpgaflow db                                        # which families are bundled, installed or missing
    fpgaflow db install ice40 nexus                    # download, check the SHA-256, install
    fpgaflow db install --file fpgaflow-db-ecp5-1.0.0.tar.gz
    fpgaflow db remove ecp5

A pack must come from the same version as the app. nextpnr finds the chip databases through `NEXTPNR_CHIPDB_PATH`,
which the app sets, then next to its own program (`patches/nextpnr-common`).

`scripts/install.sh` (also bundled inside Linux `.tar.gz` archives as `./install.sh`) installs into `~/.local/fpgaflow` (`--prefix` to change it), links `fpgaflow` and `fpgaflow-studio`
into `~/.local/bin` and, on Linux, adds a desktop entry and stages `70-logicrook-fpga.rules` (run `./install.sh --udev-hint`
for the optional Linux USB/udev setup commands; no `sudo` is needed during install). When `SHA256SUMS.txt` is next to the archive, the archive must
match it. The prefix must be new, empty or an earlier install (marked by `.fpgaflow-install`): its contents are replaced,
and any other directory is refused. `--from-source` builds with the builder of the current OS instead.

The builders fetch the pinned sources into `~/fpgaflow-src` (`SRC_DIR` or `--src`), apply the patches, build, and stop
with an error if a source or a step is missing. Prerequisites are listed at the top of each script:

- **Windows** (`build_win64_backend.sh`): MSYS2 with the MinGW64 GCC, CMake, Ninja, Boost, Eigen, Python,
  zlib, bison, flex and pkgconf packages (plus `readline` when bundling MSYS2 Icarus Verilog), and Rust (`cargo`) on `PATH`. The result is `toolchain/`
  (`fpgaflow-synth.exe`, `fpgaflow-pnr-{ice40,ecp5,machxo2,nexus}.exe`, `fpgaflow-pack-{ice40,ecp5,nexus}.exe`,
  `fpgaflow-time-ice40.exe`, chip databases under `toolchain/share/`, nextpnr's in `toolchain/share/nextpnr/<arch>/`).
  Icarus Verilog and GHDL are copied in when
  the MSYS2 packages are installed. Yosys and nextpnr use a pinned version of mimalloc for C++ allocations.
  The builder fetches it automatically. To use `--no-fetch` with an older source tree, add the dependency
  with `bash scripts/fetch_sources.sh --src "$SRC_DIR" mimalloc`, where `SRC_DIR` points to the prepared
  tree. Set `FPGAFLOW_MIMALLOC=0` when running the builder to use the standard allocator and skip that dependency.
- **Linux** (`build_linux_backend.sh`): the Ubuntu packages in the script header (including `libboost-python-dev` and
  `python3-dev`: nextpnr's ECP5 and MachXO2 chip databases are generated with Project Trellis' Python bindings), and Rust.
- **macOS** (`build_macos_backend.sh`): Homebrew; the script installs its packages unless `--skip-brew` (GHDL is
  optional and skipped when Homebrew cannot install it). It builds a static Boost and every tool for macOS 13, and
  fails if a program in the bundle links a library outside the system (`/usr/lib`, `/System`) or needs a newer macOS.

The [release workflow](../.github/workflows/release.yml) checks the app version, tests a fresh checkout and builds a test design on each platform. On Linux it also tests the small bundle after installing the iCE40 pack. A tag matching the application version creates a draft. Manual runs upload build artifacts for inspection. See the [release checklist](releasing.md) before publishing.

## The Python command: `scripts/install_deps.sh`

`scripts/install_deps.sh` builds every tool from source at the commits behind the results and writes
`scripts/env.local.sh`, which the scripts read. Ubuntu 24.04 (WSL works).

    scripts/install_deps.sh --dry-run                  # prints every command, changes nothing
    scripts/install_deps.sh                            # prefix /opt/fpgaflow as root, else ~/.local/fpgaflow; sources in ~/fpgaflow-src
    scripts/install_deps.sh --prefix ~/fpgaflow --only trellis,nextpnr-ecp5
    bin/fpgaflow doctor                                # exit status 1 if a required tool or database is missing
    bin/fpgaflow test quick

What has been run: `--dry-run` for every component (`tests/fpgaflow/test_install_dry.sh`, part of `tests/run_all.sh`), and
a real run of `--only icestorm,nextpnr-ice40` (`results/ice40-parts.md`). The other trees behind the results were built by
hand with the same commands; if the script fails, each printed line can be run on its own. Allow about 20 GB of disk while
building (an estimate) and several GB of memory.

| Component | Version | Patches | Needed for |
|---|---|---|---|
| Yosys | 0.33 (2584903a) | none | iCE40 synthesis (with `lib/yosys/addsub1.cc`), ECP5 synthesis, the formal checks |
| Yosys | 0.70 (28ba3cb9) | `patches/yosys/0004` through `0011` for RAM, JSON, pass timing, flattening, logic optimization and cleanup | MachXO2/3 synthesis (`synth_lattice`) |
| Yosys for Nexus | 0.70 (28ba3cb9) | `patches/yosys/0*.patch` | Nexus synthesis |
| Project IceStorm | ee340bb | `patches/ul1k/icestorm-ul1k.patch`, `patches/icestorm/0*.patch` (LM timing, iCE5LP IR driver) | iCE40: `icepack`, `icetime`, chip databases, the decompiler's library |
| nextpnr-ice40 | 9691ce8c | `patches/ul1k/nextpnr-ul1k.patch`, then `patches/nextpnr/0*.patch` in order | iCE40 place and route |
| Project Trellis | a31ff70, recursive (database 9754ff4) | `patches/trellis-db/0*.patch` on the database, `patches/libtrellis/0*.patch` on libtrellis | ECP5, MachXO2/3: `ecppack`, Python bindings, timing database |
| nextpnr-ecp5 | 9691ce8c | `patches/nextpnr-ecp5/fix-*.patch`, then `0001`-`0007` | ECP5 place and route |
| nextpnr-machxo2 | 9691ce8c | `patches/nextpnr-machxo2/0*.patch`, then `patches/nextpnr-ecp5/0003`-`0007` (shared placer and router) | MachXO2/3/3D, built with all 13 dies |
| Project Oxide | ea3fe12, recursive | none | Nexus: `prjoxide`, database. Needs Rust |
| nextpnr-nexus | 9691ce8c | `patches/nextpnr-nexus/0*.patch`, then `patches/nextpnr-ecp5/0003`-`0007` | Nexus place and route |

Plus `iverilog` and Python 3 for the checks. `lib/yosys/*.so` are the two Yosys passes, built for both Yosys versions by
the `plugins` step (or `lib/yosys/build.sh`).

### Using your own tools

Each tool is a variable in `scripts/env.sh`; set it in the environment or in `scripts/env.local.sh`, which git ignores:
`YOSYS`, `YOSYS_LATTICE`, `YOSYS_NEXUS`, `NEXTPNR`, `NEXTPNR_ECP5`, `NEXTPNR_XO`, `NEXTPNR_NEXUS`, `ICEPACK`, `ICETIME`,
`ICEBOX_PY`, `ECPPACK`, `PRJOXIDE`, `TRELLIS`, `PYTRELLIS`, `OXIDE`. The Trellis and Oxide checkouts default to
`$FPGAFLOW_SRC/prjtrellis` and `$FPGAFLOW_SRC/prjoxide` (`FPGAFLOW_SRC` defaults to `~/fpgaflow-src`, where
`install_deps.sh` puts them). `fpgaflow` says which tools are missing before it starts. An upstream `nextpnr-ice40` will
not take the flow's options, and has no UL1K.

## Programmers

None is built here. `iceprog` comes with IceStorm; `ecpprog`, `ecpdap` and `openFPGALoader` are their own projects.
Install the programmer for your board and put it on `PATH` (or inside `toolchain/bin`). In Studio, the **Program** page
can invoke `iceprog`, `ecpprog` or `openFPGALoader` on Lattice targets after a confirmation dialog (programming is
disabled for experimental families). On the command line, `bin/fpgaflow program` only prints commands for the tools it
finds on `PATH` and never runs them. None of these commands has been tried on hardware here.

For USB driver and serial port permissions notes across Windows, Linux and macOS, see
[Hardware workflow and limits](guide/delivery.md#hardware-workflow-and-limits).
