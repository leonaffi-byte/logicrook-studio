# Add a register of your own

Expose a hardware register to C, write it and read it back.

[Watch the video](https://logicrook.dev/videos/703-add-register/) (1:00)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Add a register to the fade block**

   How does a number get from your C program into your Verilog? Through a register. I add one to the fade block, and call it tag. It gets the next free address.

2. **Match the same offset in fade.v**

   The hardware has to know about it as well, and that part is up to you. I've already added it here. One line for reading, and one for writing.

3. **Check the generated name in system.h**

   For the C side, there's nothing to do. This header is written for you, and the new register is in it. The name is FADE_TAG.

4. **Write and read the register in main.c**

   Now the program. I write 42 into the register, read it back and print it. And save.

5. **Compile against the updated header**

   Then Compile. If I had misspelled the name, I'd find out now. It fits, with a lot of room left.

6. **Run and verify the round trip**

   Now I connect the virtual board, and it starts with the new hardware. Tag 42. So the number went into the Verilog and came back again.
