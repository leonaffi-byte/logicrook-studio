// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg signed [7:0] a0, b0, a1, b1, a2, b2, a3, b3; reg signed [19:0] s;
	always @(posedge clk) begin a0 <= din; b0 <= {cidx, load, din[3:0]}; a1 <= a0 ^ 8'h5a; b1 <= b0; a2 <= {a1[3:0], a1[7:4]}; b2 <= b1 ^ a0; a3 <= a2; b3 <= b2;
		s <= a0 * b0 + a1 * b1 + a2 * b2 + a3 * b3; dout <= s[19:4] ^ {a3, b3}; end
endmodule
