# Open a design you already have

Turn an existing folder of Verilog files into a project.

[Watch the video](https://logicrook.dev/videos/105-open-folder/) (1:11)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Click Open folder on the Start page**

   Maybe you already have a folder full of Verilog. Click Open folder, or press Ctrl+O. Find your folder, here it's pwm demo, and confirm with OK.

2. **Check how the Files panel sorts your files**

   Your files stay exactly as they are. The design files are listed under Sources. The testbench was recognized and has its own section.

3. **Set the top module under Build settings**

   There are two modules here, and the program has to know which one is on top. Click into Top, type pwm top, and press Enter. That choice goes into a small settings file.

4. **See the one file added to your folder**

   And that file is the only thing that was added to your folder. Open it, and you'll find four short lines: the chip, the package, the clock and the top module.

5. **Pin the source list in design.cfg**

   Normally, every file under Sources is used. If you have old versions lying around, name the right files yourself, in a line that starts with SRCS, and save. From then on, only these are built.

6. **Run Simulate to check the imported design**

   Now a test, before you touch any code. Simulate runs the testbench that was already in the folder. PASS. The output is high for four of sixteen cycles, as it should be.
