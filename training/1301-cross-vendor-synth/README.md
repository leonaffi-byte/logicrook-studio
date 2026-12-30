# Compare synthesis across 51 FPGA families

Map one portable FSM, counter and signed multiply-accumulate design across AMD/Xilinx, Intel and other FPGA architectures using **Synthesis and bitstreams…** and `fpgaflow synth`.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:50.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Commands referenced

```powershell
# 1. List all 416 synthesis targets across 51 FPGA family labels
fpgaflow devices --family synth

# 2. Simulate the portable MAC + FSM testbench
fpgaflow sim synth_bench

# 3. Synthesize the same project across different vendors without changing design.cfg
fpgaflow synth synth_bench --device XC6SLX9  -o map-spartan6
fpgaflow synth synth_bench --device 10M50DA  -o map-max10
fpgaflow synth synth_bench --device EG4S20   -o map-anlogic
fpgaflow synth synth_bench --device XCSU35P  -o map-spartan-usp

# 4. Inspect top-level cell counts in synthesis.json
Get-Content map-spartan6/synthesis.json
Get-Content map-max10/synthesis.json
```

## Steps

1. **Explore 416 synthesis targets across 51 family labels**

   Before you pick an FPGA for a new board, you often want to know how your RTL maps onto different architectures — 4-LUT chips, 6-LUT chips, Intel ALMs and vendor DSP blocks. LogicRook's native catalog includes 416 synthesis targets across 51 family labels, covering AMD/Xilinx, Intel, Lattice, Anlogic, Efinix, Microchip, Achronix, Analog Devices, NanoXplore and QuickLogic.

2. **Start with a portable FSM, counter and signed MAC**

   Open `start/synth_bench`. `mac_fsm.v` is plain portable Verilog combining a small finite state machine, a beat counter and a 16-by-16 signed multiply-accumulate datapath. Notice there are no vendor primitives and no pin file — `design.cfg` only sets `TOP`, `SRCS`, `CLK`, `FREQ` and a baseline `iCE40UP5K` target. Press **F5** to verify `tb_mac_fsm.v` passes first.

3. **Open Synthesis and bitstreams… in Studio**

   From the project menu, choose **Synthesis and bitstreams…**. Search for `XC6SLX9` (Spartan-6), select the row and click **Synthesize**. Studio runs the family mapper and displays the top-level cell counts — without changing your project's active build target, constraints or last build report.

4. **Compare LUT4, LUT6, ALM and DSP mapping via fpgaflow synth**

   In the terminal, run `fpgaflow synth synth_bench --device <part>` into separate empty folders for `XC6SLX9`, `10M50DA` (Intel MAX 10), `EG4S20` (Anlogic) and `XCSU35P` (Spartan UltraScale+). Each folder holds `synth.json` (the Yosys netlist), `synthesis.json` (the mapper name and cell counts) and `synth.log`.

5. **Pipeline the product register for cleaner DSP inference**

   In `start/synth_bench/mac_fsm.v`, the multiplier feeds the 36-bit accumulator directly in one cycle. In `finish/synth_bench/mac_fsm.v`, add a product pipeline register `prod_q` and a one-cycle `DRAIN` state before `DONE`. Re-run **F5** to confirm the updated testbench checks both bursts with the new latency, then re-run `fpgaflow synth` across the same targets and compare how many DSP/MAC cells and LUTs each mapper uses.

6. **Know what synthesis checks — and what it leaves out**

   Synthesis mapping is fast and works offline with zero vendor tools installed, so it's ideal for architecture trade-offs and RTL cleanup. Remember its limits: `fpgaflow synth` reports top-level cell counts only — it does not check pins, device capacity, timing, formal equivalence or produce a programming file. For targets with a physical flow, follow up with `fpgaflow build`.
