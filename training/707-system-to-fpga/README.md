# Test the system and build it

Run the system testbench and build an image for the FPGA.

[Watch the video](https://logicrook.dev/videos/707-system-to-fpga/) (1:06)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Run the system's own simulation test**

   Before this goes into a chip, I'd like to see hardware and program work together. The project has a test for that. I only have to press Simulate.

2. **Read the passing console transcript**

   The test starts the processor and presses the plus key, like we did by hand. The program answers with speed four, and then with five. That's what the test expected, so it passed.

3. **Inspect the bus and UART waveforms**

   And above that are the signals between the processor and its blocks. You'll only need them when something goes wrong.

4. **Build the system for the iCE40HX8K**

   Now for the chip. Build FPGA takes almost three minutes here, so I've sped it up. The program is built in, so it starts by itself later.

5. **Check the verified build report**

   That looks good. It's verified. We need 12 megahertz, and it could do 79. The simulation and the formal check passed as well.

6. **Check logic cells and block RAM used**

   How much room is left? The computer takes less than half of the logic, and about two thirds of the memory blocks. So there's still space for a few blocks of your own.
