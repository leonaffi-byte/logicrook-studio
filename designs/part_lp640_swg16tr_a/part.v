// Part matrix design: lp640 swg16tr, variant a, 10 pins (tests/parts/README.md)
// ISC licence, see LICENSE.
module part_top (input clk, input i0, input i1, input i2, input i3, output o0, output o1, output o2, output o3, output o4);
	reg [3:0] s = 0;
	reg [4:0] q = 0;
	wire [3:0] d = {i3, i2, i1, i0};
	always @(posedge clk) begin
		s <= {s[2:0], s[3]} ^ d;
		q[0] <= q[4] ^ s[0];
		q[1] <= q[0] ^ s[1];
		q[2] <= q[1] ^ s[2];
		q[3] <= q[2] ^ s[3];
		q[4] <= q[3] ^ s[0];
	end
	assign o0 = q[0];
	assign o1 = q[1];
	assign o2 = q[2];
	assign o3 = q[3];
	assign o4 = q[4];
endmodule
