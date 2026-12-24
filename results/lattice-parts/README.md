# Lattice order codes in the native CLI and Studio

The [package index](../../lib/lattice_parts.tsv) groups each model and package with its physical die and the order codes the native engine can pass to the open tools. Studio stores the selected order code in `DEVICE`. For command-line use, try `fpgaflow devices --device LCMXO3L-640E-6MG121I` or pass the same name to `build --device`.

| Backend | Indexed combinations | Scope |
|---|---:|---|
| MachXO2, MachXO3L/LF and MachXO3D | 810 order codes | All names from the bundled nextpnr matched to package pins and variant IDCODEs in Project Trellis. |
| CrossLink-NX and Certus-NX | 174 order codes | 72 production names, 30 ES and 72 ES2. The 42 ES names with no Oxide IDCODE are refused. |
| ECP5 | 95 die/package/grade combinations | The C and I spellings share a timing table. These spellings describe tool inputs. Check commercial availability separately. |

**What changed.** MachXO2 640U, 1200U, 2000U and 4000U, MachXO3L 640 and automotive LAMXO3D 4300 and 9400 now have their own model rows. MachXO3L and LF use separate rows where they previously shared an alias. The 1300 and 2100 models gain two packages each and the 4300 gains one in each series. ECP5 UM5G defaults to its required speed grade 8. In the absence of nextpnr, the picker and CLI resolve the same package and speed as a stock installation. A build checks the selected name against the installed router's list when available.

**Die and capacity.** Some package variants use a larger die. For example, the 1300 with CABGA256 uses the 2100 die and the 640U uses the 1200 die. Trial pins and the chip planner use the actual die. The router reports physical resource totals and does not enforce the smaller part's limits. Check capacity before relying on those estimates.

**Engineering samples.** The [pinned nextpnr Nexus architecture](https://github.com/YosysHQ/nextpnr/blob/9691ce8c43fa49cfa38c68778fdeb14bf7e4ca82/nexus/arch.cc#L69-L77) uses the production bitstream variant for ES2. This was also observed in the emitted FASM for LIFCL-17 and LIFCL-40. Only LIFCL-40 has a separate ES variant in the bundled Oxide database. Give a full engineering-sample name to request one. Model and package selection defaults to production parts. See the [earlier packer probes](../nexus_probes.md) and [ECP5 coverage](../ecp5-coverage.md).

## Software checks

The [52 counter builds](counter.csv) used the native Windows CLI with one routing seed, trial pins and a 50 MHz target. The sample covers all added MachXO model/package pairs, a package on each UM5G die and one on each Nexus die. Each build produced a bitstream, met the estimated timing target and passed both 2,000 cycles of routed simulation and formal comparison. The test also checked the selected model, package, part, image hash and MachXO configuration die and variant. Each CSV row records the exact code tested. Other grades, hard IP, electrical characteristics and physical boards were outside this run. **Never program these trial images.**

Use the [pinned toolchain](../../scripts/fetch_sources.sh) with the Trellis and Oxide data installed. Set `FPGAFLOW_TOOLCHAIN` to that installation and replace `toolchain` below with its location. The commands run from the repository root.

```sh
python scripts/lattice_parts.py toolchain --check
cargo test --manifest-path gui/Cargo.toml --locked --lib lattice_parts
cargo build --manifest-path gui/Cargo.toml --locked --bin fpgaflow
python tests/nextpnr/check_lattice_parts.py gui/target/debug/fpgaflow --output counter.csv
```

Omit `--check` to regenerate the index after updating the tools. Review differences against the device tables and run the counter tests before enabling new names.
