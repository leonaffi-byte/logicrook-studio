// Part matrix design: lp1k cx36, variant a, 19 pins (tests/parts/README.md)
// ISC licence, see LICENSE.
module part_top (input clk, input i0, input i1, input i2, input i3, input i4, input i5, input i6, input i7, input i8, input i9, output o0, output o1, output o2, output o3, output o4, output o5, output o6, output o7);
	reg [9:0] s = 0;
	reg [7:0] q = 0;
	wire [9:0] d = {i9, i8, i7, i6, i5, i4, i3, i2, i1, i0};
	always @(posedge clk) begin
		s <= {s[8:0], s[9]} ^ d;
		q[0] <= q[7] ^ s[0] ^ s[8];
		q[1] <= q[0] ^ s[1] ^ s[9];
		q[2] <= q[1] ^ s[2];
		q[3] <= q[2] ^ s[3];
		q[4] <= q[3] ^ s[4];
		q[5] <= q[4] ^ s[5];
		q[6] <= q[5] ^ s[6];
		q[7] <= q[6] ^ s[7];
	end
	assign o0 = q[0];
	assign o1 = q[1];
	assign o2 = q[2];
	assign o3 = q[3];
	assign o4 = q[4];
	assign o5 = q[5];
	assign o6 = q[6];
	assign o7 = q[7];
endmodule
