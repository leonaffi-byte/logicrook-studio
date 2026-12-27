# Work in VHDL

Organize a VHDL package, entity and testbench, check and simulate.

[Watch the video](https://logicrook.dev/videos/207-vhdl-project/) (1:09)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **A VHDL project with a package and an entity**

   In VHDL, shared constants usually go into a package. This project has a counter, a package and a testbench. On line four, the counter pulls the package in.

2. **Check the package and file order in design.cfg**

   The package holds two numbers, a width of four bits and a limit of five. In the file list, the counter comes before the package it needs. Some tools refuse that. Here, the order doesn't matter.

3. **Check syntax with F7 in any file order**

   F7 shows that it works. The files get sorted by what they declare, so timing_pkg goes first, and the check comes back clean.

4. **Review the self-checking VHDL testbench**

   Before we simulate, a look at the testbench. It runs twenty-four clock cycles and expects four pulses. If it counted four, it prints PASS and stops by itself.

5. **Simulate in VHDL-2008 with F5**

   F5 starts the simulation. VHDL was already selected for us. The log says PASS, and the run ends at five hundred eleven nanoseconds.

6. **Confirm the counter in the waveform**

   In the waveform, q counts from zero to five, and pulse fires every time it wraps around. From here on it's the same as in Verilog. Edit, check, simulate.
