# Part matrix tests

Every iCE40 device and package IceStorm, nextpnr or the part list know, built through the flow with all pins used. Results: `results/ice40-parts.md`.

The part list and the tables IceStorm does not have come from Project Combine's database (0BSD, commit in the header of `lib/ice40/extra_packages.txt`): `extra_pins.py` compares the two, and writes
that file (pin tables, and IE/REN entries for their pads that IceStorm's `.ieren` lacks). nextpnr reads it through `patches/nextpnr/0021` and `0023`, `tools/icebox_vlog.py` and `ipcmp_x.py` directly.
`scripts/env.sh` (`part_tools`) picks the nextpnr with these patches for such a package or for LM4K, with a warning in the outputs.

- `gen_parts.py`: writes `designs/part_<part>_<package>_<a|b|c>/` from the pin tables in IceStorm's chip databases. Variants a and b use every pad, once as input and once as output, one pad as
  clock. An input has its own bit in a shift register, an output its own flip-flop, so a lost or swapped pin changes the trace. iCE5LP and UltraPlus: a and b leave out the LED pads RGB0-2
  (iCEcube2 takes them only as `SB_IO_OD`, the default nextpnr only as `SB_IO`), c has them as plain `SB_IO`, for the open flow alone. UltraLite: the LED pads are `SB_IO_OD` in a and b.
- `gen_parts.py --list`: the pairs and pin counts. `--ice`: `list_ice.txt`, the reference builds to run.
- `ice_ref.sh`, `ice_all.sh` (Git Bash, iCEcube2 licence): reference builds with `scripts/ice_build.sh`, run normally, on a copy of the design. `designs/<d>/iceref/` keeps `bitmap.bin`, or `ERROR.txt`.
- `run_one.sh`, `run.sh` (WSL): build (`scripts/build.sh`, SEEDN=2), `scripts/check.sh`, `scripts/formal.sh`, planted faults on the designs named in `faults.txt` (a LUT inverted in the bitstream: check and
  formal; two input pins and two output pins swapped in the pin table the check uses), and with a reference the IO configuration of both bitstreams compared (`ipcmp_x.py`, `tests/hardip/ipcmp.py` with the extra
  tables) and, on variants a and c and the LM designs, the check run on iCEcube2's bitstream. `run.sh` sets `CHECK_CYCLES=2000` for the pin designs (every input changes every cycle), the feature designs keep
  check.sh's 20000. A check where under 60 % of the output bits are known in RTL is reported WEAK, not pass.
- `gen_lm.py`, `ice_ref_lm.sh`: the LM4K feature designs `designs/lm_<what>_lm4k/` (frame of `tests/hardip/gen_designs.py`, pins chosen by iCEcube2), run by the same `run_one.sh`.
- `ice_probe.sh`, `probe_list.txt`: does iCEcube2 know a part and package name. Only the answer is kept.
- `report.py`: the matrix of `results/ice40-parts.md` from a results file. Its "On part list" column: the pair is in Project Combine's device table; pairs only IceStorm knows have variant a only.

What the checks cannot show. nextpnr's and icebox's pin tables come from the same file, so the check and formal cannot find a wrong entry in it: that takes the comparison with iCEcube2, which needs a
reference. The check reads no pull-ups, pin types beyond behaviour, or IE/REN: `ipcmp.py` does. Nothing here has run on a device.
