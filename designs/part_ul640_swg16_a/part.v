// Part matrix design: ul640 swg16, variant a, 10 pins (tests/parts/README.md)
// ISC licence, see LICENSE.
module part_top (input clk, input i0, input i1, input i2, input i3, output o0, output o1, output o2, output o3, output o4);
	reg [3:0] s = 0;
	reg [4:0] q = 0;
	wire in0;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i0 (.PACKAGEPIN(i0), .DIN0(in0));
	wire in1;
	SB_IO_OD #(.PIN_TYPE(6'b000001)) od_i1 (.PACKAGEPIN(i1), .DIN0(in1));
	wire [3:0] d = {i3, i2, in1, in0};
	reg [2:0] c = 0;
	wire go = &c;
	always @(posedge clk) begin
		c <= c + !go;
		if (!go) begin s <= 0; q <= 0; end else begin
		s <= {s[2:0], s[3]} ^ d;
		q[0] <= q[4] ^ s[0];
		q[1] <= q[0] ^ s[1];
		q[2] <= q[1] ^ s[2];
		q[3] <= q[2] ^ s[3];
		q[4] <= q[3] ^ s[0];
		end
	end
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o0 (.PACKAGEPIN(o0), .DOUT0(q[0]));
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o1 (.PACKAGEPIN(o1), .DOUT0(q[1]));
	assign o2 = q[2];
	SB_IO_OD #(.PIN_TYPE(6'b011001)) od_o3 (.PACKAGEPIN(o3), .DOUT0(q[3]));
	assign o4 = q[4];
endmodule
