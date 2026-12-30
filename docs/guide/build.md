# Build and optimization

The build converts saved HDL and constraints to an implementation and runs checks. Tune a single variable at a time. Save the baseline report before changing a setting.

## Follow the stages
<!-- topics: build console verification pins -->

From **Editor → Files → Build settings**, confirm the top and the checkboxes. The clock field is in the top bar. Keep automatic pin assignment off for a constrained design. **Ctrl+B** starts the build and saves pending source edits. Use the stop control to cancel an active job. A partial output is unsuitable for deployment.

| Results stage | What to check |
|---|---|
| Synthesis | Was the intended top found? Did expected memory or arithmetic blocks survive mapping? |
| Place & route | Were the pins valid? How many trials completed? Did the router run out of resources? |
| Bitstream | Did packing produce a device image? Check the specific target and file. |
| Timing analysis | Did the implementation meet its clock constraints? Inspect the clock and the path. |
| Post-route simulation | Did the compared models produce matching samples? Read counts and unknown-value notes. |
| Formal equivalence | Was equivalence proven under the supported models, disproven or left unresolved? |

Trials may run concurrently. Simulation and proof can overlap. Read **Output** for live details, **Results** for stage status and **Reports** for the chosen implementation. When a stage fails, address its first error before changing effort.

## Set effort and seeds
<!-- topics: build timing cli -->

A seed starts a different placement attempt. A higher budget can find a better route, but costs CPU time and memory. The seed count is the total trial budget for a placement search. It does not specify a fixed number of concurrent processes.

| Native preset | iCE40 trials | ECP5, MachXO and Nexus trials |
|---|---:|---:|
| Fast | 4 | 2 |
| Normal (`default` on the CLI) | 8 | 4 |
| High | 16 | 8 |

Leave **Seeds** on **Automatic** to follow effort. Choosing a number overrides the preset count. Start with Fast for iterations, Normal for comparison and High when a small timing miss may be placement-sensitive. If offered, use the larger search from the report to extend an automatic search. Compare the selected result, rather than assuming the last trial won.

## Choose an ECP5 objective
<!-- topics: objectives build projects reports cli -->

With ECP5 selected, the **Objective** menu uses the native tools. For Artix-7, see [its mapping choices](#choose-an-artix-7-objective). It changes the logic mapping considered before routing. Effort and Seeds control the placement search. Use `OBJECTIVE` in `design.cfg` or `--objective` in the native CLI.

| Studio | Value | What it tries |
|---|---|---|
| Performance | `performance` | Standard mapping. Default and shortest mapping search. |
| Balanced | `balanced` | Standard and a 5-input LUT mapping. |
| Automatic | `automatic` | Adds a mapping without wide LUTs. |
| Minimum area | `minimum-area` | Adds a 4-input LUT mapping to the other three. |

Area searches compare packed `TRELLIS_COMB` counts, try smaller candidates first and can stop when a candidate meets timing. If timed candidates all miss, the fastest completed miss can still be reported as failed. With no clocked path, size can decide. A skipped row has no routed clock measurement. The search is limited to these candidates and cannot guarantee a global optimum.

In the [captured report](first-build.md#5-explain-the-result), Balanced saved 39 logic cells and still used eight multipliers. If DSPs, pins or memory are the actual limit, inspect those bars and change the design accordingly. For example, sharing one multiplier can reduce DSP demand at the cost of latency or throughput. Recheck the intended behavior after such a change.

## Choose a Gowin objective
<!-- topics: gowin objectives build projects reports cli -->

In **Files → Build settings → Objective**, choose the tradeoff for this build.
All three modes use the same seed budget. The **Fast** effort setting
controls the number of seeds independently of the **Fast build** objective.

| Objective | CLI value | How it works |
|---|---|---|
| Performance | `performance` | Use standard synthesis and placement. This is the default. |
| Minimum area | `minimum-area` | Map to four-input LUTs, run the full ABC9 area recovery sequence and place registers next to arithmetic cells. |
| Fast build | `fast-build` | Use the same four-input mapping and register placement, skip the final ABC9 `&mfs` pass and try faster routing for eligible multiplier designs. |

**Minimum area** and **Fast build** require the [optional Gowin area router](setup.md#gowin-with-oss-cad-suite).
A local register connection can save a pass-through LUT and change timing.
For GW1N or GW2A designs with multipliers, install the [product timing graph](setup.md#gw1n-and-gw2a-multiplier-timing)
and check the notes for registers moved into the multiplier.

The updated Gowin routers share part of the search when a clock reaches
many registers or a signal uses multiple routing segments. This runs
automatically. It can save time on accumulators and filters. Designs with
few sinks may see little change. See the [checked build comparison](../../results/gowin/README.md#routing-high-fanout-signals).
To update, keep a copy of the current toolchain and follow the [router
installation steps](setup.md#gowin-with-oss-cad-suite) for each mode.

Both objectives try Router2 on timed designs with at least 128 LUTs, ordinary
I/O, flip-flops, constants and arithmetic cells. Fast build also tries
Router2 with alternate weights when that network contains supported
multipliers with timing models. If routing fails, the clock target is missed
or the router reports a hold violation or clock routing fallback, LogicRook
retries the same seed with Router1. Untimed grades skip this search.

On a timed design with many shared XOR expressions, **Fast build** can
also shorten parity logic. This pass accepts only mapped LUTs, flip-flops,
ordinary I/O and constants. It keeps the existing register boundaries and
requires fewer logic LUTs before routing. It skips the rewrite if it
cannot verify every observable XOR expression.

Look for **Shared XOR terms** in the build notes. In this case,
`route_input.json` contains the mapped logic, `synth.json` remains the
reference and the utilization report includes any extra LUTs the router
needed. Keep simulation and formal verification enabled when comparing
builds. See the [CRC comparison](../../results/gowin/README.md#gowin-parity-mapping)
for measured frequency, resource use and build time.

Inspect `seeds[].routing` in `flow.json` and the selected route in `best.log`.
The build directory keeps any rejected first attempt in `s<seed>.router2.log`.
Compare frequency and utilization before choosing a final image. See the
[matched measurements](../../results/gowin/README.md#gowin-fast-build)
for the tradeoff on counters, CRCs, accumulators and filters.

On GW5A-25A, all three modes can move eligible multipliers into DSP blocks with the [multiplier timing database](setup.md#gw5a-25a-multiplier-timing) and the matching LogicRook router.

Try all three modes on the same counter from the repository root. The trial pins are for software checks only.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
$part = "GW1N-9C:GW1N-LV9LQ144C6/I5"
$src = "designs/counter_artix7/counter.v"
& $cli build $src --top counter --device $part --freq 100 --auto-pins --seeds 1 --objective performance -o gw-normal
& $cli build $src --top counter --device $part --freq 100 --auto-pins --seeds 1 --objective minimum-area -o gw-small
& $cli build $src --top counter --device $part --freq 100 --auto-pins --seeds 1 --objective fast-build -o gw-fast
Select-String "Paired .* arithmetic sums" gw-small/best.log,gw-fast/best.log
```

Compare **LUT4**, **ALU**, **DFF** and the estimated clock rate in the three reports. With the area router in this example, 31 registers paired with arithmetic cells. The LUT4 count fell from 15 to 3. All three builds still needed 34 flip-flops and 34 arithmetic cells. Check [the other designs](../../results/gowin/README.md) for cases where the benefit is smaller or timing gets worse. For a real project keep the same board CST in all three runs.

### Try a GW5A-25A filter

For a design with multipliers, compare **MULTALU27X18** as well as **LUT4**. The filter below uses eight variable 16-bit products. Install the area router and the [GW5A-25A timing database](setup.md#gw5a-25a-multiplier-timing) first.

```powershell
$part = "GW5A-25A:GW5A-EV25PG256CC2/I1"
& $cli build designs/fir_ecp5/fir.v --top fir --device $part --freq 50 --auto-pins --seeds 1 --objective minimum-area -o gw-filter
Select-String "global resources only|Hold/min|dedicated routing" gw-filter/best.log
Get-Content gw-filter/flow.json
```

In **Report**, look for eight MULTALU27X18 blocks and 523 flip-flops. The test routed the clock on global resources and used 848 LUT4s. Check that both simulation and formal verification passed. Keep the board disconnected when using trial pins. The build notes should mention Apicula combinational multiplier delays. With the output ALU included, the experimental model estimates 168.38 MHz for this example. Board timing remains untested.

By default the mapper targets unregistered products. It requires both operands to be at least eight bits wide. The larger signed operand must fit in 27 bits and the smaller in 18. Each unsigned operand needs an extra zero bit. The product width must be between 9 and 45 bits. Constants and larger products follow the usual synthesis flow. LogicRook first strips redundant extension bits. If the count exceeds the 28 available blocks, reduce the number of simultaneous products or share multipliers across clock cycles.

## Try GW5A output registers without timing
<!-- topics: gowin objectives build reports cli -->

Use this experiment to check whether the design fits. Keep the default build
above for clock estimates. After updating the area router and timing database,
run the same filter with the same CST. The pins in this example are for a
software test only. Keep the board disconnected.

```powershell
$prior = $env:FPGAFLOW_GW5A_OUTPUT_REGISTERS
try {
    $env:FPGAFLOW_GW5A_OUTPUT_REGISTERS = "untimed"
    & $cli build designs/fir_ecp5/fir.v --top fir --device $part --freq 50 --constraints gw-filter/pins.cst --seeds 1 --objective minimum-area --rebuild -o gw-filter-oreg
    if ($LASTEXITCODE -ne 3) { throw "Expected an untimed build" }
    Get-Content gw-filter-oreg/flow.json
} finally {
    $env:FPGAFLOW_GW5A_OUTPUT_REGISTERS = $prior
}
```

For Studio, launch a new instance from a shell with the same variable set.
Select **Minimum area** and rebuild. Check the notes in **Report** for the
number of registers moved. Restart Studio with the variable unset or set to
`off` to restore normal timing. Performance and Fast build ignore this option.

| Filter result | Default | Output registers |
|---|---:|---:|
| LUT4 | 848 | 592 |
| Fabric DFF | 523 | 267 |
| MULTALU27X18 | 8 | 8 |
| ALU | 68 | 68 |
| Estimated Fmax | 168.38 MHz | Unavailable |

All 523 logical registers remain. The experiment moved 256 of them into the
eight multiplier blocks. Each used product bit must feed a single synchronous
register with the enable tied high. The bank must share a clock and reset.
An exposed raw product, extra load or incompatible register keeps that
bank in fabric. When no bank moves, timing runs normally.

When at least one bank moves, the CLI returns 3 on an otherwise successful
build. Look for **Not fully verified**, timing **not run**, a blank Fmax
and passing simulation and formal checks. The requested 50 MHz remains in
the report for reference. The router ignores it for this run. Timing for
the default image cannot establish a safe clock for the new image.
See the [paired results](../../results/gowin/README.md#gw5a-output-registers)
for the checks on both bitstreams.

## Choose an Artix-7 objective
<!-- topics: artix objectives build projects reports cli -->

The same choices apply to Spartan-7, Kintex-7 and Zynq-7000 programmable logic. In **Files → Build settings → Objective**, choose how much time to spend looking for an implementation with fewer physical LUTs. Studio saves this as `OBJECTIVE` in the project. The CLI option `--objective` applies to one build.

| Studio | CLI and project value | Search |
|---|---|---|
| Performance | `performance` | One standard mapping. This is the default. |
| Fast build | `fast-build` | One shorter ABC9 mapping with LUT pairing and different placement and routing weights. |
| Balanced | `balanced` | Adds a mapping that gives every LUT width the same cost. |
| Automatic | `automatic` | Adds a mapping that considers registers and disables wide LUTs. |
| Minimum area | `minimum-area` | Adds a fourth mapping that prefers LUTs with at most five inputs. Can also try dual-output LUTs, shared XOR logic and shared clock enables. |

Use **Fast build** for an edit and test cycle. It tries to share input groups across dense XOR equations before pairing LUTs. If the dense search cannot find a valid reduction, LogicRook tries its regular XOR search. Only one mapping goes to placement. Results depend on the design. Check the clock estimate and resource report against **Performance**, especially for designs with distributed RAM. Both modes use the same simulation, formal comparison and image readback. The [measured comparison](../../results/series7/profiles/README.md) covers four designs on each family.

**Larger 7-series designs.** With the updated optimized router, Fast build chooses placement settings after packing. Below 4,096 packed cells it retains the original search. At 4,096 cells it limits placement refinement to seven moves per cell for at most 18 rounds and increases the cost of congestion. From 8,192 cells it also reduces the pull toward earlier placements. These are counts of packed cells, including I/O and hard blocks. They are different from the physical LUT site count in the final report.

The optimized 7-series placer checks whether two LUTs can share their input pins before trying to put them together. When moving one logic cell, it can reuse checks for unchanged positions in the same tile. These [placement changes](../../results/series7/large/README.md#checking-fewer-placement-candidates) apply automatically. They leave the clock target, seed count and timing model unchanged.

The optimized 7-series router reuses the timing graph within a placement and routing run. It recalculates delays and slack as routes change. The final report includes a full timing analysis. See the [routing comparison](../../results/series7/large/README.md#timing-analysis-during-routing) for the per-design measurements and output checks.

Open the selected seed log and look for `Fast build: … packed cells`. To compare two builds, keep the device, source, XDC, frequency and seed fixed. Compare **Performance** and **Fast build** in separate output directories. Check verification and readback before interpreting estimated MHz. The [large-design tests](../../results/series7/large/README.md) isolate the router change and include two seeds per design.

After synthesis, all five objectives can simplify carry logic and share repeated XOR terms before placement. The [mapping controls](setup.md#artix-7-mapping) let you compare the result with the original synthesis output. The optimizations preserve register boundaries and add no cycles.

**Check whether Fast build shared a clock enable.** Look for a line such as `1469 registers use 12 shared enables` in the build log. LogicRook can move a common hold condition from the data inputs to the enable pins of at least 128 compatible registers. Each copy drives at most 128 registers. The smaller data functions can then share physical LUTs. In **Report**, compare **LUT_SITES** and the estimated clock with the previous build. There is still only one mapping per seed. [See the Fast build measurements](../../results/series7/enables/fast/README.md).

**If a large build slows down during routing**, open the seed log and look for `Fast build: spreading dense banks across columns.` The updated 7-series router gives wide register banks more room across neighboring columns. This happens automatically when Fast build requests a density below 0.5 and the design has at least 8,192 packed cells. If you try several seeds, compare their estimated clocks in the report. Each seed can place the same logic differently. [See the eight-seed comparison](../../results/series7/enables/spread/README.md).

**Compare alternatives with Minimum area.** If several registers choose between holding their value and loading new data, Minimum area may add a **+ shared enables + dual LUTs** row. Compare it with **+ dual LUTs** in the optimization table. A lower physical LUT count means the design occupies fewer LUT sites. The extra placement costs build time and can change the clock estimate. [See the four-family SHA-512 comparison](../../results/series7/enables/README.md).

Each mapping gets the selected number of seeds. Minimum area with four seeds can run up to 28 routes across four synthesis mappings and three optional placements. LogicRook compares the fastest seed from each mapping. The report counts physical sites by combining the two outputs of a shared LUT. This count requires a completed placement. It can differ from the logical `SLICE_LUTX` count in the router report.

**Reading the routing log.** Minimum area starts with the synthesis mappings and then tries eligible LUT pairs. A second line such as `Routing 2 mappings, 2 seeds each, 4 workers total.` means two paired alternatives can run together. The number of workers depends on available processors, memory and netlist size. If one mapping already uses all workers, the alternatives run in sequence. The number of seeds, the timing checks and the order used for ties stay the same. See the [comparison with sequential placement](../../results/series7/batch/README.md).

For a search across several mappings, LogicRook picks the smallest measured placement that meets the target. A tie goes to the faster clock, then to the earlier mapping. If every measured route misses, the fastest wins and the timing miss stays visible. If there is no clocked path, the smaller placement wins. Only the selected mapping goes through bitstream generation, simulation and formal verification.

For example, start with the [Basys 3 project](setup.md#artix-7-with-openxc7) and run the same design with three objectives.

```powershell
& $cli build designs/counter_artix7 --seeds 1 --objective performance -o .\counter-default
& $cli build designs/counter_artix7 --seeds 1 --objective fast-build -o .\counter-fast
& $cli build designs/counter_artix7 --seeds 1 --objective minimum-area -o .\counter-area
```

Open **Report** and compare physical LUT sites and estimated clock rates. Compare `counter-default/flow.json`, `counter-fast/flow.json` and `counter-area/flow.json`. The Fast build note identifies the single mapping. The optimization table lists the alternatives tested by Minimum area. For a fixed target, a smaller placement can cost clock speed. In an [earlier PicoRV32 comparison](../../results/artix7/README.md#register-placement-and-shared-xor-logic), the count dropped from 1,151 sites to 1,066 while estimated frequency fell from 168 to 126 MHz.

**Try changing the clock target.** In the [CRC benchmark](../../results/artix7/README.md#register-placement-and-shared-xor-logic), the smallest placement missed a 370 MHz target by less than 1 MHz. Set your actual clock requirement in both the project and the XDC. The report will show why LogicRook picked a particular placement.

| CRC target | Winning mapping | Physical LUT sites | Estimated MHz |
|---:|---|---:|---:|
| 50 MHz | Standard + shared XOR + dual LUTs | 316 | 369.14 |
| 370 MHz | Standard + dual LUTs | 377 | 373.83 |
| 390 MHz | Standard | 420 | 403.06 |

These results use one seed and the optimized router. Other placements can produce different results. The area search counts physical LUT sites. Review RAM, DSP, register and I/O counts separately.

### Check carry logic sharing

For arithmetic with three input terms, **Fast build** can combine two
intermediate functions in a single dual-output LUT. The inputs must match,
and both stages must be neighbors in the same carry block. The mapper
keeps the original registers and adds no clock cycles. **Minimum area**
can test the same optimization during its dual-output placement trial.
**Performance** keeps its existing mapping.

Look for **physical LUT sites** in the report. The number of logical LUT
outputs can stay the same even when two outputs now share a physical site.
Check the clock estimate too. A smaller layout may have longer connections.

To try this on the included accumulator, set the following variables from
the repository root and run both builds. The example uses the 7-series
router, automatic trial pins and a 50 MHz target.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
$rtl = ".\designs\acc8_ecp5\acc8.v"
$part = "xc7s50csga324-1"
& $cli build $rtl --top acc8 --device $part --freq 50 --auto-pins --objective fast-build --seeds 7 --rebuild -o carry-fast
& $cli build $rtl --top acc8 --device $part --freq 50 --auto-pins --objective minimum-area --seeds 1 --rebuild -o carry-area
```

These are comparison settings. Use the same seed count when comparing
build times. Do not program either trial image. On the tested Spartan-7
release, the selected builds occupied 405 and 399 LUT sites respectively.
The [measurements](../../results/series7/carry/README.md) compare each
objective with the previous version using matching seed counts.
For a closer look, search for `$carrypair$` in the exported
`route_input.json`. The original `synth.json` is still the verification
reference.

### Check register startup

When a 7-series simulation disagrees with the routed design, check the first difference in `check.log` and look for the startup note in **Report**. The mapper sets unspecified flip-flop initial values to zero. In the RTL simulation, an unwritten register can remain unknown and send the two models down different control paths.

1. Trace the first failing output back to its source. Inspect earlier cycles for unknown addresses, enables, selectors or reset inputs.
2. Check whether reset writes the register before its first use. If your design requires a particular initial value, define it in your HDL and rebuild. Check that unused output pins have the intended behavior.
3. Keep the original failing log. Compare the new simulation and formal results separately. A pass with an added initial value applies only to that version of the design.

The [VexRiscv example](../../results/series7/large/README.md#vexriscv-startup) shows how a trap address changed an instruction fetch. For large transition proofs with at least 1,024 matched registers, the bundled ABC tool can simplify equivalent logic ahead of the final SAT check. This step uses the same clocks, resets, outputs and next-state comparisons in every build profile.

## Compare registered products
<!-- topics: artix objectives build verification cli -->

With the updated LogicRook synthesizer and optimized 7-series router, **Fast build** can use the adder inside a DSP48E1. **Balanced**, **Automatic** and **Minimum area** can try this in their alternate mappings. **Performance** keeps the two product registers separate. There is no extra cycle of latency.

This helps when two full products have the same clock, enable and synchronous zero reset, and only their sum is needed. A separately used output bit, a protected register, a nonzero initial value or a truncated product can keep the original implementation. In the [example filter](../../designs/fir_ecp5/fir.v), eight products form four pairs. The saved LUTs come with extra flip-flops, so compare all three resource counts.

From the repository root, run the following PowerShell commands with the [native tools](setup.md#artix-7-with-openxc7). The generated pin file is for this offline comparison only.

```powershell
$cli = ".\gui\target\release\fpgaflow.exe"
$filterArgs = @("designs/fir_ecp5/fir.v", "--top", "fir", "--device", "xc7s50csga324-1",
                "--freq", "50", "--seeds", "3", "--rebuild", "--objective", "fast-build")
$previous = $env:FPGAFLOW_OPENXC7_PRODUCT_PAIRS
try {
    $env:FPGAFLOW_OPENXC7_PRODUCT_PAIRS = "off"
    & $cli build @filterArgs --auto-pins -o filter-original
    if ($LASTEXITCODE -ne 0) { throw "Original filter build failed" }
    $env:FPGAFLOW_OPENXC7_PRODUCT_PAIRS = "auto"
    & $cli build @filterArgs filter-original/pins.xdc -o filter-paired
    if ($LASTEXITCODE -ne 0) { throw "Paired filter build failed" }
} finally {
    $env:FPGAFLOW_OPENXC7_PRODUCT_PAIRS = $previous
}
```

Look for **DSP48E1 timing** in the build notes. In the [recorded builds](../../results/series7/products/README.md), it lists eight slices and either zero or four cascades. In each output folder, compare `flow.json` for physical LUT sites, flip-flops, clock estimate, simulation and formal status. If the report says **DSP48E1 timing is incomplete**, compare its coverage count with the DSP count. A build can pass functional verification while the timing model misses paths and overestimates the clock. Check the installed router version and whether your DSP mode is covered. Timing estimates do not establish a safe board clock.

## Understand a reused result
<!-- topics: cache verification build cli -->

- **Restored verified build** means the matching implementation and checks were available. Its original timing is still a measurement of the saved design.
- **Reused synthesis** means the engine can route an existing netlist again. Changes to frequency or physical pins can trigger this when the synthesis inputs stay the same.
- Larger seed budgets may keep earlier measurements and try new seeds. Reducing the budget can preserve a result if the winning seed remains eligible. Check the report for which work actually ran.
- A Verilog edit triggers synthesis. When the resulting circuit and routing inputs still match, the engine may reuse the implementation and proof while simulating the edited RTL again.

Use **Ctrl+Shift+B** or `--rebuild` for a fresh run of requested stages. Enabling a previously skipped check and forcing a rebuild is a useful diagnostic. An unchanged exported file can keep its timestamp. Inspect the current report before inferring that a stage was skipped. For repeatable comparisons record device, package, tools, HDL revision, clock, checks, objective, effort, seeds and reuse state. See [performance, objectives and build caching](../performance.md) for measurements and eligibility rules.
