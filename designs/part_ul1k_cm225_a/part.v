// Part matrix design: ul1k cm225, variant a, 34 pins (tests/parts/README.md)
// ISC licence, see LICENSE.
module part_top (input clk, input i0, input i1, input i2, input i3, input i4, input i5, input i6, input i7, input i8, input i9, input i10, input i11, input i12, input i13, input i14, input i15, output o0, output o1, output o2, output o3, output o4, output o5, output o6, output o7, output o8, output o9, output o10, output o11, output o12, output o13, output o14, output o15, output o16);
	reg [15:0] s = 0;
	reg [16:0] q = 0;
	wire in5;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i5 (.PACKAGEPIN(i5), .DIN0(in5));
	wire [15:0] d = {i15, i14, i13, i12, i11, i10, i9, i8, i7, i6, in5, i4, i3, i2, i1, i0};
	reg [2:0] c = 0;
	wire go = &c;
	always @(posedge clk) begin
		c <= c + !go;
		if (!go) begin s <= 0; q <= 0; end else begin
		s <= {s[14:0], s[15]} ^ d;
		q[0] <= q[16] ^ s[0];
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
		q[12] <= q[11] ^ s[12];
		q[13] <= q[12] ^ s[13];
		q[14] <= q[13] ^ s[14];
		q[15] <= q[14] ^ s[15];
		q[16] <= q[15] ^ s[0];
		end
	end
	assign o0 = q[0];
	assign o1 = q[1];
	assign o2 = q[2];
	assign o3 = q[3];
	assign o4 = q[4];
	assign o5 = q[5];
	assign o6 = q[6];
	assign o7 = q[7];
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o8 (.PACKAGEPIN(o8), .DOUT0(q[8]));
	assign o9 = q[9];
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o10 (.PACKAGEPIN(o10), .DOUT0(q[10]));
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o11 (.PACKAGEPIN(o11), .DOUT0(q[11]));
	assign o12 = q[12];
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o13 (.PACKAGEPIN(o13), .DOUT0(q[13]));
	assign o14 = q[14];
	assign o15 = q[15];
	assign o16 = q[16];
endmodule
