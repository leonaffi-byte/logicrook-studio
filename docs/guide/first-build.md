# First build with the FIR filter

You will copy a working design, explore its signals, build it four ways using placement seeds and export the winning result. Keep the example's pins and finish at export. No USB device or programmer is required.

## 1. Copy the ECP5 example
<!-- topics: projects databases devices -->

1. Start Studio. If it reopened a project, click **Start** in the navigation rail. Confirm **ECP5** is installed in the Toolchain panel. [Install it here](setup.md#install-chip-data) if necessary.
2. Under **Example projects**, find **FIR filter** for **LFE5U-25F**, **CABGA256**, **40 MHz**. Choose **Copy & open**. Alternatively choose **Browse all**, search for `fir_ecp5`, select the row and choose **Create project**.
3. In **Files** you should see `fir.v`, `pins.lpf` and `design.cfg`. Your project is an editable copy. If you see more examples in a checkout, match the device and project name.

![FIR filter selected in the example browser](images/examples.png)

*The selected row identifies the target. The location at the bottom is where Studio creates your copy.*

## 2. Read the source and check it
<!-- topics: editor lint projects pins -->

Open `fir.v`. The `fir` module uses a clock, reset, samples and coefficient controls. On a rising edge, registers update the sample history and products. The last assignment combines parts of two accumulators into `dout`. This pipeline is why a change at `din` can take several edges to reach the output.

Press **Ctrl+F**, search for `dout` and press **F3** to move from the declaration to its assignment. Press **F7** to check the sources. If the Problems tab shows an error, select the diagnostic, repair the line and run the check again. **Ctrl+J** toggles the console.

Choose **Constraints → Pin planner**. Confirm the status reports **30 of 30** assigned. Select pin A2 to find `clk`. In `pins.lpf` the corresponding line is `LOCATE COMP "clk" SITE "A2";`. Leave it in place. These example assignments are useful for implementation exercises and have no associated board validation.

## 3. Simulate before building
<!-- topics: simulation waveforms -->

Press **F5**. In **Simulation**, check **RTL** and **Testbench → Automatic**. If you changed either, run again. Wait for the traces. Hide the console if you need room.

![Automatic FIR stimulus with the signal tree and waveform traces](images/simulation.png)

*The amber “Stimulus only — no checks” label matters. The viewer shows the circuit responding to generated input. It has no independent list of correct filter outputs.*

Find `clk` and `dout` in the tree. Zoom in with **Ctrl+wheel** until clock edges separate. Click to place cursor A, then Shift+click another transition for B. Use the interval to count cycles. Early `x` values can appear before reset and pipeline registers settle. If a value stays unknown, check reset and which signal you selected. [Try an explicit testbench](projects.md#write-a-self-checking-test) to check an expected answer.

## 4. Configure and build
<!-- topics: build objectives editor verification -->

Return to **Editor**. Show **Files** with **Ctrl+1** if needed and expand **Build settings**. Set **Top** to `fir`, **Objective** to **Balanced**, **Effort** to **Normal** and **Seeds** to **Automatic (4)**. Keep both checks enabled and auto-assigned pins off. Confirm **40.0 MHz** at the top.

![Editor showing the FIR source and Balanced build settings](images/editor.png)

*The left pane selects inputs and how much work to try. The right pane lists build stages. The clock field above the editor sets the timing target.*

Press **Ctrl+B**. Watch Output for synthesis and the routing trials. Trials can finish out of order. The best eligible placement supplies the bitstream. Keep the project open while the checks finish. If the objective is unavailable, check for the native toolchain and the ECP5 target. A restored build is expected on an unchanged repeat. Use **Ctrl+Shift+B** for a fresh run.

## 5. Explain the result
<!-- topics: reports objectives timing verification -->

Open **Reports → Summary**. Read the verdict and each verification line before looking at performance.

![Verified FIR report with frequency, mapping choices, resource use and seeds](images/reports.png)

*This run selected seed 4. The standard mapping was packed for comparison and skipped for routing once a smaller mapping met the target. Its blank clock has no measured value.*

| In this run | How to read it |
|---|---|
| 131.44 MHz against 40 MHz | The clock target was met. Timing is a model estimate. |
| 509 logic cells against 548 | Balanced saved 39 cells, about 7.1% relative to the standard mapping. |
| 8 of 28 multipliers | This design uses a larger fraction of multiplier capacity than of logic. |
| 2,000 cycles, 0 mismatches | The routed model agreed with the RTL on those simulated samples. |
| Formal equivalence passed | The compared circuit models agreed under the proof assumptions. |
| 4 of 4 seeds routed | Four placement trials produced results. Seed order and times can vary. |

If your measurements differ, compare versions, settings and the **selected** mapping. See [verdicts and timing](analysis.md) for a missing check or missed clock. A working example should produce a bitstream even if your best seed differs.

## 6. Follow a path and save your work
<!-- topics: timing chip export program -->

Choose **Timing** and locate the longest reported path. Follow a linked cell into **Chip view**. Turn on **Critical path** and trace the ring to the solid endpoint. Return to **Reports** and choose **Export** to save a readable report. Save the bitstream separately. Inspect its target and hash under **Program**, then stop here.

**One more experiment.** Save the report first. Change only **Objective** to **Performance** and rebuild. Compare the logic count, frequency and check results with your first run. Use the same effort and seed count. Restore **Balanced** afterward. For a fair runtime comparison, force each build and record the tool versions. [Read about search and reuse](build.md) or [repeat the build from a terminal](cli.md#repeat-the-fir-build).
