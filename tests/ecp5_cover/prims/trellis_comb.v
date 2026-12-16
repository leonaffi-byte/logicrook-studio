// TRELLIS_COMB by direct instance: a LUT in LOGIC mode. nextpnr's own cell, in Yosys' cells_sim.v
module top(input clk, input [3:0] a, output z, output reg q);
	initial q = 0;
	wire f;
	TRELLIS_COMB #(.MODE("LOGIC"), .INITVAL(16'h6996)) u (.A(a[0]), .B(a[1]), .C(a[2]), .D(a[3]), .F(f));
	assign z = f;
	always @(posedge clk) q <= f;
endmodule
