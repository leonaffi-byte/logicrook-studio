# Read an error and fix it

Use F7 and Problems to catch syntax errors and hidden warnings.

[Watch the video](https://logicrook.dev/videos/204-fix-error/) (1:11)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check syntax with F7 before you build**

   Waiting for a build that stops at a typo is annoying, so I press F7 first. Two errors and a warning this time. Always start with the first one. The rest is often only an echo of it.

2. **Click the error to jump to line 13**

   A click on the file link takes us to line thirteen. The message is about pulse_cnt. Strange, because this line looks fine.

3. **Check the line above for the real mistake**

   When that happens, look one line up. Line twelve has no semicolon, so the checker read both lines as one. Add it, and save with Ctrl+S.

4. **Check again: only the warning remains**

   I save the file and press F7 again. Both errors are gone, so it really was one mistake. The warning is still here. It won't stop a build, but it says a number was cut to four bits, and that's rarely what you wanted.

5. **Jump to the warning and fix the width**

   Click it, and we're on line sixteen. Four bits only count to fifteen, so ninety-nine silently turned into three. With eight bits the number fits. Change it and save.

6. **Confirm zero errors and zero warnings**

   One last F7, to be on the safe side. Zero errors, zero warnings, and the marks beside the code are gone too. Finding that mistake later, in a circuit that counts wrong, can take an evening.
