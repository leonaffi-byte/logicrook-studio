// TRELLIS_IO by direct instance: input, output, tristate output with read-back
module top(input clk, input i, input t, input d, output o, inout b, output r, output reg q);
	initial q = 0;
	wire ri, rb, od, en;
	reg rd = 0, rt = 0;
	TRELLIS_IO #(.DIR("INPUT")) u_i (.B(i), .O(ri));
	TRELLIS_IO #(.DIR("OUTPUT")) u_o (.B(o), .I(rd));
	TRELLIS_IO #(.DIR("BIDIR")) u_b (.B(b), .I(rd), .T(rt), .O(rb));
	assign r = rb ^ ri;
	always @(posedge clk) begin rd <= d; rt <= t; q <= ri; end
endmodule
