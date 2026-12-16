// DCSC driving eight flip-flops (promoted as a clock anyway) and a logic input
module top(input clk, x, input [1:0] sel, input ms, input [7:0] d, output reg [7:0] q, output y);
	initial q = 0;
	wire g;
	DCSC #(.DCSMODE("POS")) u (.CLK0(clk), .CLK1(x), .SEL0(sel[0]), .SEL1(sel[1]), .MODESEL(ms), .DCSOUT(g));
	always @(posedge g) q <= d ^ {q[6:0], q[7]};
	assign y = g ^ d[0];
endmodule
