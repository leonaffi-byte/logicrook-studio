# Create your first project

Start a board project from a template and check the created files.

[Watch the video](https://logicrook.dev/videos/103-first-project/) (1:22)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Open New project from the Start page**

   Starting with a new board often means digging through its documents for the chip, the clock and the pins. Click New project, or press Ctrl+N. If your board is in this list, that part is already done.

2. **Name the project and pick a board**

   First a name. I'll call it led counter. Then the board. We take the iCEBreaker, and the chip and its 12 MHz clock come with it.

3. **Pick a template, language and check the path**

   Further down, choose a starting point. The binary counter is a good one, and we stay with Verilog. This line shows where the folder goes. Then click Create project.

4. **Four files appear in the Files panel**

   And here it is. Four files: the design, a test for it, the pins, and the settings. All four are open as tabs.

5. **Inspect the counter code and board pin file**

   The design is a counter that shows its value on two LEDs. The next tab is more interesting. It ties the clock and both LEDs to the right pins of this board, so you don't have to look them up.

6. **Check the testbench and design.cfg**

   Then there's the test. It goes through all four values of the counter and prints PASS if they're right. The last tab holds the chip, the package, the top module and the clock.

7. **Run Simulate to verify the new project**

   Let's see if it works before we change anything. Click Simulate. The log says PASS, and in the waveform above it you can watch the counter go up.
