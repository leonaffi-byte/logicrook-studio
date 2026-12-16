// Testbench of the functional check (scripts/check.sh) for the uart benchmarks: real UART frames on all four channels at each channel's rate (divider 13 + g), with random gaps, so the receivers,
// FIFOs, CRCs and transmitters all work; a reset with a new mode now and then. tx and led are written to trace.txt every cycle from START on (compared by scripts/trace_cmp.py).
`timescale 1ns / 1ps
module tb;
	parameter N = 0, START = 40, CYCLES = 200000, EPOCH = 60000;
	reg clk = 0, rst = 1;
	reg [3:0] rx = 4'hf;
	reg [1:0] mode = 0;
	wire [3:0] tx, led;
	integer cyc = 0, f, g;
	reg [63:0] lfsr = 64'h9e3779b97f4a7c15;
	// a sender per channel
	integer div[0:3], cnt[0:3], gap[0:3], bitn[0:3];
	reg [9:0] sh[0:3];
	uart dut (.clk(clk), .rst(rst), .rx(rx), .mode(mode), .tx(tx), .led(led));
	always #10 clk = ~clk;
	initial begin
		f = $fopen("trace.txt");
		for (g = 0; g < 4; g = g + 1) begin div[g] = 13 + g; cnt[g] = 0; gap[g] = 20 + g; bitn[g] = 0; sh[g] = 10'h3ff; end
	end
	always @(posedge clk) begin
		cyc <= cyc + 1;
		lfsr <= {lfsr[62:0], lfsr[63] ^ lfsr[62] ^ lfsr[60] ^ lfsr[59]};
		if (cyc % EPOCH == 10) rst <= 0;
		if (cyc % EPOCH == 0) begin rst <= 1; mode <= lfsr[1:0]; end
		for (g = 0; g < 4; g = g + 1) begin
			if (rst || cyc % EPOCH > EPOCH - 400) rx[g] <= 1;	// nothing in flight at a reset
			else if (gap[g] > 0) gap[g] = gap[g] - 1;
			else if (cnt[g] > 0) cnt[g] = cnt[g] - 1;
			else if (bitn[g] > 0) begin
				rx[g] <= sh[g][0];
				sh[g] = {1'b1, sh[g][9:1]};
				bitn[g] = bitn[g] - 1;
				cnt[g] = div[g] - 1;
				if (bitn[g] == 0) gap[g] = lfsr[g * 8 +: 7];
			end else begin
				sh[g] = {1'b1, lfsr[g * 8 + 7 +: 8], 1'b0};
				bitn[g] = 10;
			end
		end
		if (cyc >= START) $fdisplay(f, "%0d %b %b", cyc, tx, led);
		if (cyc == CYCLES) begin
			$fclose(f);
			$finish;
		end
	end
endmodule
