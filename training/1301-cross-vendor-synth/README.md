# Compare synthesis across 51 families

Map portable Verilog across FPGA families and compare cell counts.

[Watch the video](https://logicrook.dev/videos/1301-cross-vendor-synth/) (1:54)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Inspect the portable MAC and FSM**

   Before picking a board, see how RTL maps. This project uses plain Verilog, with no pin file. An FSM feeds a 16-bit signed multiply into an accumulator.

2. **Simulate the starter design first**

   Verify behavior first. Click Simulate to run the self-checking testbench. Both four-beat bursts pass.

3. **Map Spartan-6 in Synthesis and bitstreams**

   Open the project menu. Pick Synthesis and bitstreams for 416 targets in 51 families. Search XC6SLX9 and click Synthesize for Spartan-6. It maps one DSP48A1 and 43 flip-flops without touching your target.

4. **Compare Intel MAX 10 and UltraScale+**

   Compare two more families in this dialog. On 10M50DA, MAX 10 uses a MAC block and 190 logic cells. Next, map XCSU35P for UltraScale+. It uses one DSP48E2 and 39 LUT6 cells. Run fpgaflow synth in scripts.

5. **Pipeline the product and re-simulate**

   Now pipeline the multiplier output. prod_q registers the product, and DRAIN finishes the last beat. Press F5 to re-simulate. Both bursts pass with the added cycle.

6. **Re-synthesize and compare cell counts**

   Re-open the dialog and map XC6SLX9 on the pipelined code. Flip-flops go from 43 to 44 as DSP48A1 absorbs prod_q. Now map XCSU35P on the updated code. Flip-flops hit 76 while LUT6 cells drop from 39 to 5.

7. **Know what synthesis leaves out**

   Mapping runs offline with zero vendor tools. Export saves the netlist and report. It maps family cells only, with no fit, pin, timing or bitstream checks. Your target stays intact, so use Build for a real chip.
