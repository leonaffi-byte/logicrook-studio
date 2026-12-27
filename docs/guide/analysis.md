# Reports, timing and chip view

Start at **Reports → Summary**. Confirm project, device, package and age. A report describes the last build. After editing, rebuild before using it to make a decision.

## Interpret the verdict
<!-- topics: reports verification build timing -->

![Summary showing the winning route, logic usage, checks and mapping comparison](images/reports.png)

*Read the three verification rows individually. The percentage at the top describes logic. The resource panel below can reveal another limit.*

| Result | Meaning | Next action |
|---|---|---|
| Verified | Implementation succeeded. Timing met the target or no clocked path was found, and both checks passed. | Confirm the model and constraints cover the intended use. |
| Unverified | An image was built, but a required result is missing, skipped or inconclusive. | Enable checks, inspect logs, confirm model support and rerun. |
| Failed | Implementation failed, timing missed or a check found a failure. | Follow the failing stage. A generated file alone cannot clear a failure. |

**Post-route simulation** compares the source RTL and a routed model over finite stimuli. Look for mismatches and unknown samples. **Formal equivalence** compares circuit representations under the supported assumptions. Matched hard-block inputs may be compared without proving a model of the hard block's internals. A counterexample is a failure. An inconclusive proof remains unverified. If the check timed out, close other programs and build again. Neither technique tests the board or guarantees that the original HDL met its specification.

When offered, open **View verification logs** and choose **Copy excerpt** for the last part of each relevant log. Open **Build folder** for full evidence. The [verification reference](../checks.md) also covers the Linux/WSL flow. Its bitstream-decoding checks and the native post-route netlist checks have different scope.

### Check which simulator ran

On a fresh 7-series or Gowin build, any objective can use the native checker. Look in the build log for
**Simulation uses Icarus RTL and native evaluation of synchronous post-route gates**.
Icarus drives the original RTL and records the inputs and output bits on every cycle.
LogicRook applies those same inputs to the flattened routed gates in clock order.
With the default reset, the first 10 cycles apply reset and the next 16 let the
design settle. The check then compares 1,974 cycles. A 16-bit output gives
31,584 bit comparisons if every RTL bit is known.

The native evaluator requires a single rising-edge clock, known initial
register values and supported gates. After the registers change together,
it evaluates the logic driving the outputs again before comparing them.
An asynchronous startup reset is eligible only when every register uses
the same direct reset input, with the expected polarity. The checker
requires it to stay asserted for the specified reset interval and then
stay released. A missing or unexpected reset sample prevents a pass.

Small designs, mixed asynchronous resets, bidirectional pads, configuration
replays and unsupported models keep the full Icarus comparison. In either mode, an X or Z on an RTL output counts as
unknown. Inspect `check.log` for the sample counts and the first mismatches.
A missing cycle or incomplete trace cannot produce a pass.

To repeat with Icarus evaluating both sides, run the same command with
`--rebuild` and `FPGAFLOW_CHECK_ENGINE=icarus` in the environment. In
PowerShell, set `$env:FPGAFLOW_CHECK_ENGINE = "icarus"` before the command.
Remove the setting with `Remove-Item Env:FPGAFLOW_CHECK_ENGINE` to restore
automatic selection. This switch affects the built-in comparison only.
Interactive waveform simulation and formal verification run separately.
See the [paired measurements](../../results/clocked/README.md) and the [cross-objective trials](../../results/clocked/objectives/README.md) for results and limits.

## Compare utilization and history
<!-- topics: reports objectives cache -->

Read used and available counts per resource. Being below the total logic capacity does not guarantee routability. A limited number of pins, DSPs, memory blocks or clock resources can stop placement. Use the mapping table to distinguish packed candidates from actually routed ones. Inspect **Compare seeds** for the winner and misses.

![Build history with the completed FIR project, LUT count, duration and result](images/history.png)

*History records a compact comparison across builds. Check the project and device before comparing rows.*

Use **Reports → History** to compare trends. Save detailed reports before changing targets, clocks or tool versions. **Clear history** clears recorded rows. It is not an archive or a way to force a rebuild.

## Trace a timing miss
<!-- topics: timing chip build -->

![Timing summary showing the 40 MHz clock, setup slack and critical path breakdown](images/timing.png)

*At 40 MHz the period budget is 25 ns. The captured 7.61 ns path leaves 17.39 ns of setup slack in this report.*

1. Choose **Timing details** or **Inspect timing**. Identify the relevant clock. Compare requested and achieved frequency. Negative slack indicates a missed requirement for that path. **No clocked path** is reasonable for combinational logic. If you expected registers, inspect the top, clock detection and synthesis log.
2. Check the path picker. Examine clock-to-output, logic, routing and setup contributions. For iCE40, expand **icetime report** when available. Its final timing result can use a different path from the nextpnr estimate.
3. If logic dominates, examine the chain of operations between registers. Consider a pipeline boundary and adapt the testbench to any latency change. If routing dominates, look for distant blocks or high fanout. Try a larger seed budget before changing RTL.
4. Review unconstrained I/O and other clocks. A passing internal register path does not establish external setup and hold margins. Check for dropped exceptions and missing clock definitions.
5. Use the source or chip links to inspect the path. Rebuild and compare the same clock with the baseline.

Under **Timing → Netlist**, inspect ports and cell counts. Use it to check which module was synthesized and whether expected resources remain. Internal names can change during optimization.

## Explore the physical layout
<!-- topics: chip timing editor -->

![Routed FIR layout with the critical path highlighted and inspector at right](images/chip.png)

*The inspector identifies the selected path. Follow the highlighted route from the ring to the solid dot. Package pins and logic tiles represent different views of the same design.*

Switch between **Resources** and **Density**. Toggle **Nets** and **Critical path** to reduce clutter. Zoom in and enable **Coordinates** to inspect tiles. Select a tile, cell or linked net to examine its driver and fanout. Use **Show in code** when source information survived synthesis.

Press **Ctrl+F**, enter a cell or net name and use **Enter** or **Shift+Enter** to step through matches. Matching nets can bring connected cells into the result, so inspect both counts. Press **Esc** in the search field to clear it. If the view is empty, check the selected build and availability of `post_pnr.json`.
