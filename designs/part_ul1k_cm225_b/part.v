// Part matrix design: ul1k cm225, variant b, 34 pins (tests/parts/README.md)
// ISC licence, see LICENSE.
module part_top (input clk, input i0, input i1, input i2, input i3, input i4, input i5, input i6, input i7, input i8, input i9, input i10, input i11, input i12, input i13, input i14, input i15, input i16, output o0, output o1, output o2, output o3, output o4, output o5, output o6, output o7, output o8, output o9, output o10, output o11, output o12, output o13, output o14, output o15);
	reg [16:0] s = 0;
	reg [15:0] q = 0;
	wire in8;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i8 (.PACKAGEPIN(i8), .DIN0(in8));
	wire in10;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i10 (.PACKAGEPIN(i10), .DIN0(in10));
	wire in11;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i11 (.PACKAGEPIN(i11), .DIN0(in11));
	wire in13;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i13 (.PACKAGEPIN(i13), .DIN0(in13));
	wire [16:0] d = {i16, i15, i14, in13, i12, in11, in10, i9, in8, i7, i6, i5, i4, i3, i2, i1, i0};
	reg [2:0] c = 0;
	wire go = &c;
	always @(posedge clk) begin
		c <= c + !go;
		if (!go) begin s <= 0; q <= 0; end else begin
		s <= {s[15:0], s[16]} ^ d;
		q[0] <= q[15] ^ s[0] ^ s[16];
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
		end
	end
	assign o0 = q[0];
	assign o1 = q[1];
	assign o2 = q[2];
	assign o3 = q[3];
	assign o4 = q[4];
	assign o5 = q[5];
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o6 (.PACKAGEPIN(o6), .DOUT0(q[6]));
	assign o7 = q[7];
	assign o8 = q[8];
	assign o9 = q[9];
	assign o10 = q[10];
	assign o11 = q[11];
	assign o12 = q[12];
	assign o13 = q[13];
	assign o14 = q[14];
	assign o15 = q[15];
endmodule
