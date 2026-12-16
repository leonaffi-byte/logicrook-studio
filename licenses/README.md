# License inventory

LogicRook Studio's original code uses the [ISC license](../LICENSE). Third-party work retains its own terms. See [attribution and source notes](../THIRD_PARTY_LICENSES.md) for the application, examples, fonts, board tables, modified tools and separately installed flows.

## Scope of the source release

This repository contains source, patches, examples, test records and the illustrated handbook. A clone does not include the external EDA executables, simulator distributions, proprietary tools, Cargo registry archives or built chip database packs. Each binary build needs its own review.

* [rust.csv](rust.csv) records 389 distinct versioned registry packages across [Studio](../gui/Cargo.lock) and the [Oxide packer](../patches/prjoxide/Cargo.lock). It includes crates for multiple targets and build dependencies. Each package checksum was compared with its lockfile. License expressions come from the packaged Cargo manifests. The file names identify candidate notices, not a determination about every source file in the archive.
* [upstreams.csv](upstreams.csv) covers 22 pinned core Git entries including submodules, plus mimalloc. It lists the revisions, root notice files found in the snapshots and selected [local copies](notices/). The Boost.Regex snapshot references the [Boost Software License](https://www.boost.org/LICENSE_1_0.txt) in source headers. Inspect nested third-party directories as part of each tool build.
* The original license and attribution stay with [VoxLink](../designs/vox_ul1k/SOURCE.txt), [PicoRV32](../designs/rv32i_ecp5/picorv32.v) and the [IceStorm netlist utility](../tools/icebox_vlog.py). The font files have their [own license texts](../gui/assets/fonts/). External benchmark records describe the upstream projects. They do not grant rights to the upstream code.

## Notice review

Fifty registry packages had no standalone notice under the conventional names checked. For 47, the supplement column links to upstream notices or licensing notes. For GNU WinAPI import libraries the upstream tag provides the corresponding 0.4.0 manifests. The other supplements use the revision recorded in the crate. The Phosphor font and default egui fonts also have supplemental entries. The packaging step combines these with files in each target's downloaded crates.

Review the following items before distributing affected binaries or an archive of third-party sources.

- The [dispatch 0.2.0](https://crates.io/crates/dispatch/0.2.0) manifest declares MIT. [r-efi 5.3.0](https://crates.io/crates/r-efi/5.3.0) and [6.0.0](https://crates.io/crates/r-efi/6.0.0) declare MIT, Apache-2.0 or LGPL-2.1-or-later. Confirm the applicable notices if a target includes these packages. The manifests alone were recorded for these three.
- Check the SDK-derived framework bindings described in the [objc2 licensing notes](notices/objc2-7f976f7e.txt) when preparing macOS packages. Review the actual target graph and Apple SDK terms.
- Match each executable and shared library, including the GNU runtime, Readline, Tcl, simulator libraries and other platform dependencies, with its build recipe, notices and any required source. Check the exact GHDL libraries included. A source-package recipe may need additional downloads. Review optional toolchains separately if bundled.
- Keep signed package inputs and checksums with the build record. Check the source provision requirements of each applicable license, including [GPL version 2 section 3](https://opensource.org/license/gpl-2-0), before distributing binaries. Do not treat a checksum or inventory as permission to distribute.

## Updating dependencies

Run python3 scripts/check_licenses.py from the repository root. It verifies the two lockfiles, top-level pins and presence of the listed local notices. It runs during the release checks. When a version changes, re-read the crate manifest and the notice files from its checksum-verified archive. Update the CSV entry, its supplemental texts and the source link. For Git upgrades, regenerate the upstream snapshot with scripts/archive_upstreams.py, compare submodule commits in UPSTREAM.json and review changed notices. Repeat the [platform checks](../docs/releasing.md) for each binary.
