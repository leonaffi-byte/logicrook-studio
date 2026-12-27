# Start from a working example

Copy a built-in example, inspect its settings and run Simulate.

[Watch the video](https://logicrook.dev/videos/104-copy-example/) (1:10)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Pick a built-in example from the Start page**

   When I try a new chip family, I like to start with something that already works. There are five examples here, each with its chip and clock. You always get a copy, so you can't break the original.

2. **Click Copy & open on the FIR filter**

   I'll take the FIR filter. Click Copy and open. If you ruin your copy, get another one. That's what they're for.

3. **Read the FIR filter source in fir.v**

   Here's the code. The upper part takes in new samples and stores the coefficients. The lower part multiplies them and adds everything up. That's the whole filter.

4. **Check the target and Build settings**

   Before we run it, a look at the settings. It's made for an ECP5 at 40 MHz. The top module is called fir, and both checks are on.

5. **Press Simulate for a first sign of life**

   The fastest way to see some life in it is a simulation. Click Simulate, or press F5. There's no testbench here, so the inputs are made up automatically, for 256 clock cycles.

6. **Zoom in and note the stimulus-only badge**

   Hold Ctrl and roll the wheel to get closer. After the reset, the output starts to move. But mind this yellow note, no checks. We've seen that something happens. Nobody has checked yet that it's right.
