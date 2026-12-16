// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [1:0] m [0:4095]; reg [1:0] q; reg [11:0] a = 0;
	always @(posedge clk) begin if (load) m[{a[11:3], cidx}] <= din[1:0]; q <= m[{a[11:8], din}]; a <= a + 1; dout <= {dout[13:0], q}; end
endmodule
