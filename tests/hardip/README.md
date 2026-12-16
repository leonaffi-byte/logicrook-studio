# Hard IP tests

Small designs, one hard IP block or feature each, built with the open flow and with iCEcube2, for every iCE40 part nextpnr has.
Results: `results/ice40-hardip.md`. Not part of the benchmark suite: their iCEcube2 references are in `designs/hip_*/iceref/`, so
`scripts/suite.sh` (which takes designs with `ice/bitmap.bin`) leaves them out of its geometric mean.

- `gen_designs.py`: writes `designs/hip_<ip>_<part>/` (Verilog, `design.cfg`). Every design has the same frame: a shift register fed from
  one pin drives all inputs of the IP, every output has its own position in a signature register that leaves on one pin. So they fit the small
  packages, and a lost or swapped port changes the trace.
- `ice_ref.sh <design>` (Git Bash, iCEcube2 licence): reference build with `scripts/ice_build.sh` on a copy of the design. iCEcube2 chooses the
  pins (`pins.pcf`, used by both flows), the design is built again with them. Kept: `iceref/bitmap.bin`, `times.txt`, or `ERROR.txt`.
- `run_one.sh <design>`, `run.sh [design ...]` (WSL): build, fmax by icetime on both bitstreams, checks. `NEXTPNR` selects the nextpnr. A reference
  built from another `hip.v` than the current one (`iceref/source.md5`) is refused, not compared. `KEEP=1` keeps the work dir of a design; `MEMGATE` waits for
  free memory before each design.
- Designs with no iCEcube2 reference: `hip_smcclk_*`, `hip_mac_*`, `hip_ram_*`, `hip_rampos_*`, `hip_warmboot2_*`, `hip_spram2_*`. The open flow is checked against the source only, and `report.py` marks them `n`.
- `hip_warmboot_*` and `hip_spram_*` fail the check on both flows because of the test design: the first's signature cannot change, the second reads unknown data in Yosys's model. Their sources stay, as their references depend on them. `hip_warmboot2_*` and `hip_spram2_*` are the same cells with a signature that works.
- A planted fault is the test of a test: a check that passes a fault tells nothing. `results/ice40-hardip.md` has the list, with the two the simulation cannot see.
- `same_default.sh [design ...]` (WSL): the designs outside these tests must get the same bitstream from a patched nextpnr as from the default one.
- `ipcmp.py`: compares the configuration both bitstreams should share: non-routing bits of the IO, IPConnect and DSP tiles (pin types,
  pull-ups, PLL, IP configuration), extra bits.
- `equiv.sh`, `equiv_bb.py`: `scripts/equiv.sh` and `equiv_bb.py` with every hard IP cell as a black box: inputs proven, outputs paired, parameters
  compared. Tristate pads the same way: output enable and data proven, the pad's value a shared input (`proc` alone folds `OE ? d : 1'bz` to `d` in the
  reference, and the output enable would not be checked).
  An `SB_IO_OD` pad: icebox knows the open-drain pads only of `ul1k`, so on other parts the decompiled pad is a plain output. `equiv.sh` takes the pads from the `SB_IO_OD`
  cells of the synthesis netlist and passes them to `tools/icebox_vlog.py` in `ICEBOX_OD_PORTS`. So that a pad is open-drain comes from the source, not from the bitstream, and is not checked.
- `cells_extra.v`: black boxes for cells Yosys's library lacks. `scripts/synth.sh` reads it when a source names one of them; `YOSYS_PRE` of the generated designs reads it too, for `check.sh` and `equiv.sh`.

The iCE5LP's pad-to-global bits: icebox's table (`padin_glb_netwk.N` in `chipdb-u4k.txt`) does not match iCEcube2. Which network a pad drives comes from
the clocks and enables using it in `hip_gb*_u4k`; which bit iCEcube2 sets for it from the same bitstreams. Measured: network 0 (0,690,174), 1
(0,691,174), 2 (1,690,175), 4 (1,690,174, SB_HFOSC), 5 (1,691,174, SB_LFOSC), 7 (0,691,175). All six fit the 5k's table with 160 frames (10 tile rows) fewer in
bank 0; networks 3 and 6 are taken from that pattern and are not measured: their pads (13,0,0 and 12,0,1) are not bonded in SG48. iCEcube2 refuses a global
input on the pads of networks 4 and 5 (E2792, 19,21,0 and 6,21,0, open-drain pads); nextpnr accepts one.

Negative-edge RAM: which RAM tile holds which clock's polarity is the rule of nextpnr (1k die: write clock in RAMB; every other die: read clock in RAMB), which `tools/icebox_vlog.py` now follows too. For
`ul1k` iCEcube2 netlists show it. For the 5k and `u4k` dies it rests on nextpnr's commits only: no vendor netlist has been compared, so `hip_ram_*` there shows that nextpnr and the decompiler agree, not that the silicon does.

What the checks cannot show: a stand-in in `scripts/sim_cells.py` is not a model of the block. The checks show that ports and configuration
reach the block as written in the source and as iCEcube2 sets them, not what the silicon does. Nothing here has run on a device.
