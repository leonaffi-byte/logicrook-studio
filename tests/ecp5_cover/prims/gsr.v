// GSR: flip-flops with GSR enabled, set and reset, the global reset driven from a pad
module top(input clk, input g, input [1:0] d, output [3:0] q);
	GSR u (.GSR(g));
	TRELLIS_FF #(.GSR("ENABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f0 (.CLK(clk), .CE(1'b1), .LSR(1'b0), .DI(d[0]), .Q(q[0]));
	TRELLIS_FF #(.GSR("ENABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("SET")) f1 (.CLK(clk), .CE(1'b1), .LSR(1'b0), .DI(d[1]), .Q(q[1]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f2 (.CLK(clk), .CE(1'b1), .LSR(1'b0), .DI(d[0]), .Q(q[2]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("SET")) f3 (.CLK(clk), .CE(1'b1), .LSR(1'b0), .DI(d[1]), .Q(q[3]));
endmodule
