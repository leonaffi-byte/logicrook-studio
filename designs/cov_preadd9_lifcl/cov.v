// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [7:0] a, c, b; wire [17:0] q = (a + c) * b;
	always @(posedge clk) begin a <= din; c <= {cidx, load, din[3:0]}; b <= {din[3:0], din[7:4]} ^ {c[0], a[6:0]}; dout <= q[17:2] ^ {a, b}; end
endmodule
