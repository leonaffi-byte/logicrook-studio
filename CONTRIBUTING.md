# Contributing to LogicRook

Start with the [roadmap and ownership map](docs/roadmap.md) and the [handbook maintenance map](docs/guide/map.md). Each lists the files and checks affected by a change.

## Reproduce the checks

Use stable Rust, Python 3.11 or later, Git and Bash. Install the [native build dependencies](docs/install.md) for your platform. Use a Python virtual environment for the guide dependencies. From the repository root run the following commands.

```sh
python3 -m pip install -r docs/guide/tools/requirements.txt
cargo test --locked --manifest-path gui/Cargo.toml
cargo build --locked --manifest-path gui/Cargo.toml --bin fpgaflow
python3 -B scripts/report_ip.py --cli gui/target/debug/fpgaflow --check
python3 -B scripts/report_boards.py --check
python3 -B docs/guide/tools/build.py --check
python3 -B scripts/check_release.py
bash scripts/privacy_scan.sh
```

Use the Windows executable suffix on Windows. For the virtual panel integration suite, install Icarus, vvp and GHDL and run `cargo test --locked --manifest-path gui/Cargo.toml --bin fpgaflow-studio virtual_fpga:: -- --include-ignored`. Use a native Linux filesystem for temporary test data when running under WSL. Some tests require hard links.

## Propose a change

Describe the user problem, how to reproduce it, the expected result and what you tested. Include a small example or regression test. For UI changes, cover light and dark themes, small windows and keyboard navigation. For routing or optimization changes, record the exact inputs, versions, seeds, timing constraints, resource use and verification results. Separate simulated results from hardware observations. Do not include proprietary vendor files, machine paths or personal details.

For new boards, link a redistributable source for the exact revision, check pin polarity and record unsupported features. A simulation-only profile must never emit hardware constraints. Keep hardware evidence separate from simulator recordings. See the [hardware test procedure](results/scope/README.md#physical-validation).

## Dependencies and publication

Contribute under the [terms for the files you change](licenses/README.md). Mark new Studio and CLI implementation files with `SPDX-License-Identifier: MPL-2.0`. Keep reusable IP and exported HDL under [ISC](lib/ip/LICENSE), including the full notice in each export. Test both the generator and its output when changing a wizard. Retain upstream notices and document new dependencies and provenance in [third-party notices](THIRD_PARTY_LICENSES.md). The [release procedure](docs/releasing.md) describes how to reproduce the pinned sources, check the archives and prepare a draft. Never include private history or credentials when starting a public mirror.
