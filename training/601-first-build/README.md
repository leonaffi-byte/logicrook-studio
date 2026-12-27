# Build a design for a chip

Turn Verilog into a chip image and check every stage.

[Watch the video](https://logicrook.dev/videos/601-first-build/) (1:20)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a small counter and its pins**

   This is a small counter, and we want it in this iCE40 chip, the one with 144 pins, at 50 MHz. It takes two files: the Verilog, and a list that says which signal goes to which pin.

2. **Check the build settings**

   Open Build settings. The top module needs the same name as in the code. I leave both checks on. They take a moment, and they catch a circuit that came out wrong.

3. **Click Build to start the build**

   Now click Build, or press Ctrl+B. Your files are saved first. On the right, six steps turn green one after the other. With a design this small, it's over in a couple of seconds.

4. **First three stages: gates, wires and image**

   So what happened? Synthesis turned the Verilog into logic cells. Place and route found a spot for every cell and wired them up. It tried eight times. Bitstream packed the best one into the file for the chip.

5. **Last three stages: speed and equivalence**

   The other three are checks. Timing asks if we reach 50 MHz. The simulation runs it side by side with your Verilog. And the formal check proves that placing and wiring didn't change the logic.

6. **Read the result line and summary**

   The console says it in one line, Result: VERIFIED. And here are the numbers: up to 294 MHz, with 15 logic cells. That green check mark is what I want to see before I go any further.
