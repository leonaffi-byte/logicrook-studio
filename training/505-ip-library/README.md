# Use a module from the library

Search 100 ready-made cores, check ports and verify in sim.

[Watch the video](https://logicrook.dev/videos/505-ip-library/) (1:06)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Search the 100-module library**

   Before you write a block yourself, look here. It may already exist. There are a hundred modules, sorted by topic. I need something for a rotary encoder, so I type quadrature.

2. **Read the description and port list**

   Quadrature Decoder sounds right. Read the description and the ports first. Position is a signed number with 16 bits, and reset is active high.

3. **Check the Verilog logic in the preview**

   It's plain Verilog, so you can see how it works. With every clock it compares the encoder with the last step, and counts up or down. If both signals change together, a step was missed, and invalid goes high.

4. **Add the module to your project**

   Add to project copies the file. From now on it's yours, and you can change it like any other file.

5. **Wire the library core in your top module**

   You connect it like any other module. Here that's done already. Position and invalid go to the outputs.

6. **Simulate to verify the behavior**

   F5 runs the test. Four steps, and the position goes from zero to four. Then the input jumps from zero to three. That's no normal step, so invalid goes high and the position stays.
