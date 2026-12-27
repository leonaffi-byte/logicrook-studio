# Why the second build is so quick

See what gets restored, what reuses synthesis and what reruns.

[Watch the video](https://logicrook.dev/videos/604-reused-results/) (1:11)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Build again with no changes**

   This design has been built once already, and I haven't changed anything. So what does a second build do? It's done before you can blink. Verified build restored.

2. **Check the console and restore time**

   The console says why. Same inputs, same checksums, so it took the saved result. In Reports, the restore took a few milliseconds. The first build needed nine seconds.

3. **Change only the clock target**

   What if only the clock target changes? I set it to 90 MHz and build. The Verilog is still the same, so synthesis is skipped. Only the part after it runs again.

4. **Edit one line of Verilog**

   Now a real change. Line 18 adds, and I turn that plus into a minus. That makes it a different circuit, so the saved one is no use anymore.

5. **Rebuild and watch every stage rerun**

   Build saves the file and starts from the top. This time nothing was reused. Synthesis, all eight placements and both checks ran again, and it still took only seconds.

6. **Force a fresh build with Ctrl+Shift+B**

   The new circuit reaches 116 MHz with 201 logic cells. And if you ever distrust the saved results, Ctrl+Shift+B builds everything from scratch.
