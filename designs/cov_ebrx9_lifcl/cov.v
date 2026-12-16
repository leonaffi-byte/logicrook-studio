// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] m [0:1023]; reg [8:0] q; reg [9:0] a = 0; integer i;
	initial for (i = 0; i < 1024; i = i + 1) m[i] = (i * 37) ^ 9'h155;
	always @(posedge clk) begin if (load) m[{a[9:3], cidx}] <= {din[0], din}; q <= m[{a[9:8], din}]; a <= a + 1; dout <= {dout[6:0], q}; end
endmodule
