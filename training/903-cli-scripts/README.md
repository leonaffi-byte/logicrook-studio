# Use builds in your own scripts

Check build exit codes so a script stops on failed runs.

[Watch the video](https://logicrook.dev/videos/903-cli-scripts/) (1:02)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **A five-line script to gate builds**

   If a script starts your builds, it needs to know how they ended. You don't have to search the log for that. This one runs a build and remembers the exit code. If it isn't zero, the script stops.

2. **Exit code 0 means verified**

   First, a project that works. All the checks passed, and the code is zero. So zero really means verified. Finished isn't enough.

3. **Exit code 3 means built but unverified**

   What if I leave out a check? This time, I skip the formal one. There is a bitstream, but it's marked as not fully verified. And the code is three. Your script can treat that as a warning, or as a stop.

4. **Exit code 1 stops on a timing miss**

   Now something that can't work, 500 MHz on this small chip. Not even close. The code is one, and our script stops right there.

5. **Fix the target and get exit 0**

   With a hundred megahertz, it should be fine. There are two more codes, by the way. Two means a wrong input, and four means that a tool had a problem. The speed is reached, and we're back at zero.
