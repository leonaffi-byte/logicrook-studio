# MachXO2 and Nexus chips

Build one design for both families and see what differs.

[Watch the video](https://logicrook.dev/videos/1004-machxo-nexus/) (1:34)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a small counter on MachXO2**

   MachXO2 and Nexus are two more families from Lattice. I'll build the same counter for both, first for this small MachXO2. It's only a trial, so I let the program choose the pins.

2. **Build the counter for MachXO2**

   Then I press Build. It goes from synthesis to the finished bitstream and checks the result on the way. Six stages, all green. This one took six seconds.

3. **Read the MachXO2 report and outputs**

   Now I close the console and open the report. It's verified, with plenty of speed to spare, and the counter takes 14 LUTs. There are two files for the chip. One is the bitstream, the other holds the same settings as text you can read.

4. **Switch the target to a Nexus chip**

   And now the other chip. I click the name up here and search for a CrossLink-NX. That's one of the Nexus chips. The package is fine for me, so I click Use device.

5. **Build the same counter for Nexus**

   I don't touch the Verilog at all. Build again. It's the same six stages, only with the tools for this family. It's a much bigger chip, and this time it took eighteen seconds.

6. **Check what is special in the Nexus report**

   And what does this report say? Verified again. 753 MHz sounds like a lot, but that's a tiny counter. A real design won't get near it. The bitstream has grown to almost 800 KB, and the text file uses another format.

7. **Compare both builds in History**

   One warning, though. The program chose these pins, so don't load either file onto a board. In History you see both builds next to each other. One counter, two chips.
