// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [3:0] m [0:2047]; reg [3:0] q; reg [10:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[10:3], cidx}] <= din[3:0]; q <= m[{a[10:8], din}]; a <= a + 1; dout <= {dout[11:0], q}; end
endmodule
