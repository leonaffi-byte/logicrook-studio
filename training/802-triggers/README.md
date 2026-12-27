# Wait for the right moment

Combine edge and bus triggers without rebuilding the design.

[Watch the video](https://logicrook.dev/videos/802-triggers/) (1:26)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with the analyzer connected**

   A design runs through millions of clocks, and you want to see one of them. So the trigger matters. I'm already connected to the virtual board, with three signals to watch.

2. **Trigger on a rising edge**

   Let's begin with something simple. Strobe is a single wire, so I choose Rising edge. Then Arm. And here comes the recording.

3. **Inspect the edge trigger**

   I zoom in on the trigger. There's strobe, going high. But this is only the first one that came along, and maybe not the one you need.

4. **Match a bus range with x**

   Let's wait for a number instead. Back to Setup. We're still connected, nothing has to be built again. In count I type 0x6x. The x at the end means that any digit will do.

5. **Arm again without rebuilding**

   Arm once more. The recorder is already in there, so this only takes a moment. It stops at 60, the first number that fits. Strobe is low there, and that's fine, because we didn't ask for it.

6. **Combine two conditions on the same clock**

   Now I want both. Back to Setup again. The number stays, and strobe gets its rising edge back. Both have to be true on the same clock.

7. **Both conditions match at 68**

   So let's arm it, and see if that finds the right one. This time it passes 60 and the next few, and stops at 68, where strobe goes high as well. That's the moment I was looking for.
