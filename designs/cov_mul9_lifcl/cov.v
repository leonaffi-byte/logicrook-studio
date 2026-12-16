// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] a0, a1, a2, a3, b0, b1, b2, b3;
	wire [17:0] p0 = a0 * b0, p2 = a2 * b2, p3 = a3 * b3; wire signed [17:0] p1 = $signed(a1) * $signed(b1);
	always @(posedge clk) begin a0 <= {din, load}; a1 <= a0; a2 <= a1; a3 <= a2; b0 <= {cidx, din[5:0]}; b1 <= b0 ^ 9'h0f3; b2 <= b1; b3 <= b2;
		dout <= p0[17:2] ^ p1[15:0] ^ p2[17:2] ^ {p3[7:0], p3[17:10]} ^ {a3[6:0], b3}; end
endmodule
