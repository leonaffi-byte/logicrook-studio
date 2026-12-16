# What the check and the formal check prove, and what they do not

A pass here says less than "this bitstream works". Nothing in this project's tests has run on hardware.

`fpgaflow` never calls a bitstream good. It says which of the two ran, and exit status 0 needs both, on the families that have both.

For the native Windows application and CLI, see [the simulation comparison](guide/analysis.md#check-which-simulator-ran). It checks the routed netlist for 2,000 cycles. The standalone checks below describe the shell tools.

## Functional check (`fpgaflow check`)

The same stimulus drives the RTL and the bitstream, decompiled back to a netlist; every output bit the RTL knows must be equal every cycle. Default stimulus: pseudo-random inputs for 20000 cycles, reset held at the start.

**It shows:** on this stimulus, the decompiled bitstream behaves like your RTL, cycle by cycle, at zero delay.

**It does not show:**

- Bits the RTL leaves unknown. An `x` in the RTL matches anything. The pass line gives the percentage known; `fpgaflow` prints `weak` below 100 %. On one MachXO2 design only 44.4 % was known, and three real planted errors passed behind that.
- What the stimulus does not reach. Random inputs reach little of a design with a protocol or a long sequence. On one iCE40 design the check caught 0 of 12 planted LUT errors (`results/ice40-flow.md`). If the outputs barely change the check fails rather than passes (under 20 changes).
- Timing. Nothing about delays, setup or clock domains.
- Reset after power-up: the stimulus resets once, and flip-flops start at their reset value in simulation, so a lost reset can look like a working one.
- Errors shared with the place and route: the decompiler and nextpnr read the same open database, so an error in it is invisible.
- Hard IP. On iCE40 the PLL, I2C, SPI, oscillators and the rest are stand-ins, not models: the check shows that ports and settings reach the block, not what the block does.
- Pads. It does not check bank voltage, drive strength or pull settings. Tristate enables: ECP5, MachXO2/3 and Nexus model the `z` (the ECP5 DDR tristate gearbox too, since 2026-11-04); on iCE40 the check did not catch wrong enables (`results/ice40-hardip.md`), only the formal check does.

**How strong it has been measured to be** (planted errors in real bitstreams):

| Family | Result | Source |
|---|---|---|
| iCE40 | LUT errors caught on most designs; 0 of 12 on the one with the weakest stimulus (`vox_ul1k`) | `results/ice40-flow.md` |
| ECP5 | Caught for LUTs, EBR contents, CIB ties, distributed RAM, multipliers on the cases tried | `results/ecp5_check.md`, `results/ecp5-verify.md` |
| ECP5, all dies | 111 planted: 72 caught by both checks, 35 by formal only; the check misses electrical settings | `results/ecp5-coverage.md` |
| MachXO2/3/3D | cell designs 174 of 186, suite with reset pulses 103 of 150; every escape settled by formal | `results/machxo-coverage.md` |
| Nexus | 289 caught, 63 escaped: 25 closed by formal, 16 equivalent, 21 equivalent by the database's own description of the DCC enable, 1 not tried in formal | `results/nexus-coverage.md` |

## Formal check (`fpgaflow formal`)

The kept place and route run is repeated, and must give the same bitstream. Then each routed net of the decompiled bitstream is paired with its net in the Yosys netlist and proven equal by SAT, flip-flops by induction.

**It shows:** place, route and packing did not change the logic of the Yosys netlist, for the logic it covers.

**It does not show:**

- Anything about your RTL. It starts from the **Yosys netlist**. A synthesis error is invisible to it; the functional check is the only link back to the RTL.
- The contents of cut-out cells. Block RAM, multipliers, and on iCE40 PLLs and hard IP are black boxes: their connections and settings are compared, not their behaviour.
- Errors in the open database, as above.
- IO configuration (types, pulls), global set/reset behaviour, timing; on ECP5 formal compares the pad settings with the netlist, not their electrical effect.
- On iCE40, what a tristate pad does electrically. `scripts/equiv.sh` proves its enable and data, with the pad's value as a shared input; earlier versions did not, and bitstreams proven before that correction are not covered (`results/ice40-hardip.md`, `results/vox_reprove.txt`). `SB_IO_OD` on some parts stops with an error, which `fpgaflow` reports as not proven.

It can also not finish: `FPGAFLOW_FORMAL_TIMEOUT` (default 1 hour) ends it as `NOT PROVEN`, neither passed nor failed. Two-processor designs need about 6.5 GB and 25 minutes on ECP5; on MachXO2/3 and Nexus some processor designs did not finish in 20 to 40 minutes.

A design with a cell the formal check has no model for (on Nexus SP16K, IOLOGIC, MULTADDSUB36X36 and others; see [families.md](families.md)) is refused: `NOT PROVEN`, exit status 3.

A proof count is not a measure of coverage.

Families: iCE40, ECP5, MachXO2/3/3D and Nexus; `fpgaflow devices` is the current word per device.

## Timing figure (`fpgaflow timing`)

The source is printed with every figure:

| Family | Source | What it means |
|---|---|---|
| iCE40 | `icetime` on the bitstream, IceStorm's timing data | Independent of nextpnr's report, same open data |
| ECP5 | `tools/ecp5_time.py` on the bitstream, Trellis' timing data | Agrees with nextpnr to the picosecond on 12 559 endpoints. That shows the graph walk is right, not that the delays are: the data is the same. It also found nextpnr optimistic by up to 5.9 % against the database's own numbers (`results/ecp5-timer.md`) |
| MachXO2/3/3D | `tools/machxo_time.py` on the bitstream, Trellis' timing data | Equal to nextpnr on 17 of 17 designs; same data, so the delays are not shown right |
| Nexus | `tools/nexus_time.py` on the bitstream, Oxide's timing tables | Equal to nextpnr to 0.01 MHz on every bitstream timed but one (16 ps); same data |
| iCE40 LM1K/2K/4K | `icetime -d lm4k` on the bitstream, `timings_lm4k.txt` | Project Combine's open data for the LM parts, converted (`tools/pc2ice.py`); the converter rebuilds IceStorm's eight timing files exactly. Not checked against iCEcube2 or hardware |

No figure here has been compared with silicon or with a vendor timer. Clock networks are treated as ideal on ECP5. Constraints that were dropped are not in the figure: see [constraints.md](constraints.md).

## Exit status as the summary

`0` needs a pass from each step the device has, and a met target if you gave one. A step that cannot run is `3`, never `0`. See [getting-started.md](getting-started.md).
