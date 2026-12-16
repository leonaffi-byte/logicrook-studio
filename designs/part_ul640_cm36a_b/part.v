// Part matrix design: ul640 cm36a, variant b, 26 pins (tests/parts/README.md)
// ISC licence, see LICENSE.
module part_top (input clk, input i0, input i1, input i2, input i3, input i4, input i5, input i6, input i7, input i8, input i9, input i10, input i11, output o0, output o1, output o2, output o3, output o4, output o5, output o6, output o7, output o8, output o9, output o10, output o11, output o12);
	reg [11:0] s = 0;
	reg [12:0] q = 0;
	wire in0;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i0 (.PACKAGEPIN(i0), .DIN0(in0));
	wire in2;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i2 (.PACKAGEPIN(i2), .DIN0(in2));
	wire [11:0] d = {i11, i10, i9, i8, i7, i6, i5, i4, i3, in2, i1, in0};
	reg [2:0] c = 0;
	wire go = &c;
	always @(posedge clk) begin
		c <= c + !go;
		if (!go) begin s <= 0; q <= 0; end else begin
		s <= {s[10:0], s[11]} ^ d;
		q[0] <= q[12] ^ s[0];
		q[1] <= q[0] ^ s[1];
		q[2] <= q[1] ^ s[2];
		q[3] <= q[2] ^ s[3];
		q[4] <= q[3] ^ s[4];
		q[5] <= q[4] ^ s[5];
		q[6] <= q[5] ^ s[6];
		q[7] <= q[6] ^ s[7];
		q[8] <= q[7] ^ s[8];
		q[9] <= q[8] ^ s[9];
		q[10] <= q[9] ^ s[10];
		q[11] <= q[10] ^ s[11];
		q[12] <= q[11] ^ s[0];
		end
	end
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o0 (.PACKAGEPIN(o0), .DOUT0(q[0]));
	assign o1 = q[1];
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o2 (.PACKAGEPIN(o2), .DOUT0(q[2]));
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o3 (.PACKAGEPIN(o3), .DOUT0(q[3]));
	assign o4 = q[4];
	assign o5 = q[5];
	assign o6 = q[6];
	assign o7 = q[7];
	assign o8 = q[8];
	assign o9 = q[9];
	assign o10 = q[10];
	assign o11 = q[11];
	assign o12 = q[12];
endmodule
