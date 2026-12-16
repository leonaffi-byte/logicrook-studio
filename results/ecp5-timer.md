# ECP5 static timer: `tools/ecp5_time.py` (stream ecp5-timer, 2026-11-01)

The counterpart of icetime for ECP5. It takes a routed `.bit` (plus its text `.config` when EBR or MULT18 are used) and reports fmax per clock, the
worst path split into clk-to-q / LUT and mux / carry / routing / setup, and the max delay of every other launch -> capture pair. `-v` lists every pip,
`--dump` writes the worst path to every endpoint, `--mhz` prints only the lowest fmax. Runs under WSL with pytrellis, speed grade 6 by default.

## Outcome

On all 7 ECP5 designs the timer's fmax equals nextpnr's to 0.01 MHz, and all 12 559 endpoint arrival times equal nextpnr's to the picosecond.
**That agreement shows the graph walk and bel arcs are right. It does not show the delays are right**: the default model copies nextpnr's chipdb
conventions and uses the same database. Writing the timer also found two nextpnr errors (below). One of them makes nextpnr's reported fmax optimistic by
up to 5.9 % on these designs, according to the database's own numbers.

## Results (default flow, kept seed of 4; default `--model nextpnr`)

| design | timer MHz | nextpnr MHz | diff | critical path ns: logic + routing, timer = nextpnr | endpoints compared, differing | async -> clk, clk -> async ns (both) | starts at, carry on path |
|---|---|---|---|---|---|---|---|
| acc8_ecp5 | 177.53 | 177.53 | 0.00 % | 5.633: 2.15 + 3.48 | 408, 0 | 8.33, 3.82 | FF, carry 0.99 |
| crc8_ecp5 | 220.26 | 220.26 | 0.00 % | 4.540: 1.42 + 3.12 | 623, 0 | 7.46, 4.39 | FF |
| uart_ecp5 | 101.87 | 101.87 | 0.00 % | 9.816: 6.95 + 2.87 | 1010, 0 | 5.07, 4.74 | EBR clk-to-out 5.83 |
| fir_ecp5 | 126.37 | 126.37 | 0.00 % | 7.913: 4.45 + 3.46 | 879, 0 | 7.03, 3.49 | FF, then MULT18 A -> P 3.93 |
| rv32i_ecp5 | 85.56 | 85.56 | 0.00 % | 11.688: 7.29 + 4.40 | 1423, 0 | 7.45, 2.32 | EBR 5.61 |
| rv1_ecp5 | 88.36 | 88.36 | 0.00 % | 11.317: 4.43 + 6.89 | 2742, 0 | 7.72, 2.51 | FF, carry 2.77 |
| multi_rv2_ecp5 | 89.58 | 89.58 | 0.00 % | 11.163: 7.30 + 3.87 | 5474, 0 | 10.42, 3.09 | EBR 5.61 |

- No disagreement above 2 % on these designs, so none needed explaining. nextpnr's "logic" includes clk-to-q, carry and setup.
- Routing per net along each critical path is also the same.
- "Endpoints compared" is every endpoint with a timed arrival, from nextpnr's `--report --detailed-timing-report`, mapped to bel pins through `--write`. None
  exists on only one side. This covers the non-critical paths too.
- The check can fail: with one deliberate change (`--f5-fix`) it flags 63 to 775 endpoints per design, up to 1032 ps.
- Flip-flops found in the bitstream equal those in the config on all 7 (288, 400, 500, 523, 453, 1062, 2124).
- The builds were made before the HOLD and were not rebuilt. After it, `nextpnr_ref.sh` re-ran each kept seed and got a byte-identical config and `.bit`. All
  numbers above come from the post-HOLD run (VALIDATE rc=0).

### What the timer covers, and which test exercised it

| item | exercised by |
|---|---|
| LUT, CCU2 with FCI/FCO, PFUMX, L6MUX21, FF clk-to-q and setup, FF data through M | the 7 designs |
| distributed RAM (DPRAM + RAMW) | rv32i, rv1, multi_rv2 |
| EBR, no output register | uart, rv32i, rv1, multi_rv2 |
| MULT18, combinational | fir |
| two clocks, cross-domain paths, falling edge (half period), EBR OUTREG, PDPW16KD, MULT18 with all / input / output registers | only `mixed.v`: 61 endpoints, 0 differ, both fmax equal |
| pips needing a fanout adder or a default | all: on multi_rv2 29 495 with adder, 63 258 class without adder, 1258 default (50 ps), 6227 zero, 6577 ideal |

The clock network is **ideal**: clock pins arrive at 0, and everything behind a DCCA / DCS has zero delay, also a promoted reset or enable. nextpnr does the same for
global nets. A clock not on a global buffer gets a warning (next section).

## Disagreements found, each traced to the path

1. **`l16` test, timer 97.30 vs nextpnr 136.22 MHz (-28.6 %): a bug in my comparison script, not a timing difference.** nextpnr prints its final fmax as `Warning:` when
   it misses the target, and `compare.py` read only `Info:` lines, so it took the pre-routing value. Fixed; `l16` now reads 97.30 = 97.30. My first guess (clock skew) was
   wrong: the log shows a promoted clock and no skew line.
2. **Clocks on fabric routing (`--no-promote-globals` on `mixed.v`): timer 152.09 vs nextpnr 155.52 MHz (-2.21 %).** This is the ideal-clock assumption. nextpnr's path
   has `clk-skew -0.14`, and 6.575 - 0.145 = 6.430 ns = 155.52 MHz. 58 of 61 endpoint arrivals differ, because nextpnr adds the clock's routing to launch times (up to
   3.5 ns). None of the 7 designs is affected: all use one global clock, and the timer gave no warnings. Very small designs can hit this without the option: `tiny` (3 flip-flops)
   was not promoted.
3. **Same run, one endpoint with an extra launch: nextpnr's error.** nextpnr reports a clk2 -> clk1 path out of multiplier `mall`, which the RTL clocks from clk1. When two clocks
   share a DSP block, `remap_dsp_blocks` moves it to `CLK1` and sets `REG_*_CLK = CLK1` (confirmed in the routed netlist), but `getPortClockingInfo` hard-codes `CLK0`, which is
   clk2 there. The timer uses the clock the registers name. It did not change fmax in this run. It would matter on multi-clock designs with registered multipliers.

## Finding for nextpnr: the F5 wire has zero delay

`ecp5/trellis_import.py` gives zero delay to any pip with `"F5" in wire_from`. That was presumably meant for the wide-mux wires `F5A_SLICE` to `F5D_SLICE` (intent inferred), but it
also matches `F5`, the plain output wire of LUT 5 (SLICEC.F1). So every first pip out of that LUT costs 0 in nextpnr, where the database gives e.g. `f_to_span1vn_n1` 255 ps,
`f_to_a` 543 ps.

- Evidence it is in the binary: the 0 ps endpoint match above holds only with the quirk copied. Correcting it alone moves 63 to 775 endpoints per design.

| design | nextpnr model | `--f5-fix` only | change | `--model db` | change |
|---|---|---|---|---|---|
| acc8_ecp5 | 177.53 | 173.13 | -2.48 % | 182.76 | +2.95 % |
| crc8_ecp5 | 220.26 | 207.25 | -5.91 % | 220.42 | +0.07 % |
| uart_ecp5 | 101.87 | 101.87 | 0 | 104.41 | +2.49 % |
| fir_ecp5 | 126.37 | 126.37 | 0 | 131.16 | +3.79 % |
| rv32i_ecp5 | 85.56 | 83.58 | -2.31 % | 86.84 | +1.50 % |
| rv1_ecp5 | 88.36 | 88.36 | 0 | 92.49 | +4.67 % |
| multi_rv2_ecp5 | 89.58 | 89.58 | 0 | 92.27 | +3.00 % |

- `--f5-fix` re-times the same routed bitstreams. Placement and routing also see the free wire and may favour it. A fixed chipdb was **not** built or tried, so what a fix does to
  real fmax is unknown. This is relevant to the ecp5-speed stream.
- `--model db` has no 1.1 pip margin and no truncation, and corrects F5. It is not more trustworthy as a measure of the silicon: nothing here compares it to a vendor timer or hardware.
  - Same start and endpoint, only routing scaled: uart 2.868 -> 2.629 ns, fir 3.461 -> 3.175, multi_rv2 3.867 -> 3.542 (about 1.09x, the margin).
  - Path moves: acc8 (same endpoint, new start), rv32i and rv1 (new endpoint; rv1's critical path changes from FF and carry to EBR). crc8 has almost no net change: 4.540 -> 4.537 ns on a different path.
- Also db-only: CCU2 A0 -> F1 uses the database's 714 ps, where nextpnr's half-slice split gives 850 ps; WCK -> F of distributed RAM (929 ps), an arc nextpnr lacks; SIGNED -> P.
  Beyond `tiny`, the db model was not checked against any reference.

## What is really independent

| part | independent of nextpnr? |
|---|---|
| timing graph, longest-path walk, bel arcs, fanout count, clock domains | **Yes**: own code, reading routes back from the bitstream (Trellis decode + `ecp_vlog.gen_config_graph`) |
| slices, routing, flip-flops, LUTs | **Yes**: from the `.bit` |
| EBR and MULT18 settings | **No**: from nextpnr's text `.config`, because Trellis cannot decode them from a `.bit`. `check.sh` and `nextpnr_ref.sh` prove the config packs to the `.bit`; **the timer itself does not check this** |
| delay numbers | **No**: the same Trellis database. **A wrong database number would fool both** |
| pip class names | **No**: `timing/util/pip_classes.py`, which nextpnr's importer also uses |
| default model's conventions (1.1 margin, truncation, 50 ps default, F5 quirk, half-slice carry) | **No**: copied from nextpnr's source on purpose, so an error there fools both. It did: the F5 quirk |

There is no reference outside this database. No vendor timer and no hardware was used.

## Tests: `tests/ecp5_time/`

- `run.sh` (ALL PASS, post-HOLD):
  - `tiny.config`, a checked-in routed design, checked by hand from the database: 1571 ps = 636.54 MHz, and 1521.2 ps in the db model (arc-by-arc sums in the file header). Also capture on the falling edge: 318.27 MHz, posedge -> negedge.
  - Carry chains 8 / 32 / 64 bits: 992 / 1773 / 3051 ps of carry on the path, about 71 ps per slice (65 and 74 measured, tolerance 12 and 6 ps per slice, because the path need not use the whole chain); fmax 362.19 / 284.82 / 209.03 MHz, equal to nextpnr.
  - LUT chains 2 / 8 / 16: exactly K x 236 ps of LUT delay; paths 2021 / 5520 / 10278 ps; fmax 494.80 / 181.16 / 97.30 MHz, equal to nextpnr. Total path length is not exactly proportional, because routing varies per placement: 8x the LUTs gives 5.1x the path.
  - A design with no clock gives `NA`.
- `mixed.sh` (ALL PASS, run on its own, twice): `mixed.v` as above, `--mhz`, refusal without `--config`, fabric clock warning.
- `validate.sh <builds dir>`: the 7-design comparison, using `nextpnr_ref.sh`, `compare.py`, `endpoints.py`.

## Runtime and memory

Measured on a busy host, 4 timers at a time, so times are upper-range only.

| design | time | peak |
|---|---|---|
| crc8, uart, fir, acc8 | 49-54 s | 1.19-1.24 GB |
| rv32i | 66 s | 1.28 GB |
| rv1 | 111 s | 1.38 GB |
| multi_rv2 | 162 s | 1.61 GB |

Pytrellis' routing graph takes about 20-30 s and 1.1 GB on every design. `ecp_vlog.gen_config_graph` takes 13-131 s and grows with design size. The timing itself takes 1-9 s.

## Wiring it in (not done, and neither option was run)

**Recommended, kept seed only.** In `scripts/build.sh`, after the `"$ECPPACK" "$O/design.config" "$O/design.bit"` line:

	python3 "$ROOT/tools/ecp5_time.py" --mhz --config "$O/design.config" "$O/design.bit" 2> "$O/timer.err" > "$O/timer.txt"

Keep nextpnr's per-seed number in the icetime column for choosing the seed, and report `timer.txt` as the independent figure. Default-model values were equal on all 7 kept seeds, so a per-seed
run would add little (other seeds were not compared) and cost 50-160 s and up to 1.6 GB per seed.

**Literally as asked, per seed in `scripts/pnr.sh`.** In the ECP5 branch, replace the `grep "Max frequency for clock" ... > s$s.it` command with:

	"$ECPPACK" s$s.config s$s.bit 2> /dev/null && python3 "$ROOT/tools/ecp5_time.py" --mhz --config s$s.config s$s.bit 2> s$s.it.err > s$s.it; rm -f s$s.bit ) &

and update the two comments saying there is no independent ECP5 timer. Notes:

- 4 seeds in parallel need up to 6.4 GB, which is over a stream's 4 GB budget and unwise at the current free memory.
- `--mhz` prints the lowest fmax over all clocks, where today's `tail -1` takes whichever clock is listed last.
- `NA` (no clock) already works with the `icetime=NA` handling. On a timer failure `s$s.it` is empty, which also becomes NA, so a failure shows only in `s$s.it.err`.
- Set `ulimit -c 0` in scripts that run `ecppack`.

Either way the column stops being nextpnr's own report but carries the same number. To reflect the database rather than nextpnr's conventions, add `--model db`, but then the column is no longer comparable with earlier results.

## Not verified

- **Setup times per endpoint:** nextpnr's detailed report gives arrivals only, so setup is compared only where it enters a worst path or max delay. Most EBR and MULT18 setup values were only looked up from the database, not cross-checked.
- **Hold:** not analysed at all.
- **Not exercised by any test:** PLL-driven clocks, DCS, MULT18 with one input register or pipeline registers (`REG_PIPELINE_CLK` is ignored, as in nextpnr), combinational loops, ALU54 refusal, IOLOGIC / DCU / DQS warnings. These blocks are not timed.
- **Other devices and speed grades:** only LFE5U-25F, CABGA256, speed 6. `--speed` exists but was not run on 7, 8 or 8_5G. Rise and fall delays are identical at speed 6; other grades were not checked.
- **A wrong `.config`:** gives wrong EBR / MULT18 numbers silently unless a bel is missing from it.
- **Pair lines with two clocks:** `compare.py` can only compare the largest value of each kind of pair, because clock names differ between the tools. Those lines are not a pass/fail check. Per-endpoint arrivals cover this case instead (but note each endpoint's launch values are compared as a set, without clock labels).
- **Script versions:**
  - `validate.log` and the `run.sh` results predate the last `compare.py` edits (all-clocks fmax, `clk-skew` parsing, a label). `mixed.sh` ran with the final `compare.py`.
  - `run.sh` was not re-run as a whole after it gained the call to `mixed.sh`; the two parts passed separately.
  - The timer's only later edit is one comment.
  - `run.sh` starts up to 6 timers at once (about 7 GB), so avoid running it at current free memory.

## Files

Added: `tools/ecp5_time.py`, `tests/ecp5_time/` (`run.sh`, `mixed.sh`, `validate.sh`, `nextpnr_ref.sh`, `compare.py`, `endpoints.py`, `tiny.v`, `tiny.config`, `carrychain.v`, `lutchain.v`, `mixed.v`), `results/ecp5-timer.md`.
No shared script changed. Under `/root/par/ecp5-timer/` (12 MB, reduced from 132 MB) only the logs, text reports, `.bit` and `.config` remain. The synthesis and seed directories are deleted,
so re-running `validate.sh` needs a rebuild first.


## All dies and speed grades (stream ecp5-cover, 2 Nov 2026)

**Result:** `--speed` now runs on every die and grade the open tools know. In 54 of 54 rows the timer matched nextpnr's report on the same bitstream: fmax, the split of the worst path, and every endpoint arrival (`compare.py` and `endpoints.py` both clean).

| dies | designs | grades |
|---|---|---|
| 12k, 25k, 45k, 85k | crc8, fir, rv32i | 6, 7, 8 |
| um-25k, um-45k, um-85k | crc8 | 6, 7, 8 |
| um5g-25k, um5g-45k, um5g-85k | crc8, fir, rv32i | 8 (nextpnr's 8_5G models) |

All rows use CABGA381, stock `nextpnr-ecp5`, seed 1, and run through `tests/ecp5_cover/devices.py <dir> timer`. The per-row table is in `results/ecp5-coverage.md`.

This replaces "Other devices and speed grades: only LFE5U-25F ... speed 6" under Not verified, for fmax, worst path and arrivals. The caveat at the top still holds: agreement on every chipdb shows the graph walk and bel arcs match nextpnr's. **It does not show that the delays are right.** 12k, 25k and um-25k give identical numbers, as do 45k and um-45k, and 85k and um-85k. They share one fabric in the database, so those rows are not independent.
