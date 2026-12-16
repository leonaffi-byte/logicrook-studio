// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [17:0] m [0:511]; reg [17:0] q; reg [8:0] a = 0; integer i;
	initial for (i = 0; i < 512; i = i + 1) m[i] = (i * 1021) ^ 18'h15555;
	always @(posedge clk) begin if (load) m[{a[8:3], cidx}] <= {din, din, din[1:0]}; q <= m[{a[8], din}]; a <= a + 1; dout <= q[15:0] ^ {q[17:16], 14'b0}; end
endmodule
