# `fpgaflow`: command line, constraints, tests, docs, open-source readiness

**Result:** `tests/run_all.sh quick` ran for real, whole, exit status 0: 14 passed, 0 failed, 4 skipped (2026-11-02 01:19 to 02:05). The 4 skipped are full-mode tests, which were not run by instruction. The privacy scan passed in that run, and fails again now on a raw log another stream wrote afterwards: see below.

`bin/fpgaflow` never calls a bitstream good: it says which checks ran. Exit status 0 needs a pass from every step the device has, so on MachXO2/3 (no formal check) and Nexus (no check) a build ends in 3, not 0.

Times from this host are invalid: memory fell to about 1.2 GB free during the runs, shared with other streams. Fmax figures below are from 1 or 2 seeds and only show that the commands work.

## What exists

| Deliverable | Where | Tested how |
|---|---|---|
| Command line: `devices`, `build`, `check`, `formal`, `timing`, `sim`, `program`, `report`, `test`, `new`, `constraints` | `bin/fpgaflow` | `tests/fpgaflow/test_cli.sh`: each failure path made to fail |
| Device table, 66 rows, 28 blocked with the reason | `lib/devices.tsv` | `tests/fpgaflow/test_table.sh`: every blocked row refused, broken tables refused |
| Constraints: PCF, LPF, PDC, SDC clock subset, translation, report of what cannot apply | `lib/fpgaflow/constraints.py` | `tests/fpgaflow/test_constraints.py`, error files in `tests/fpgaflow/bad`, `dropped` |
| Test runner, quick and full, summary and exit status | `tests/run_all.sh` | Quick run below; full not run, by instruction |
| Docs | `docs/getting-started.md`, `constraints.md`, `install.md`, `checks.md`, `families.md` | Claims point at results files. Read, not machine-checked |
| Install from source | `scripts/install_deps.sh` | `--dry-run` only |
| Privacy scan of what git would add | `scripts/privacy_scan.sh` | Planted faults below |

Exit status: 0 ok, 1 failed or target missed, 2 refused, 3 not run or not checked, 4 build failed.

## Quick mode, run for real

| Test | Result | What it did |
|---|---|---|
| `fpgaflow_table` | PASS | 28 blocked devices refused, broken tables refused |
| `fpgaflow_constraints` | PASS | All cases, error files included |
| `install_deps_dry` | PASS | All components, 32 patches named; nothing changed. The install itself has not been run |
| `fpgaflow_cli` | PASS | 75 paths as expected |
| `privacy_scan` | PASS | Nothing found in 3192 files, at that moment |
| `yosys_cmptree` | PASS | 180 comparisons equivalent, planted error caught |
| `yosys_shiftneg` | PASS | 9 cases equivalent, planted error caught |
| `smoke_ice40` | PASS | As the table says, build exit status 0 |
| `smoke_ecp5` | PASS | As the table says, build exit status 0 |
| `smoke_machxo2` | PASS | As the table says, build exit status 3 (no formal check in the table) |
| `smoke_nexus` | PASS | As the table says, build exit status 3 (no check in the table) |
| `ecp5_time_tiny` | PASS | 636.54 MHz by hand, 318.27 MHz with the capture clock inverted |
| `ecp5_models_one` | PASS | `lutramneg`: check pass, planted 2 of 2 caught |
| `hardip_one` | PASS | `hip_gb_hx1k`: check pass on the open and the iCEcube2 result. It compares with a local reference bitstream, so a clean clone has no reference |
| `nextpnr`, `hardip_all`, `ecp5_models_all`, `ecp5_time_all` | SKIP | Full mode only |

Earlier attempts, for the record:

- The first run reached the smoke steps with `privacy_scan` FAIL: a raw log of the MachXO stream, `results/machxo_cells_formal.txt`, held 3 `/mnt/c` paths. I removed that prefix and ran everything again; the table above is the second run.
- That first run then waited more than 30 minutes at the memory gate. `run_all.sh` asked 4000 MB around each smoke step while `fpgaflow` already gates each of its own heavy jobs. I stopped it by process id and lowered the outer sizes: smoke 500, `ecp5_models_one` 1500, `hardip_one` 1500. Peak of one process on the last two: 1.16 GB. The memory gate itself was not bypassed.
- **The `pkill -f 'vvp -n sim'` at 23:51:10 on 1 Nov (another stream's mistake):** no simulation of mine was running. My runner sat in the memory gate from 23:43:34, and nothing under `/root/par/cli` changed between 23:45 and 23:58. Nothing needed a rerun for this; every figure in the table above comes from the later run, after the kill.

## Do the tests catch anything?

| Test | Fault planted | Caught |
|---|---|---|
| `test_constraints.py` | 14 faults in a copy of `constraints.py` (`big/cli/plant_constraints.py`) | 14 of 14. One escaped at first (LPF period units); a test was added |
| `test_cli.sh` | Wrong LUT in a real bitstream, check and formal | Both FAIL, exit 1 |
| `test_cli.sh` | Checker that hangs; checker that crashes; formal script that crashes | Exit 3, not a pass |
| `test_cli.sh` | Timing target too high | Exit 1 |
| `test_cli.sh` | Fake programmers first on `PATH` | Never started by `program` |
| `test_table.sh` | Blocked devices, broken table files | All refused, exit 2 |
| `run_all.sh` | `RUN_ALL_PLANT=1`, a test that fails; unknown mode | Exit 1; exit 2 |
| `privacy_scan.sh` | Planted path, private word, un-ignored `bitmap.bin` | Each exit 1 |

LPF and PDC translations, and PCF with SDC, of the same pins give a bitstream bit-identical to the PCF build (`test_cli.sh`). That shows the translation for the constructs used, not for all of them.

## One design per family, end to end

`tests/smoke/run.sh` on each family in quick mode, and two seeds on repo designs. Check and formal verdicts for repo designs match `results/ecp5-verify.md` and earlier iCE40 results.

Figures below are from the 2-seed run on repo designs, before the part-selection fix on MachXO and Nexus; the smoke steps of the final quick run used `tests/smoke/counter.v` and passed.

| Family, device | Design | Fmax source | Check | Formal | Exit |
|---|---|---|---|---|---|
| iCE40HX1K | `crc8_hx1k` | icetime | pass | 618 proven | 0 |
| ECP5 LFE5U-25F | `crc8_ecp5` | `tools/ecp5_time.py` | pass | 1072 proven | 0 (see note) |
| MachXO2 LCMXO2-1200HC | `crc8_xo2` | nextpnr's own | pass | not run | 3 |
| CrossLink-NX LIFCL-40 | `uart_lifcl` | nextpnr's own | not run | not run | 3 |

Note: the first formal run on `crc8_ecp5` failed with `equiv_ecp5.py: ValueError: too many values to unpack`, because another stream was editing that script during the run. `fpgaflow` reported it as a failed proof; rerun through `fpgaflow formal` it passes. That is why a crashed checker now ends in exit 3, not 1.

## Bugs the tests and reruns found

Relative output directory in `new`; part selection picked speed 4 rather than the fastest; a colon in the pass line broke a parser; a crashed formal check read as a failed bitstream. All fixed and covered.

`install_deps.sh` did not apply `patches/nextpnr-nexus`, which another stream added during this work, so an install would have built a Nexus tool without them. Found by listing the patch directories, not by a test: `test_install_dry.sh` did not look at that directory. Both fixed; the test now does, and would catch it. A new patch directory still needs adding to that test by hand.

## The table lags the other streams, on purpose

`lib/devices.tsv` says: MachXO2/3 check but no formal check and no independent timer; Nexus no check. New scripts exist (`check_nexus.sh`, `equiv_nexus.sh`, `formal_machxo.sh`, `tools/machxo_time.py`, `tests/parts`, LM4K patches, `machxo2-small-dies`), and raw logs are in `results/`, but no result file was finished when this was written: no `machxo-coverage.md`, `nexus-coverage.md` or parts or ECP5 coverage report. Some of the raw logs show runs in a broken state (`results/machxo_formal.txt`: `repeated run gave a different configuration` on every design, with a missing work file). So the table was not changed, and neither were `docs/families.md` and `docs/checks.md`. **They will be out of date as soon as those streams report.**

The switch is the table alone, and it works. On a temporary table (`FPGAFLOW_TABLE`), never the repo's, `tests/smoke/run.sh` on a small counter:

| Temporary change | Result | Planted LUT |
|---|---|---|
| LIFCL-40 check on | `check: PASS` 100 % known, exit 3 because no formal check | Check FAIL at cycle 12 |
| LCMXO2-1200 formal on | `check: PASS`, `formal: PASS` 40 proven, exit 0 | Check FAIL at cycle 13; formal 38 of 40 unproven |

That tests `fpgaflow`'s plumbing to those scripts on one small design, not the scripts' coverage.

**Update 2 Nov, after the coverage streams:** `lib/devices.tsv` now has check, formal and timer on every MachXO2/3/3D die and the three Nexus parts, and LM1K/2K/4K, LP640, HX640, LCMXO2-256/640 are no longer blocked (45 checked, 22 blocked). `scripts/formal_nexus.sh` is the Nexus formal wrapper; a refused proof (`EQUIV FAIL: refused`) is reported as not proven, exit 3. LM parts report timing as not run: there is no valid timing data. Fixed on the way: the Nexus timer needed `--pdc` and `--package` and names its figure `mhz`. `tests/run_all.sh quick`: all pass, the smoke tests now run Nexus formal and timer end to end; built through `fpgaflow` with check and formal passing: LM4K, LP640, LCMXO2-256.

## Decisions taken (owner away)

| Decision | Why |
|---|---|
| Default build runs check and formal. `--no-check`, `--no-formal` end in exit 3 and say so | An unchecked build must not look like a checked one |
| A refused check (not modelled, tristate) or a crash is exit 3 | Neither a pass nor a fault in the bitstream |
| No clock frequency given: no timing verdict | Nothing to compare with |
| Dropped constraints do not change the exit status unless `--strict-constraints`, but are always listed | A wrong default would stop most designs that carry IO settings for another family |
| UL1K patches and two series Yosys files copied into the repo (byte-identical) | The tool must be buildable from this repo alone. Owner's earlier ruling: the UL1K series may go public |
| iCE40 hard IP designs use `tests/hardip/equiv.sh` through `EQUIV_SH` | `scripts/equiv.sh` has no stand-ins for them |
| All iCEcube2 outputs ignored, reference numbers included (owner, 2026-11-15) | The speed comparison is internal; `results/ice40-flow.md` gives the open flow's own figures |

## Open-source readiness: nothing staged, committed, pushed or published

What git would add, from `git add -n` through `scripts/privacy_scan.sh -v`:

| Directory | Files | MB |
|---|---|---|
| `designs` | 2780 | 3.60 |
| `results` | 102 | 0.52 |
| `patches` | 41 | 0.41 |
| `scripts` | 59 | 0.37 |
| `tests` | 162 | 0.31 |
| `tools` | 15 | 0.27 |
| `lib` | 30 | 0.21 |
| `bin` | 1 | 0.06 |
| `docs` | 5 | 0.02 |
| `dashboard`, `README.md`, `LICENSE`, `.gitignore`, `.gitattributes` | 5 | 0.01 |
| **Total** | **3200** | **5.78** |

Largest: `patches/ul1k/icestorm-ul1k.patch` 137686 bytes, then `picorv32.v` 97706 bytes, in several designs. Figures from 02:06 on 2 Nov; other streams are still adding files.

**Scan result:** during the streams it found a local path twice in live work, last in `results/machxo_cells_mutants.txt` (a shell error in a raw MachXO log, since scrubbed by that stream). The scan must be run again after the last stream ends.

Before this work the list was 1769 files, 20.27 MB (19.38 MB in `designs`); the count has since grown with other streams' designs. No binary files were in the list at the last check. 277 or more bitstreams are held back by `.gitignore`. The scan finds no private word, no user path, no email other than upstream headers; the private words live in `scripts/privacy_patterns.local`, which is ignored and must stay out.

Changed outside my own files, one line each, to remove private text: three `designs/hip_*/iceref/ERROR.txt`. (`REPORT.md` and `vox-fir.md` are internal since 2026-11-15.)

Licences: `LICENSE` states the rest is ISC, and records picorv32, VoxLink (MIT), `icebox_vlog`, Yosys-derived models, the patches. Trellis is ISC with a few MIT files, Oxide ISC, their databases CC0; not vendored here. Licence texts of Lattice products were not read, by rule.

### Still private, or not decided

| Item | State | Who decides |
|---|---|---|
| `results/*.md` | Working notes: "the owner", "Needed from the owner", the remote session and FlexNet remarks, `/root/...` paths. Not secret, but not written for the public | Owner: publish, edit or keep back |
| `tests/hardip/cells_extra.v`, `lib/synplify_cells.v` | Ports found by building with iCEcube2, vendor cell names. Interface facts only, but not decided | Owner |
| `patches/ul1k/icestorm-ul1k.patch` | Carries UL1K timing data. Earlier ruling allows the series to go public; flagged because it is the largest file and the one most exposed | Owner |
| `icetime.txt`, `times.txt` under `designs/*/ice`, `iceref` | Numbers from a vendor flow; ignored since 2026-11-15 (comparison internal) | Decided |
| `C:/lscc` in `ice_build.sh` | Vendor default install path; kept, exempted in the scan | Decided |
| `/root/...` in `ab.sh`, `suite.sh`, `refresh_formal.sh`, `run_machxo.sh`, `escapes_machxo.sh`, `run_mutants_machxo.sh`, `run_nexus.sh`, `check_nexus.sh`, `mutate_nexus.py`, `tests/*` | Not private, not portable. Most overridable through `WORK`, `W`, `TRELLIS`; several hard-coded | Clean-up before publishing |
| Hard IP reference comparison, `suite.sh` on `ice/bitmap.bin` | Need local bitstreams. In a clean clone hard IP tests show no reference; `suite.sh` uses the cached `icetime.txt` | Accept |
| New `ERROR.txt` from reference scripts | `tests/hardip/ice_ref.sh`, `tests/parts/ice_ref.sh` use `sed "s\|$W\|.\|g"`, which misses Windows paths, so they can bring a path back. Fix: also replace the Windows form. The scan catches it if not | Their owner |
| `results/*.txt` raw logs | 102 files in `results`, many raw. Machine output, with paths from shell errors | Owner: publish or leave out |
| Exec bit | Git on Windows stores new scripts as 100644. `git update-index --chmod=+x` at commit time | At commit |

## Not verified

- **Real install.** `install_deps.sh` only ran with `--dry-run`. All patches were applied to the pinned commits in an archive check (`icestorm` ee340bb, nextpnr 9691ce8c, Yosys 0.70 28ba3cb9): the same check on 2 Nov, in the order `install_deps.sh` uses: IceStorm 1, nextpnr-ice40 19, nextpnr-ecp5 5, nextpnr-machxo2 8, nextpnr-nexus 3, Yosys 1, all apply. Applying is not building.
- **`fpgaflow program`** prints commands; none has been run. No hardware action was taken.
- **Full test mode** not run, by instruction. **`tests/nextpnr/run.sh`** not run; it also needs the experiment build `nextpnr-ice40.exp15`, which cannot be rebuilt from the patches.
- **ECP5 parts other than LFE5U-25F** are `same` in the table: same flow, not run. `tests/parts`, `tests/ecp5_cover` and the MachXO and Nexus coverage work were still running when this was written; see the section on the table.
- **Timing figures:** no silicon comparison on any family; on MachXO and Nexus not even a second tool.
- **Not supported, and refused or failing loudly:** SystemVerilog, VHDL, file names with spaces. `--auto-pins` not on iCE40. A multi-clock verdict uses nextpnr's per-clock figure. Checking a bare `--bitstream` on ECP5 needs the config file beside it.

## Blocked

28 rows in `lib/devices.tsv`, each with its reason, all refused with exit 2:

| Blocked on | Devices |
|---|---|
| No open database or nextpnr device; would need new fuzzing with a vendor tool: owner's permission and licence question | iCE40 LM1K/2K/4K, LP640, iCE65, LCMXO2-256/640, MachXO, LFD2NX-17, CertusPro-NX, MachXO5-NX, MachXO4, XP2, ECP2, CrossLink, CrossLinkPlus |
| No open database; vendor tool is paid | Certus-N2, Avant, ECP3 |
| No open database and no open flow | Mach-NX, XP, ECP/EC, SC, ispMACH 4000, Platform Manager |

## For the coordinator

- README: point to `bin/fpgaflow` and `docs/`.
- `lib/devices.tsv` was generated by a script in my scratch directory, which is not in the repo. Edit the table directly from here on; `tests/fpgaflow/test_table.sh` checks it.
- Run `scripts/privacy_scan.sh` after the last stream ends. Raw logs in `results/` take paths from shell errors, because scripts are started by full path. `results/*.txt` may better stay out of what is published.
