# Build a small RISC-V computer

Create a RISC-V system and run it on the virtual board.

[Watch the video](https://logicrook.dev/videos/701-first-system/) (1:20)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Start a new project for the HX8K board**

   Some things are easier to write in C than in Verilog. So let's put a small computer on the chip. New project, and I search for the HX8K board. That's a small one with eight LEDs.

2. **Choose the System template**

   The template is called System. It comes with a processor and one example block. I give it a name and create it.

3. **Check the processor, memory and blocks**

   And there's our computer. A small RISC-V processor, with eight kilobytes of memory. The table shows what's connected to it. A console for text, and a block called fade that dims the LEDs.

4. **See what the fade block exposes**

   On the right are the details. Fade is a normal Verilog file, so you can open it. The program talks to it through these two registers, speed and level.

5. **Connect to the virtual board**

   A first program is included. I leave it on Virtual board and press Connect. After a moment, the processor starts, and here's its first line.

6. **Send a key over the serial console**

   It listens, too. I click down here and press plus. The program got the key, and the speed goes from four to five.

7. **Open the virtual board view**

   And the LEDs? They're under Show board. This all runs in slow motion, because every single clock is simulated. A real board would be a lot quicker.
