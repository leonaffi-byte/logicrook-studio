# Preparing a public beta

## Source tree

Maintain the Studio UI, engine, CLI, IP, patches, examples, tests and handbook in this repository. Keep downloaded checkouts, database builds, private plans and vendor reports outside version control. For a first public import use a reviewed snapshot with fresh history. Ignoring a file does not remove it from earlier commits. Review the proposed file list before creating the snapshot. Do not push a development branch containing private history.

The [fetch recipe](../scripts/fetch_sources.sh) is the authoritative source for core Git revisions and patch order. It uses separate nextpnr checkouts for the four routers. Use a dedicated disposable source directory. The fetcher resets its checkouts, including submodules.

```sh
python3 scripts/archive_upstreams.py --list --windows
bash scripts/fetch_sources.sh --src "$HOME/fpgaflow-src"
python3 scripts/archive_upstreams.py --src "$HOME/fpgaflow-src" --output "$HOME/core-sources.tar.gz"
```

The last command exports committed files from the pinned Yosys, IceStorm, Trellis, Oxide and nextpnr trees, including ABC, device data and other submodules. It records their commits in `UPSTREAM.json`. For Windows, run `bash scripts/fetch_sources.sh --src "$HOME/fpgaflow-src" mimalloc` too and pass `--windows` when archiving. Keep the matching LogicRook commit with this archive for its patches and build scripts. The archive is a source snapshot for inspection. It excludes build products, Git histories, Rust crates, OS packages, optional vendor flows and proprietary tools. Never substitute it for a review of the exact binaries being shipped.

To cache Rust dependencies use `cargo vendor --locked --manifest-path gui/Cargo.toml <new-directory>` and keep the configuration printed by Cargo with the cache. See [third-party notices](../THIRD_PARTY_LICENSES.md) for the optional tools and database terms. A single checkout can coordinate these builds without copying every upstream project's development history.

## Reviewing the license inventory

Review the [license inventory](../licenses/README.md) when updating dependencies. The offline check compares both Cargo lockfiles and the core source pins. It checks that the recorded notices exist. Binary provenance, platform licensing and source offers still require review.

## Distributing Studio and its IP

Keep [MPL-2.0](../LICENSE), the original [ISC notice](../licenses/ISC.txt), the [IP license](../lib/ip/LICENSE) and all third-party notices in the distribution. The workflow archives the matching Studio tree as `fpgaflow-source-<version>.tar.gz` alongside the separate core upstream archive. Check that `SOURCE.txt` in each bundle points to the same public revision, that recipients can obtain the covered source and that the source archive is in the checksum list. For local builds, provide the exact source including local changes and update the source location before distribution. See [Mozilla's distribution guidance](https://www.mozilla.org/en-US/MPL/2.0/FAQ/).

## Checks before making a tag

1. Set the application version in `gui/Cargo.toml`, update the matching entry in `gui/Cargo.lock`, review [release notes](../RELEASE.md) and update the workflow input default. The version must match the database manifest. Confirm the project name and public repository URL.
2. From a fresh clone run [the contributor checks](../CONTRIBUTING.md), including `python3 scripts/check_release.py --tracked`. Ensure the full source history is intended for publication. Inspect screenshots for private information.
3. Run the **Release** workflow manually with the exact version, without the leading v. This builds on Linux, Windows and both Mac architectures. Inspect the results on each intended platform. A local build cannot establish that a hosted runner passed. Distribution signing and macOS notarization require the publisher's credentials.
4. Unpack each full bundle in a clean directory. Run `fpgaflow doctor`, start Studio, step the virtual Basys 3, open `Guide.html` and build the CRC example. Check the small bundle with an empty database directory. Install the matching iCE40 database, repeat the build and check the simulation and formal verdicts. Record the tool versions and operating systems.
5. Review the bundled notices and dependency inventory. Match each externally built binary to its actual source revision, patches, build scripts and notices. For binaries requiring corresponding source, prepare that source alongside the downloads. Check transitive libraries and simulator packages separately. In the Windows bundle, compare `licenses/msys2/PACKAGES.csv` with `SOURCES.json` in the Windows source archive. A link to an upstream default branch is insufficient for this review. If evidence is incomplete, keep the affected package in draft.
6. When authorized, push a version tag matching the tested commit. The workflow creates a **draft** on success. Review the release notes, prerelease flag, file list, checksums and installation instructions before publishing. Include the source archive and required notices. Keep the SHA-256 list synchronized with all downloads. Do not include local launchers, old executables or unrelated archives.

## Known limits

Hardware validation remains open. Follow the [capture procedure](../results/scope/README.md#physical-validation) before publishing measurements. The board survey measures public repository mentions. A simulation profile does not certify an electrical pinout, timing margin or programming workflow. Report whether each result comes from simulation, routing, formal comparison or a physical test.
