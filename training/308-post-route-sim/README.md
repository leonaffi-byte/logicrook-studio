# Simulate the routed design

Run your testbench against the placed and routed netlist.

[Watch the video](https://logicrook.dev/videos/308-post-route-sim/) (1:16)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a passing RTL test**

   This counter uses a signal called next_val. Remember that name for later. F5 runs the test, and it passes.

2. **Build the design for a routed netlist**

   But that was your code. What about the circuit that comes out of the build? For that we need a build first. Click Build. It also leaves a description of the finished circuit on the disk.

3. **Switch Simulation from RTL to Post-route**

   On the Simulation page, switch from RTL to Post-route. The testbench stays the same. It won't notice the difference.

4. **Run F5 on the post-route netlist**

   F5 again. This time it runs the finished circuit, with models of the real iCE40 cells. All 17 checks pass here, too.

5. **What changed inside the design**

   What does it look like inside? Under dut there are 141 signals now, and next_val isn't one of them. The tools have rebuilt the logic. Only the ports kept their names.

6. **Functional check, not timing delays**

   One thing this can't tell you is the speed. The count changes right on the clock edge, as if wires took no time. The delays are on the Timing page.

7. **Compare the external ports with RTL**

   Let's compare it with the first run, in decimal. It goes from zero to fifteen and back to zero, same as before. So the inside has changed, and the behavior hasn't.
