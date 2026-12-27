# Fill a memory from a file

Load hex data, edit words, copy the snippet and simulate.

[Watch the video](https://logicrook.dev/videos/508-memory-file/) (0:55)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Load an existing hex file into Memory**

   A memory in your design often needs some data to start with, a table, for example. I already have a file like that, so I load it here. Sixteen words, with sixteen bits each.

2. **Edit a single word in the hex grid**

   The first word is selected. I type a new value and press Enter. And there it is in the table. A55A is easy to spot later.

3. **Copy Verilog and add the file to the project**

   Copy Verilog gives you the lines that load the file, so you don't have to type them. Then I add the file to the project, because the simulation and the build have to find it.

4. **Check the matching readmemh line in Verilog**

   Here's the design that uses it. The file name has to be exactly the same. If it's wrong, the memory stays empty. And this part reads one word with every clock.

5. **Simulate and verify the first values**

   I press F5 to simulate. After the reset, the first word comes out, our A55A. And then the rest of the file, in the right order.
