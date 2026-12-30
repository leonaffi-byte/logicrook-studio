# Portable 8-probe logic analyzer (`ff_scope`)

Drop the portable `ff_scope` module into any UART-equipped FPGA board, customize its 8 probes and bit-mask trigger, and decode the 267-byte `FFS1` capture frame.

Status: Planned & scripted (ready to record — video not yet published). Target length: 1:45.

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Commands referenced

```powershell
# Simulate the starter or customized analyzer testbench
fpgaflow sim scope_lab

# Capture a live FFS1 frame from a serial port (requires pySerial; physical hardware unverified)
python scripts/read_scope.py --port COM4 --check-demo basys3 trace.ffs

# Decode an already recorded binary UART capture
python scripts/read_scope.py --raw capture.bin trace.ffs
```

## Steps

1. **When to use ff_scope instead of the Analyzer page**

   The live Analyzer page works on iCE40 and ECP5 without editing your HDL. When you target another family — such as a Digilent Basys 3 on Artix-7 or a Sipeed Tang Nano 9K on Gowin — LogicRook gives you a portable alternative: the single-clock, eight-probe `ff_scope` module, which works on all 33 UART-capable board presets.

2. **Inspect the Basys 3 Logic analyzer starter**

   Open the starter project from `start/scope_lab`. It targets the Digilent Basys 3 (`XC7A35T`, `CPG236`, 100 MHz) with clock on `W5`, 16 LEDs on `U16` through `L1`, and `uart_tx` on `A18`. Inside `scope_lab.v`, `ff_scope` is instantiated with `PRE=64` pre-trigger samples, `PERIOD_PS=10000` for the 100 MHz clock, and `CLKS_PER_BIT=868` for 115200 baud 8N1.

3. **Run the starter testbench to check the 267-byte FFS1 frame**

   Press **F5** to run `tb_scope_lab.v`. The testbench overrides `CLKS_PER_BIT` to 8 so simulation finishes quickly, receives all 267 bytes over `uart_tx`, verifies the `"FFS1"` header, `PRE=64`, zero overrun, the 10,000 ps period, all 256 counter samples from `0x10` through `0x0F`, and the final XOR checksum byte.

4. **Connect your own 8 synchronous probes**

   In `finish/scope_lab/scope_lab.v`, replace the bare counter with a small state machine and strobe generator, then pack eight synchronous signals into `probes`: `{busy_flag, pulse, state, count}`. Keep every probed signal in the same clock domain as `sample_clk`.

5. **Use trigger_mask and trigger_value for wildcard matching**

   To catch the `pulse` strobe on bit 6 regardless of the other seven bits, set `trigger_mask` to `8'b0100_0000` and `trigger_value` to `8'b0100_0000`. A `1` in the mask compares that bit; a `0` ignores it. Lower `PRE` to `32` so you keep 32 samples before the strobe and 224 samples after it.

6. **Verify the custom capture in simulation**

   Press **F5** on `finish/scope_lab`. The updated testbench checks the `"FFS1"` header, confirms `PRE=32` and zero overrun, verifies that bit 6 (`pulse`) is low at sample 31 and goes high at sample 32 with `count == 4'hA`, and verifies the XOR checksum.

7. **Read captures into Studio's waveform viewer**

   On the Virtual FPGA panel, run at 100,000 cycles/s and click **Save capture and open** to save a `.ffs` trace and inspect it in the waveform viewer. For a bench trial on real hardware, start `python scripts/read_scope.py --port COM4 trace.ffs` before programming — drop `--check-demo` once you change the probes from the stock counter. The same `ff_scope.v` drops straight onto a Tang Nano 9K (`PERIOD_PS=37037`, `CLKS_PER_BIT=234`) or any other UART preset.
