# Spartan-7, Zynq-7000 PL and Kintex-7

Retarget Verilog across 7-series parts and check bank limits.

[Watch the video](https://logicrook.dev/videos/1102-series7-families/) (1:56)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Start with a portable chaser on Spartan-7**

   One OpenXC7 setup covers Artix-7, Spartan-7, Zynq-7000 PL and Kintex-7. This project starts on an Arty S7-50 at 12 MHz. Its XDC puts F14 and four LEDs in Bank 15.

2. **Run the self-checking testbench**

   Test the portable chaser first. Click Simulate to run the testbench. It passes the seven-step bounce sequence.

3. **Inspect XC7Z020 and its offline pin list**

   Before moving to PYNQ-Z2, open Target device. All four 7-series families appear here. Search XC7Z020 and use Copy pin list to check pins and banks offline.

4. **Retarget design.cfg and XDC to PYNQ-Z2**

   Now I switch the project to PYNQ-Z2. Here design.cfg sets XC7Z020, CLG400 and 125 MHz. The new XDC puts an 8 ns clock on H16 and four LEDs. Not one line of Verilog changed.

5. **Build the Zynq-7000 PL bitstream**

   I pick one seed for a quick Zynq run. Click Build to synthesize, route with OpenXC7, pack design.bit and verify the routed netlist. Six stages, all green and verified.

6. **Check timing, LUT sites and readback**

   Close the console and open Reports. It's Verified at 313 MHz with 33 physical LUT sites. 58 logical entries fit in 33 sites, and frame readback matched.

7. **Know what Zynq-7000 PL covers**

   Click the chip pill to check one limit. Zynq builds cover programmable logic only. The ARM processor, MIO and DDR need a separate setup.

8. **Check Kintex-7 high-performance banks**

   Kintex-7 is here too. Search XC7K325T. It mixes 1.8 volt high-performance banks with 3.3 volt high-range banks. Standards over 1.8 volts on HP banks fail. Never load trial auto-pin images onto hardware.
