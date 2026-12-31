# Optimize Gowin area and build time

Compare Performance, Minimum area and Fast build on Tang Nano 20K.

[Watch the video](https://logicrook.dev/videos/1201-gowin-optimize/) (1:55)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check the optional Gowin tools**

   A Tang Nano 20K multiplier design needs extra Gowin tools. Open Toolchain details to check them. Gowin shows the routers, faster packer and GW2A-18C timing data, so Minimum area is ready.

2. **Open the FIR filter and pin file**

   Open the starter filter project. It targets the Tang Nano 20K at 27 MHz. Inside fir_mac.v, four 16-bit signed multipliers feed an accumulator. The CST file maps the clock and six active-low LEDs.

3. **Run the self-checking testbench**

   First check the filter logic in simulation. Press F5 to run the testbench. Impulse checks, coefficient updates and 63 LED changes all pass.

4. **Build the Performance baseline**

   Back in Build settings, start with the default Performance objective. Pick one seed for a clean baseline, then build and open Reports. It finishes Verified at 158.7 MHz with 417 LUTs. Four multipliers are timed.

5. **Switch to Minimum area and rebuild**

   Go back to Build settings and open Objective. Pick Minimum area and rebuild with the same seed. Usage drops from 417 to 325 LUTs, 22 percent smaller, at 161.5 MHz. The router pairs arithmetic sums with local registers.

6. **Try Fast build for quicker runs**

   For shorter edit cycles, open Objective again. Select Fast build and rebuild once more. It keeps 325 LUTs, 161.5 MHz and full verification while finishing sooner. It skips the final ABC9 pass.

7. **Compare all three runs in History**

   Open History to compare every run. Here are all three builds side by side. Both modes cut 92 LUTs, gain nearly 3 MHz and stay Verified. On GW5A-25A, all three map DSP blocks. These checks run in software only.
