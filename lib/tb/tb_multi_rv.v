// Testbench of the functional check (scripts/check.sh): the same stimulus for the RTL and for the routed bitstream
// (icebox_vlog); dout is written to trace.txt every cycle from START on (compared by scripts/trace_cmp.py).
`timescale 1ns / 1ps
module tb;
	parameter N = 2, START = 2000, CYCLES = 50000;
	reg clk = 0, resetn = 0;
	reg [N-1:0] din = 0;
	wire [N-1:0] dout;
	reg [15:0] lfsr = 16'hace1;
	integer cyc = 0, f;
	multi_rv dut (.clk(clk), .resetn(resetn), .din(din), .dout(dout));
	always #10 clk = ~clk;
	initial f = $fopen("trace.txt");
	always @(posedge clk) begin
		cyc <= cyc + 1;
		if (cyc == 10) resetn <= 1;
		lfsr <= {lfsr[14:0], lfsr[15] ^ lfsr[13] ^ lfsr[12] ^ lfsr[10]};
		din <= lfsr[N-1:0];
		if (cyc >= START) $fdisplay(f, "%0d %b", cyc, dout);	// trace_cmp.py: x in the RTL matches anything
		if (cyc == CYCLES) begin
			$fclose(f);
			$finish;
		end
	end
endmodule
