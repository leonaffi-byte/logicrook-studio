# Intel SOF build measurements

Each row of [counter.csv](counter.csv) records an actual Quartus Prime Lite 23.1std.1 Build 993 compilation of the same [24-bit counter](counter.v) on Windows. The design clocks two LED outputs from a 50 MHz scalar input. These images are **unverified**. No board was connected or programmed.

The tests produced 71 SOFs for 71 of the 578 exact part names in the [Intel catalog](../../lib/synth_intel.tsv). They cover all 57 model names and all 30 distinct family and package-code pairs. A single model can have several package and speed options. Coverage of a package code on one model says nothing about whether another model in that package will fit. The CSV identifies the exact part tested in each run.

| Family | Models | Exact parts built | Package codes |
|---|---:|---:|---|
| Cyclone 10 LP | 8 | 14 | E144, F484, F780, M164, U256, U484 |
| Cyclone IV E | 9 | 12 | E22, F17, F19, F23, F29, M8, M9, U14, U19 |
| Cyclone IV GX | 8 | 10 | F14, F19, F23, F27, F31 |
| MAX 10 | 32 | 35 | E144, F256, F484, F672, M153, U169, U324, V36, V81, Y180 |

## Evidence and limits

The [sweep](../../scripts/quartus_sweep.py) uses the [external Quartus bridge](../../scripts/build_quartus.py). A result requires successful compilation, the requested part in the fitter summary, three user-assigned physical pins, the selected I/O standard on each, an input clock with a 20 ns period and an SOF bearing the exact part name. The SOF check parses record lengths and checks the target, configuration payload and trailer. It does not decode the programmed logic or compare it with RTL. The SHA-256 values identify the observed files. Compiler metadata or tool changes may alter a rebuilt image.

The `clk`, `led0` and `led1` columns are package sites for `clk`, `led[0]` and `led[1]`. Two runs use DE10-Lite and DE0-Nano clock and LED locations from the [virtual board table](../../lib/virtual_boards.tsv). Other locations are synthetic test assignments. Treat all rows as build experiments. The CSV includes fitted logic elements and registers, TimeQuest worst-case setup and hold slack in ns, the compilation warning count including critical warnings, and any critical warning numbers.

Only the primary clock is constrained. There are no board-level I/O delays, electrical checks or board thermal models. Quartus warned about incomplete I/O assignments (15714) even with all locations and I/O standards specified. On 17 single-supply MAX 10 builds, critical warning 16562 asks for a power utilization review. This experiment did not establish power limits or hardware safety.

## Reproduce

Install Quartus with the required device support. Set PATH to include `quartus_sh` or supply `--quartus-sh` with the full executable path. Use a new CSV filename each time. By default the sweep rebuilds the exact recorded pins and discards temporary projects and images after measurement.

```sh
python scripts/quartus_sweep.py --part EP4CE22F17C6 --out one.csv
python scripts/quartus_sweep.py --jobs 3 --out rerun.csv
python tests/nextpnr/test_quartus_sweep.py
```

The [offline audit](../../tests/nextpnr/test_quartus_sweep.py) checks catalog membership, package coverage, source identity, pin syntax, measurements and distinct image digests. Set `QUARTUS_SH` to include a fresh single-part build in the test.

To try a different exact catalog alias, use the optional discovery mode. Its companion `quartus_cdb` query reads bonded package sites from the local device installation, favors clock inputs and ordinary user I/O, and emits explicit location assignments for a new fit.

```sh
python scripts/quartus_sweep.py --discover --part 10M02DCV36C8G --out candidate.csv
```

The fit is essential. An initial candidate used A2 on `10M02DCV36C8G`, where the fitter reported a conflict with CONF_DONE. The selector now excludes that function. A failed target produces no evidence row and a nonzero process exit. To retain an SOF and inspect the full reports, follow the [standalone bridge instructions](../synthesis/intel.md#optional-quartus-sof-export) with your own verified board constraints.
