# Start the program and check the tools

Confirm the tools are installed before you start a design.

[Watch the video](https://logicrook.dev/videos/101-first-start/) (1:17)

## Files

This lesson needs no files.

## Steps

1. **Start page: projects left, tools right**

   Before you write any code, let's see if the tools are ready. This is the Start page. Projects and examples are on the left. The card on the right shows what's installed.

2. **Check the green "Toolchain ready" light**

   The short answer is down in the corner. A green dot, and Toolchain ready. All the main tools were found. The card says the same.

3. **Open Toolchain details to inspect tools**

   For the long answer, open Toolchain details. That's a page in Settings, and its first line sums it up.

4. **Synth, router and packer build the image**

   Every chip family needs three tools. The first one turns your code into logic. The second places that logic on the chip and connects it. And the third writes the file a chip can load.

5. **Simulators test code before you build**

   Then there are two simulators, Icarus for Verilog, and GHDL for VHDL. With those you can try a circuit on your computer, long before you build it.

6. **"Optional" is only for extra chip families**

   Scroll down, and you'll see some red crosses. Don't worry about them. These are extra tools for chips like the Cyclone V or the GateMate. If you don't use one, you don't need them.

7. **Run a self-test to check the whole chain**

   Finding the tools is one thing. Do they work together? Under Self-test, choose a family and click Run. It builds a tiny design and checks the result. Passed. So the setup is fine, and you can start on a real design.
