# Maintaining the handbook

The canonical pages live next to the code in `docs/guide`. Review documentation in the same change as the feature. The [maintenance map](map.md) is generated from topic assignments, with direct links to the relevant sections and images. Use the offline handbook's search for incidental wording and shortcut strings.

## Find everything affected
<!-- topics: maintenance -->

From the repository root use Python 3.10 or later with `markdown-it-py`. Reading the generated HTML requires no Python, server, network or package installation.

```sh
python -m pip install -r docs/guide/tools/requirements.txt
python docs/guide/tools/build.py --affected gui/src/engine/objective.rs
python docs/guide/tools/build.py --affected pins gui/src/chip_planner.rs
python docs/guide/tools/build.py
python docs/guide/tools/build.py --check
```

1. Start with a changed repository path or topic key. Shared files such as `main.rs` deliberately match multiple topics. Narrow the list using the symbols in the map. Search the book for old button names, flags, result text and synonyms too.
2. Edit the primary Markdown page and its linked tutorial steps, tables and failure cases. Update the related project references listed in the map. Change any linked sample and rerun it.
3. Headings at level two carry a following `<!-- topics: key otherkey -->` comment. Use every relevant key for that section. The opening text of each page is associated with its primary topics. Add new keys, source pointers, checkpoints and navigation in `tools/catalog.py`. Use descriptive headings and normal relative Markdown links.
4. Regenerate affected screenshots when controls, defaults, example data or visual layout change. Update captions, alt text and numbers quoted elsewhere. Run the generator and check again. Commit the Markdown, relevant assets, generated `map.md` and `index.html` together.
5. Check mode exits with an error for stale generated output, invalid section references, missing files, unknown topics, broken source pointers, unreferenced screenshots and inconsistent counter snippets. Manual review is still required for meaning, new behavior, external links and the appearance of screenshots.

## Capture real screens
<!-- topics: maintenance setup projects -->

Run `python docs/guide/tools/capture.py` on a graphical desktop with Rust, the locked Cargo dependencies, a working native bundle and the ECP5 database. Use the same Rust toolchain and linker environment as for a release build. On Windows use the 64-bit MinGW tools first on PATH when building the GNU target. Keep temporary space available and use a temporary path without spaces. The capture expects the standard `gui/target/release/toolchain` or an explicit `FPGAFLOW_TOOLCHAIN`. Use a full bundle for the screens shown here.

The capture script temporarily creates an exclusive Cargo example and removes its own source afterward. It compiles the Studio application modules with a separate entry point in `tools/capture.rs`. It uses a temporary profile, the four built-in samples and a new FIR copy. It selects Balanced, starts a real simulation and native build, and saves the viewport pixels losslessly. It never selects a programming operation. The separate window may appear during capture. Let it finish.

Inspect the output at full size before committing. Check for local paths, stale state, unreadable text or blank panels. Verify that the FIR waveform contains signals, the Summary verdict and measurements agree with the text, and the project, package and seed settings match. If the working directory or toolchain changes, rerun both the capture and the [CLI exercise](cli.md#repeat-the-fir-build). The generator checks file references. It cannot tell whether a pictured value changed.

## Release checks
<!-- topics: maintenance cli verification -->

- Start offline at **Projects**, try the FIR walkthrough, then run the counter test with the good and deliberately broken increment in a working copy. Confirm you can distinguish generated input from a passing assertion.
- Test the CLI examples in a clean directory and verify exit status, VCD, report and bitstream. Check a second build for reuse. Keep hardware validation separate from software results.
- Open `index.html` directly in a browser. Search for `Objective` and `Ctrl+K`, navigate to a section, enlarge a screenshot, dismiss it with Esc and check Back. Try a narrow window and print preview.
- When distributing the guide, keep its relative file structure. Repository references use sibling paths under `docs`, `gui`, `designs`, `lib` and `results`. Ship the checkout for all source links. The generated HTML contains the handbook text, styles and scripts and loads the screenshots from `images`.
