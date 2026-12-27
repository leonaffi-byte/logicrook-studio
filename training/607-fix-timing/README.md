# Fix a design that is too slow

Split a long logic path with a pipeline register to meet timing.

[Watch the video](https://logicrook.dev/videos/607-fix-timing/) (1:32)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Six additions in one clock cycle**

   Here's a design with a problem. It should run at 100 MHz. But look at this, six additions, one after the other, and all of them in a single clock cycle. That's a lot.

2. **Build fails at 59.86 MHz**

   So let's build it. It's a small one, so this doesn't take long. The logic is right, both checks pass. The speed isn't. We get about 60 MHz, and we need a hundred.

3. **Inspect timing to see the bottleneck**

   Now, where does the time go? Inspect timing takes us there. We're almost seven nanoseconds late. And the signal has to pass 26 levels of logic before it reaches a register.

4. **Jump from the path back to the code**

   Further down is the slow path, step by step. This part comes from line 11, our first addition. The small icon opens the code.

5. **Cut the chain with a pipeline register**

   The usual cure is a register in the middle. Each half then gets a clock cycle of its own. This one already stores s3 on every clock. So on line 14, I use the stored value instead of s3.

6. **Rebuild and check the new speed**

   Build again, with the same settings and the same checks. This time, everything is green. Almost 107 MHz, and all it cost us is 16 flip-flops.

7. **Positive slack, one cycle more latency**

   Back to Timing for one last look. The minus has turned into a plus. There is a price, though. The result now comes one clock later, so check that the rest of your design can live with that.
