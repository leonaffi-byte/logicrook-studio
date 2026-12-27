# Connect your own Verilog block

Attach a custom Wishbone module and call it from C.

[Watch the video](https://logicrook.dev/videos/705-own-block/) (1:18)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Create a custom Verilog block**

   What if none of the ready blocks does what you need? Then you write your own. Custom, at the bottom of the list. Mine is called adder, because it should add two numbers. You get a file that already works.

2. **Add a sum register at offset 0x10**

   It starts with four registers. I need one more, for the result, and call it sum.

3. **Check the Wishbone bus ports**

   Now the Verilog file. These signals connect the block to the processor. They're the same in every block, so leave them as they are.

4. **Return the sum in Verilog**

   Further down is the place for your own code. There's even a comment that marks it. One line is enough. When the program reads our new register, it gets value plus limit. And save.

5. **Call the block from main.c**

   On the C side, I write the two numbers into the block, and read the sum on the next line. Save that, too.

6. **Compile and run on the virtual board**

   I've compiled it already. So connect the virtual board, and wait for the start. 19 plus 23 is 42. And it wasn't the processor that added them, it was our block.

7. **Test a new input live**

   Is that really calculated? I press plus, which makes the first number one larger. 43. That's good enough for me.
