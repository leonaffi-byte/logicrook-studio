# Check an image before you use it

Inspect bitstream size, target, checksum and verification status.

[Watch the video](https://logicrook.dev/videos/612-program-page/) (1:13)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Check the file name, size and target**

   Before a file goes into a chip, I take a minute for the Program page. Here's the name of the file and its size. And it says what it was built for. That should be exactly the chip on your board.

2. **Match the SHA-256 checksum**

   This long number is the fingerprint of the file. The same number is in the report, so you can tell whether the two belong together.

3. **Confirm every verification row is green**

   The report also has something this page doesn't show. The three checks, and they all passed. Here's the fingerprint again. It's the same one.

4. **Turn off one check to see the warning**

   What would it look like if a check was missing? Let's try. In the editor, I switch off the formal check.

5. **Rebuild and read Not fully verified**

   Then I build again. Everything else is still checked, so it takes a few seconds. And now it says Not fully verified. The file is there, but one of the checks was never done.

6. **Spot the warning on the Program page**

   Back on the Program page, everything looks the same at first. But there's a warning in the menu, and another one at the bottom. Don't miss those.

7. **No board is connected or written here**

   I'll stop here, before the programmer, because I have no board connected. The software can't see your wiring. So check the voltage and the pins yourself before you go on.
