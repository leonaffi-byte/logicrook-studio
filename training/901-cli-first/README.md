# First steps in the terminal

Check your CLI tools, search boards and create a starter project.

[Watch the video](https://logicrook.dev/videos/901-cli-first/) (1:06)

## Files

You begin in the program itself. [finish](finish/) shows the project at the end.

## Steps

1. **Check that fpgaflow is on your path**

   Everything here also works without a window, which is handy for scripts. The command is called fpgaflow, and I ask for its version first. If you get an answer like this, it's installed.

2. **Run doctor to check tools and chip data**

   Next, fpgaflow doctor looks at the tools behind it. These should all say OK. A few others say missing, but they're optional, and only some chips need them. At the bottom is the chip data, all installed.

3. **Search supported boards by chip family**

   Now let's find a board. I list them all and keep only the iCE40 ones. The first column is the short name you'll need. We take icestick, which has a 12 MHz clock.

4. **Create a project from a board preset**

   To get a project for it, I give the board, a name for the folder, and a template to start from. One line, and the project is there.

5. **Inspect the generated project files**

   What did we get? A pin file, a counter in Verilog, the settings, and a testbench.

6. **Read design.cfg for chip and clock**

   The settings are plain text. There's the chip, its package, the top module and the clock. Studio reads the same file, so you can switch between the two whenever you like.
