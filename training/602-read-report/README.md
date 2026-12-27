# Read the build report

Understand resources, speed and Verified versus Unverified.

[Watch the video](https://logicrook.dev/videos/602-read-report/) (1:22)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with the verdict and clock speed**

   After a build, open Reports. Verified means three things went well, the timing and both checks. Next to it is the speed. We asked for 50 MHz, and this design could run at 371.

2. **Read the three verification rows**

   Here are those three again, one per row. The simulation compared 2,000 clock cycles with your Verilog and found no difference. The formal check covers every input and every state, and it passed as well.

3. **Know what Verified does not cover**

   But don't read too much into that word. The speed comes from a model of the chip. Nobody has measured a real board. And if your Verilog does the wrong thing, a verified build does exactly the same wrong thing.

4. **Check logic cells, pins and block RAM**

   Next, how full is the chip? We use 37 of 1,280 logic cells, that's two percent. Look at the other bars too, because one of them may fill up first. Here it's 19 pins and one of 16 memory blocks.

5. **Turn off a check and rebuild**

   Let's see the other verdict. In Build settings, I switch off the formal check, and build again. When it's done, we go back to Reports.

6. **Read the Unverified verdict**

   Unverified. The file is there and the timing is fine, but the formal check says Not run. The design may well be good. We don't know yet. So switch the check back on before you rely on the result.
