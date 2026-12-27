# Check and simulate from the terminal

Run lint, simulate a testbench, build and inspect the outputs.

[Watch the video](https://logicrook.dev/videos/902-cli-simulate/) (1:00)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check the Verilog source with lint**

   Before anything else, let's check the code. The command is fpgaflow lint, and then the file. No errors, no warnings.

2. **Simulate the project with its testbench**

   Next, simulate it. I also want to keep the waveform, so I add a file name for that. It found the testbench in the folder and used it. All 32 counter values were right, so it prints PASS.

3. **Keep the waveform when you need to debug**

   And here's that file, demo.vcd. When a test passes, you won't need it. When one fails, open it in Studio and look at the signals.

4. **Build and export into a fresh folder**

   Now the build, with four seeds and a folder for the results. You get the speed, the size and both checks. And the last line is the verdict, Verified.

5. **Inspect the exported results folder**

   In that folder, design.bin is the file for the chip, and flow.json has all the numbers. The rest is logs and netlists, if you want to look closer. Next time, you can put these three commands in a script.
