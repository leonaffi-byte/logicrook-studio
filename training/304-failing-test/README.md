# When a test fails

Read a failure line, find the moment in the waveform, and fix it.

[Watch the video](https://logicrook.dev/videos/304-failing-test/) (1:01)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Run the test on a decade counter**

   This counter should go from zero to nine and then start over. F5 runs its test.

2. **Read the red failure line**

   That didn't go well. The badge is red. But the log tells us where to look. At 100 nanoseconds, the test expected a nine and got a zero.

3. **Jump to the failing time in the waveform**

   So let's go there. I close the console and switch the numbers to decimal. Then I click near 100 nanoseconds, and the cursor marks the spot.

4. **Spot the off-by-one in the wave**

   Now look at what came before. Six, seven, eight, zero. The nine is missing. It started over one step too early.

5. **Find the mistake in the source**

   Back to the code. Line 9 decides when to start over, and there's the mistake. It compares with eight.

6. **Fix the limit and save**

   Make it a nine, and save with Ctrl+S. One character. These bugs are always small once you've found them.

7. **Run F5 again and see PASS**

   F5 again. The badge is green, the log says PASS, and now there's a nine before the zero.
