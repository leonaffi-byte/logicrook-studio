# Write a test that checks itself

Check expected outputs in code so a test prints PASS or fails.

[Watch the video](https://logicrook.dev/videos/303-self-checking-test/) (1:13)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Why check outputs in code**

   Here's a small counter that goes from zero to three and starts over. You could look at the waveform after every change, but sooner or later you won't. This test does the looking for you.

2. **Open the self-checking testbench**

   Let's open it. At the top are the signals. Reset starts high. Here the counter is connected, and this line makes a clock of 10 nanoseconds.

3. **Check the reset state with $fatal**

   Now the first check. It waits for the falling edge of the clock, because by then the counter has settled. If the value isn't zero, fatal stops the test right there, with a message.

4. **Check every step and print PASS**

   Then reset goes low, and the loop checks four steps: one, two, three, and back to zero. The test only gets to this line, and prints PASS, if all of that was right.

5. **Press F5 to run the test**

   Press F5. It finds the testbench by itself. Green, Testbench finished. And in the log there's PASS, with all five checks.

6. **Confirm the waveform matches**

   If you still like to see it, here's the waveform, in decimal. Zero during reset, then one, two, three, zero. But from now on, one key tells you if the counter still works.
