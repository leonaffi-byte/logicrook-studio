# Choose how much to record

Balance the 32-bit limit, sample depth, block RAM and pre-trigger.

[Watch the video](https://logicrook.dev/videos/803-capture-settings/) (1:37)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **The analyzer holds up to 32 probe bits**

   How much can you record? There's a limit, 32 bits at once. Tick and count already take 25 of them, so only seven bits of frame still fit.

2. **Depth and width set the memory cost**

   The other question is how long. The depth is the number of samples. I choose the largest one, on a small board. All of it has to go into the chip's own memory. Debug build shows whether it fits. That takes a few seconds, so let's wait for the answer.

3. **Read the block RAM limit and trim probes**

   It doesn't. We'd need 32 memory blocks, and this chip has 16. So I record less. Eight bits of count are enough, and so are 256 samples.

4. **Set samples before the trigger and connect**

   Then there's the question of what came before the trigger. I want 64 samples of that. The rest comes after it. Now I connect the virtual board, and when it's ready, I press Arm.

5. **Sixty-four samples before the trigger**

   There it is, the trigger at sample 64. In the picture, that's about a quarter of the way. The red line is still from our first attempt.

6. **Raise Before trigger without rebuilding**

   When you're looking for a cause, the time before matters more. So back to Setup, I type 192, and we're still connected. So I only press Arm again.

7. **More history before the trigger**

   Now the trigger is far to the right, and we see a lot more of what led to it. Here, for example, frame changes a while before the pulse.

8. **Confirm the smaller setup fits on the chip**

   One more thing. I try Debug build again, with the smaller settings. Now it fits, in a single memory block. So start small, and add more when you need it.
