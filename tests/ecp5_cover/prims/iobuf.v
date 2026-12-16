// the vendor library's I/O buffers Yosys maps to TRELLIS_IO: IB, IBPU, IBPD, OB, OBZ, OBZPU, OBZPD, BB, BBPU, BBPD
module top(input clk, input [2:0] i, input [6:0] e, inout [2:0] b, output o, output [2:0] z, output reg [5:0] q);
	initial q = 0;
	wire [2:0] ni, nb;
	IB u0 (.I(i[0]), .O(ni[0]));
	IBPU u1 (.I(i[1]), .O(ni[1]));
	IBPD u2 (.I(i[2]), .O(ni[2]));
	OB v0 (.I(e[0] ^ ni[0]), .O(o));
	OBZ v1 (.I(e[1] ^ ni[1]), .T(e[0]), .O(z[0]));
	OBZPU v2 (.I(e[2] ^ ni[2]), .T(e[1]), .O(z[1]));
	OBZPD v3 (.I(e[3] ^ ni[0]), .T(e[2]), .O(z[2]));
	BB w0 (.I(e[4]), .T(e[3]), .O(nb[0]), .B(b[0]));
	BBPU w1 (.I(e[5]), .T(e[4]), .O(nb[1]), .B(b[1]));
	BBPD w2 (.I(e[6]), .T(e[5]), .O(nb[2]), .B(b[2]));
	always @(posedge clk) q <= {nb, ni};
endmodule
