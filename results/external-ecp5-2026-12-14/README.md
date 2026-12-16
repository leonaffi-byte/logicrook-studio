# ECP5 benchmark on four open-source designs

14 December 2026 · Windows 11 Pro x64 build 26300 · Intel Core i7-14700 · 32 GB RAM

[Interactive comparison](index.html) · [Individual trials](runs.csv) · [Input and tool hashes](manifest.json) · [Replay script](replay.py)

The current release took **271.5 seconds** across four fresh builds, using the sum of the per-design medians.
The saved version took **568.7 seconds** and the official OSS CAD Suite took **411.7 seconds**.
That is **52.3% less time** than the saved version and **34.1% less time** than OSS.
All three flows met the 50 MHz target on AES, VexRiscv and JPEG IDCT. All three missed it on SHA-512.

## Build time in seconds

Each entry is the median of three independent builds with the same seed. Speedup divides the comparison time by the current time. The total estimates sequential work even though the measurements ran in parallel on separate cores.

| Design and pinned RTL | Current | Previous | OSS | vs. previous | vs. OSS |
|---|---:|---:|---:|---:|---:|
| [AES](https://github.com/secworks/aes/tree/422caf0c7099b00fff748d903e5494812d4a1dde/src/rtl) | 78.4 | 139.0 | 91.1 | 1.77× | 1.16× |
| [SHA-512](https://github.com/secworks/sha512/tree/24b048915205a86a1900084c277a87c4eaa7290d/src/rtl) | 131.3 | 331.3 | 206.6 | 2.52× | 1.57× |
| [VexRiscv Full](https://github.com/litex-hub/pythondata-cpu-vexriscv/blob/642ecfed1c84460555d6d803d660cc60cfc1ecb6/pythondata_cpu_vexriscv/verilog/VexRiscv_Full.v) | 28.1 | 44.9 | 30.0 | 1.60× | 1.07× |
| [JPEG IDCT](https://github.com/ultraembedded/core_jpeg/tree/bb03cce45d0b7459d395486e9e1db3de1b416bd2/src_v) | 33.7 | 53.4 | 84.0 | 1.59× | 2.49× |
| **All four** | **271.5** | **568.7** | **411.7** | **2.09×** | **1.52×** |
| **Three that met timing** | **140.2** | **237.4** | **205.1** | **1.69×** | **1.46×** |

## Timing, area and routing

Each triple lists **current / previous / OSS**. Frequency is the final nextpnr static timing estimate after routing. Logic counts are TRELLIS_COMB. Router1 time comes from the routing log and is included in the build time. The last column covers all three flows.

| Design | LFE5U | Clock (MHz) | Logic cells | Median Router1 time (s) | 50 MHz |
|---|---|---:|---:|---:|---|
| AES | 25F | 64.99 / 64.99 / 56.04 | 9,111 / 9,111 / 9,244 | 23.02 / 61.59 / 31.57 | Met |
| SHA-512 | 25F | 48.06 / 48.06 / 47.89 | 7,905 / 7,905 / 7,919 | 73.54 / 246.29 / 131.56 | Missed |
| VexRiscv Full | 85F | 93.79 / 93.79 / 85.42 | 4,153 / 4,153 / 3,908 | 3.06 / 8.88 / 9.18 | Met |
| JPEG IDCT | 85F | 74.15 / 73.82 / 70.89 | 4,948 / 4,947 / 4,947 | 3.52 / 9.03 / 56.39 | Met |

- **SHA-512** contributed 67% of the time saved against the previous release. The faster build still missed the target by 1.94 MHz.
- **JPEG IDCT** used 33 MULT18X18D units. This exceeded the 25F device’s 28 units in all flows, so all measured IDCT builds used the 85F. The current flow took 3.52 seconds in Router1 compared with 56.39 seconds in OSS.
- **VexRiscv Full** used 245 more combinational cells on LogicRook than OSS (+6.3%). It reached 8.37 MHz higher estimated frequency. All three synthesizers reported the same 20 undriven-wire warnings in the generated RTL. The modest build-time difference versus OSS is sensitive to system load.
- Each flow reproduced its own bitstream across the three repetitions of each design. The two LogicRook versions matched byte for byte on AES, SHA-512 and VexRiscv. JPEG IDCT differed. The current release logged initialization of 8,192 previously unspecified distributed RAM bits to zero and used one extra combinational cell.

### Full JPEG decoder

The complete [UltraEmbedded decoder](https://github.com/ultraembedded/core_jpeg/tree/bb03cce45d0b7459d395486e9e1db3de1b416bd2/src_v) failed during synthesis in all three Windows flows. Windows recorded stack overflow 0xC00000FD for each synthesizer. A verbose OSS rerun stopped in OPT_MUXTREE. The full decoder produced no bitstream. The JPEG entry measures the upstream jpeg_idct top with its eight unmodified Verilog sources. The full decoder and the smaller-device fit test are excluded from the 36 trials.

## Method

- **Versions.** Current is the installed December 14 LogicRook release with its sibling toolchain. Previous is the saved pre-optimization December 13 CLI with the original repository toolchain. Both report Yosys 0.70+post and Trellis a31ff70. The current nextpnr reports 9691ce8c+fpgaflow. The previous one has no version string. The [official Windows OSS CAD Suite 2026-12-13](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-12-13) supplied Yosys 0.71+243 (f67048a5f), nextpnr-ecp5 0.11.1-164-g43d068fb and ecppack 1.4-92-g2b85dc4. The manifest fingerprints the executables and the official archive.
- **Inputs.** Each design used identical RTL and deterministic benchmark pins across flows. Secworks AES and SHA-512 targeted LFE5U-25F CABGA381. VexRiscv Full from LiteX and the JPEG inverse DCT targeted LFE5U-85F CABGA756. All targets used speed grade 6 and 50 MHz. The generated LPFs assign a clock pin and fixed I/O locations for comparison only. They have no board-level electrical validation.
- **Timed work.** Each build started with a new work directory and ran synthesis, seed 1 placement and routing, post-route JSON output and compressed bitstream packing. LogicRook used its native build defaults with `--seeds 1 --no-check` and the current release also used `--rebuild`. No cached results were accepted. Native times use the engine's `elapsed_s` in flow.json. OSS times measure wall time from launching Yosys to ecppack completion. Downloading, pin generation and result collection are excluded. Each flow used its own synthesis implementation and placement and routing settings. This measures the complete toolchains.
- **Stock invocation.** The replay uses read_verilog, hierarchy, synth_ecp5 and the standard nextpnr-ecp5 placer and router. It passes the target, device, package, speed, seed, LPF, `--timing-allow-fail` and `--write`, then runs ecppack with `--compress`. LogicRook exit 3 is expected with checks disabled. Exit 1 was accepted only for a reported timing miss with a valid bitstream. Both the final clock and bitstream were checked for each trial.
- **Host.** Triplets ran simultaneously on separate physical performance cores. Logical CPU indices rotated between trials. Two different triplets could overlap, and background activity and the OS file cache were uncontrolled. The native executables and all work directories were on the C drive. The standalone suite was on the F drive. Each CSV row records the CPU, timings, resources and SHA-256 digest. Preliminary runs, diagnostics and the independent replay are excluded.
- **Limits.** These are one-seed results. The repeats measure runtime variation. Assessing placement variation would require different seeds. All timings exclude simulation and formal checks. Functional equivalence remains untested. There was no hardware run. Clock estimates are specific to each toolchain's timing model. The results apply to these ECP5 builds and do not establish performance on other FPGA families or for verified, cached or multi-seed builds.

## Replay on Windows

Use Python 3.10 or newer and the exact binaries in the manifest. The default paths are relative to the repository root. They point to `gui/target/release/fpgaflow.exe`, `gui/target/release/toolchain`, `gui/target/speed-review/baseline.exe` and `toolchain`. The saved binaries are local build artifacts. Paths can be supplied explicitly. The script checks the binaries before downloading the pinned source files.

Extract the [official archive](https://github.com/YosysHQ/oss-cad-suite-build/releases/download/2026-12-13/oss-cad-suite-windows-x64-20261213.tgz) into a separate directory. From the repository root, substitute the path to the extracted suite and choose a fresh output folder.

```powershell
python results/external-ecp5-2026-12-14/replay.py --oss "path/to/oss-cad-suite" --output "work/external-ecp5-replay" --rounds 3 --cpus 2 4 6
```

Choose three distinct physical cores on the host or omit `--cpus` for sequential measurements. The script runs one design at a time. The original measurements used two groups of cores, recorded in the CSV. Use `--prepare-only` to check inputs without building, `--projects pythondata-cpu-vexriscv` for a single comparison or `--projects core_jpeg --rounds 1` to investigate the full decoder failure. The output folder contains individual logs and bitstreams, along with a new runs.csv.
