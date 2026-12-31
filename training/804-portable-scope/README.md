# Portable 8-probe logic analyzer

Drop ff_scope into any UART board and decode FFS1 captures.

[Watch the video](https://logicrook.dev/videos/804-portable-scope/) (1:39)

## Files

Copy the project from [start](start/) to follow along. [finish](finish/) shows how it looks at the end.

## Steps

1. **Inspect the Basys 3 ff_scope starter**

   The Analyzer page covers iCE40 and ECP5. On Artix-7 or any of the 33 UART boards, use ff_scope, like this 100 MHz Basys 3. Here it keeps 64 pre-trigger samples.

2. **Verify the 267-byte starter capture**

   First, let's test the starter frame. Click Simulate to run the starter testbench over UART. It verifies the FFS1 header, period, 256 samples and XOR checksum, and passes.

3. **Pack eight synchronous probes**

   Now let's load our custom design with a state machine, strobe and busy flag. We pack all eight bits into probes. Keep every probe in the same clock domain as sample_clk.

4. **Match one bit with a trigger mask**

   To catch pulse rising while ignoring other bits, set bit 6 in trigger mask and trigger value. Setting PRE to 32 keeps 32 samples before the strobe and 224 after.

5. **Verify the custom capture in simulation**

   Let's check the custom trigger in simulation. Click Simulate to run the updated testbench over UART. It confirms PRE is 32, pulse rises at sample 32 with count at hex A, and the checksum passes.

6. **Capture a trace on the virtual board**

   Let's record a live trace on Virtual FPGA. With scope_lab.v loaded on Basys 3, run at 100,000 cycles per second. Once the frame arrives, click Save capture and open to decode it.

7. **Inspect the decoded .ffs waveform**

   All 256 samples open with the trigger at 320 ns and probes at hex EA. On hardware, start read_scope.py before programming to catch the power-up frame.
