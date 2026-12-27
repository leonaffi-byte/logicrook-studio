# Generate a testbench

Build a starter testbench for any module and drive real inputs.

[Watch the video](https://logicrook.dev/videos/302-generate-testbench/) (1:26)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a module to test**

   This module makes a pulse, and duty sets how wide it is. The output is high while a counter is below that number. With random inputs you'd never see that clearly, so we want our own test.

2. **Click Testbench in the editor bar**

   Half of a testbench is always the same. Click Testbench, and you don't have to type that half. Here it is in a new tab, with every port of our module connected.

3. **Clock, signals and the module instance**

   Let's read it from the top. The inputs are variables the test can change, and the output is a wire. This line makes a 50 MHz clock. And here's our module. It's named dut, short for device under test.

4. **Reset and the stimulus loop**

   Below that is the test itself. Reset stays on for four clock edges. After that, a loop puts a new random number on duty with every clock, 128 times.

5. **Replace random input with two duty values**

   That's the part we want to change. Instead of a random number, duty should be four at first, and twelve from cycle 64 on.

6. **Press F5 and save the testbench**

   F5 runs it. The file is new, so you're asked where to save it. I call it tb_pwm.v and put it in the project folder. The simulation starts by itself.

7. **Watch the pulses widen in the waveform**

   I close the console and switch the numbers to decimal. Duty is four, and then twelve. The pulses follow. At first they fill a quarter of the time, and later three quarters.
