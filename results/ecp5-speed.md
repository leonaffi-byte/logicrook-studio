# ECP5 speed: patched nextpnr against stock

**Outcome.** Four options in a patched nextpnr-ecp5 beat stock on all 7 `designs/*_ecp5`, on both seed sets, under all three timing models:

| geometric mean, final / stock, best of 16 | seeds 1-16 | seeds 17-32 |
|---|---|---|
| nextpnr's own estimate | 1.092 (min 1.033) | 1.107 (min 1.021) |
| `tools/ecp5_time.py --f5-fix` | 1.081 (min 1.019) | 1.108 (min 1.021) |
| `tools/ecp5_time.py --model db` | 1.079 (min 1.017) | 1.102 (min 1.021) |

So about +8 to +11 %. All of these are timing models on bitstreams. Nothing here was measured on a board, and no model has been compared with a vendor timer or hardware.

All 28 kept bitstreams (14 final, 14 stock) pass `scripts/check.sh`. Formal passes on 11 of the 14 final ones. `rv1_ecp5` seeds 17-32 and both `multi_rv2_ecp5` were not run (see Not verified).

Final flow, which needs the patched binary:

```
NEXTPNR_ECP5=/opt/par/ecp5-speed/nextpnr-ecp5 \
PORTFOLIO="yosys:yosys::--placer-refine-temp=1e-3,--ff-ofx,--wide-lut-selects,--router1-crit-rounds=8:16" scripts/build.sh <design> <out>
```

The cost is run time: nextpnr takes about 2.3 to 5 times as long per seed (for example `rv1_ecp5` 111 s against 36 s, `multi_rv2_ecp5` 220 s against 67 s; busy host, rough numbers).

## Kept bitstreams

Best seed of 16 by nextpnr's estimate, rebuilt through `scripts/build.sh`. In all 28 rows the rebuild reproduced the sweep's fmax and `--model nextpnr` agreed with nextpnr. MHz, final / stock.

Seeds 1-16:

| design | seed | nextpnr | ratio | `--f5-fix` | ratio | `--model db` | ratio |
|---|---|---|---|---|---|---|---|
| acc8_ecp5 | 14 / 3 | 183.99 / 177.53 | 1.036 | 181.88 / 173.13 | 1.051 | 191.71 / 182.76 | 1.049 |
| crc8_ecp5 | 3 / 1 | 250.69 / 220.26 | 1.138 | 231.11 / 207.25 | 1.115 | 245.46 / 220.42 | 1.114 |
| uart_ecp5 | 4 / 9 | 119.90 / 102.25 | 1.173 | 119.46 / 102.25 | 1.168 | 121.92 / 104.74 | 1.164 |
| fir_ecp5 | 7 / 5 | 132.38 / 128.14 | 1.033 | 130.29 / 127.89 | 1.019 | 135.04 / 132.79 | 1.017 |
| rv32i_ecp5 | 2 / 10 | 99.78 / 87.71 | 1.138 | 97.06 / 87.71 | 1.107 | 100.14 / 90.87 | 1.102 |
| rv1_ecp5 | 3 / 15 | 99.03 / 91.95 | 1.077 | 93.62 / 90.63 | 1.033 | 98.32 / 93.36 | 1.053 |
| multi_rv2_ecp5 | 2 / 10 | 96.81 / 91.79 | 1.055 | 96.05 / 88.67 | 1.083 | 99.17 / 93.44 | 1.061 |

Seeds 17-32:

| design | seed | nextpnr | ratio | `--f5-fix` | ratio | `--model db` | ratio |
|---|---|---|---|---|---|---|---|
| acc8_ecp5 | 20 / 28 | 184.26 / 176.37 | 1.045 | 179.66 / 171.41 | 1.048 | 189.77 / 180.81 | 1.050 |
| crc8_ecp5 | 27 / 27 | 248.82 / 208.94 | 1.191 | 231.75 / 208.94 | 1.109 | 246.39 / 222.13 | 1.109 |
| uart_ecp5 | 24 / 30 | 120.35 / 102.69 | 1.172 | 120.35 / 102.69 | 1.172 | 122.52 / 105.24 | 1.164 |
| fir_ecp5 | 19 / 22 | 131.54 / 128.88 | 1.021 | 131.54 / 128.88 | 1.021 | 136.39 / 133.55 | 1.021 |
| rv32i_ecp5 | 29 / 27 | 99.08 / 86.15 | 1.150 | 97.89 / 82.26 | 1.190 | 100.79 / 85.03 | 1.185 |
| rv1_ecp5 | 31 / 21 | 99.96 / 87.53 | 1.142 | 98.79 / 83.28 | 1.186 | 101.81 / 87.99 | 1.157 |
| multi_rv2_ecp5 | 22 / 26 | 93.09 / 89.58 | 1.039 | 93.09 / 89.21 | 1.043 | 95.77 / 91.92 | 1.042 |

## The F5 wire

nextpnr gives zero delay to the plain output wire of LUT 5 (`results/ecp5-timer.md`). Re-timing with it corrected changes the overall gain little: 1.092 to 1.081 on seeds 1-16, 1.107 to 1.108 on seeds 17-32.

Both flows lose fmax on it, and neither loses consistently more:

| loss from nextpnr's estimate to `--f5-fix` | final, seeds 1-16 / 17-32 | stock, seeds 1-16 / 17-32 |
|---|---|---|
| crc8_ecp5 | 7.8 % / 6.9 % | 5.9 % / 0 |
| rv1_ecp5 | 5.5 % / 1.2 % | 1.4 % / 4.9 % |
| rv32i_ecp5 | 2.7 % / 1.2 % | 0 / 4.5 % |
| acc8_ecp5 | 1.1 % / 2.5 % | 2.5 % / 2.8 % |
| multi_rv2_ecp5 | 0.8 % / 0 | 3.4 % / 0.4 % |

crc8 is the one design where the final flow looks more exposed in both sets; its gain drops from 1.138 and 1.191 to about 1.11 under the correction. `rv1_ecp5` seeds 1-16 is the lowest result, at 1.033.

Limits of this:

- It re-times routed bitstreams. Seeds were picked with the free wire in place, and the placer and router saw it as free. What the flow gains on a corrected chipdb is **not measured**.
- A corrected binary was built. On one run (crc8, seed 3, final options) nextpnr's estimate and `--f5-fix` agree exactly at 233.64 MHz, and `check.sh` passes. That is a check of the fix, not an A/B. The A/B was stopped when the owner asked to finish: it had reached only stock runs on the small designs plus 3 final runs, so those numbers are not used here. The binary is deleted, and the fix is `patches/nextpnr-ecp5/optional-f5-wire-delay.diff`.
- `--model db` has only been hand-checked on `tiny` (`results/ecp5-timer.md`).

## What each change does

Per patch with its A/B: `patches/nextpnr-ecp5/README.md`. Results by nextpnr's estimate, best of 16, seeds 1-16 | 17-32, worst design in brackets:

| change | gain |
|---|---|
| `--ff-ofx` | 1.022 (1.000) \| 1.040 (1.000) |
| `--wide-lut-selects` | 1.014 (0.983) \| 1.038 (1.005) |
| `--placer-refine-temp 1e-3` | 1.025 (0.941) \| 1.042 (0.988) |
| `--router1-crit-rounds 8` | 1.006 (1.000) \| 1.016 (1.000) |
| first three together | 1.068 (1.017) \| 1.092 (1.017) |
| all four (final) | 1.092 (1.033) \| 1.107 (1.021) |
| final, best of 4 | 1.101 (1.015) \| 1.114 (1.043) |

Single options lose on some designs; only the combination meets the adoption rule. Patch 0005 (flat router tables) changes no result: router about 14 % faster, about 9 % overall on `rv1_ecp5`, +55 MB (busy host).

Not adopted: router2 (about 0.91), `sa` placer (10 times slower, min 0.935), static placer, `--placer-heap-critexp` (hard-coded in `ecp5/arch.cc`), `tmgripup`, a raised `--freq`, HeAP tuning, carry fast input (1.002 and 1.005), fitted `predictDelay`, IO net weight, router priority by criticality, an NDEBUG build. Yosys variants: `-retime` 0.966 (min 0.73), `nowidelut` 1.016 | 1.037 (min 0.958); `abc2`, `dff`, `nolutram` and `y070` were within noise.

## Formal check

The first runs of the final flow failed formal on all 5 designs tried, while `check.sh` passed: 95 of 1072 unproven on crc8. It was the check's pairing and not a wrong design. `--wide-lut-selects` changes the functions of nets inside a LUT5-7 tree but kept their names, and `scripts/equiv_ecp5.py` pairs nets by name.

Patch 0002 now renames those nets (`$wide_lut`), at the very end, after the bitstream is written. With the fix, the rebuilt bitstreams are byte-identical to the kept ones for all 6 designs rebuilt, and formal passes on them. So the fix changes no number above. An earlier version renaming during packing also passed formal, but moved results (crc8 seed 3: 250.69 to 246.37 MHz).

Passing, final flow: crc8, acc8, uart, fir, rv32i on both seed sets, and rv1 on seeds 1-16 (4412 proven).

`kept/results.tsv` still says `EQUIV FAIL` for the 5 set 1 rows: those were run before the fix. `kept/formal.tsv` holds their passing re-runs.

## Not verified

- **Formal not run**, for lack of RAM (Windows free memory was 0.2 to 2 GB): final `rv1_ecp5` seeds 17-32 and final `multi_rv2_ecp5` on both seed sets. `multi_rv2_ecp5` needs about 6.6 GB and 51 minutes (ecp5-verify's stock run). These 3 pass `check.sh` only.
- Stock kept bitstreams: `check.sh` only. No formal here.
- The final `multi_rv2_ecp5` seeds 1-16 bitstream was not rebuilt with the final binary. Its siblings came out byte-identical, so it is inferred to be the same.
- `-nobram`: see below. No bitstream from it has been through `check.sh` or formal.
- No board, by the brief.

## Dropped when the owner asked to finish

- A/B on a corrected F5 chipdb (above).
- Final options on `-nobram` netlists (8 runs only, unused).
- `check.sh` and formal on `-nobram` bitstreams, and the `DEFAULT_PF` decision that depended on them.

Stopped earlier and not restarted: an SA-weight A/B and a routing analysis, both killed by the memory reaper; no result used.

## `-nobram` lead, not adopted

Stock nextpnr with `SYNTH_EXTRA=-nobram`, nextpnr's estimate, best of 16: 1.091 (min 1.000) | 1.113 (min 1.000); best of 4: 1.093 | 1.112. uart +35 %, rv32i +22 %; designs without memories give the same netlist. Half stock and half `-nobram` loses seeds on those designs: best of 4, 1.085 (min 0.973) | 1.095 (min 0.983).

It costs area (uart 498 to 1812 LUT4 plus 256 DPR, `multi_rv2_ecp5` 6152 to 6965 LUT4), a design with large memories may not fit, and it has not been checked. `DEFAULT_PF` in `scripts/build.sh` is therefore unchanged.

## Further levers, not built

EBR clock-to-output is 5.6 to 5.8 ns and `MULT18X18D` combinational 3.9 ns, the limit on several critical paths. Output registers on them would help (`OUTREG` about 0.96 ns), most of all on fir. The check does not model multiplier registers, so this needs work in `lib/ecp5/` and `check.sh`, which are not this stream's.

## Incidents

- My tar copy of the original nextpnr tree kept a worktree `.git` link, so `git add -A` in two of my scripts staged into the original's index. The coordinator reset it; no files changed. My tree now has its own repository, and the patch generator asserts that.
- C: filled up about 03:20 and stopped WSL. Interrupted runs were invalidated and re-run.
- Memory reaper: see Dropped. I also stopped my own kept and A/B jobs several times to stay within the job limit, and re-ran the affected designs. One such stop killed the stock set 1 job; it was restarted and all rows are complete.
- Build times throughout are from a busy host.

## Files

- `patches/nextpnr-ecp5/`: series 0001 to 0005 on upstream 9691ce8c, `README.md`, `optional-f5-wire-delay.diff` (outside the series).
- `/opt/par/ecp5-speed/nextpnr-ecp5`: the binary from the series. Not a default; select with `NEXTPNR_ECP5`.
- `/root/par/ecp5-speed/kept/`: the 28 bitstreams and configs; `results.tsv`, `f5.tsv`, `formal.tsv`.
- `/root/par/ecp5-speed/runs/*/res.txt`: all sweep numbers. Netlists, the build directory and work files are deleted; `/root/par/ecp5-speed` is 73 MB.
