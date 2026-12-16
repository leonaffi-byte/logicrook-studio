// TRELLIS_FF by direct instance: REGSET, SRMODE, CEMUX, LSRMUX, CLKMUX, LSRMODE
module top(input clk, input [3:0] d, input ce, lsr, m, output [11:0] q);
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f0 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[0]), .Q(q[0]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("SET")) f1 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[1]), .Q(q[1]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("ASYNC"), .REGSET("RESET")) f2 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[2]), .Q(q[2]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("ASYNC"), .REGSET("SET")) f3 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[3]), .Q(q[3]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("INV"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f4 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[0]), .Q(q[4]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("INV"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f5 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[1]), .Q(q[5]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("1"), .CLKMUX("INV"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f6 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[2]), .Q(q[6]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET"), .LSRMODE("PRLD")) f7 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(m), .M(m), .Q(q[7]));
	TRELLIS_FF #(.GSR("ENABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f8 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[0]), .Q(q[8]));
	TRELLIS_FF #(.GSR("ENABLED"), .CEMUX("1"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("SET")) f9 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[1]), .Q(q[9]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("0"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f10 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[2]), .Q(q[10]));
	TRELLIS_FF #(.GSR("DISABLED"), .CEMUX("CE"), .CLKMUX("CLK"), .LSRMUX("LSR"), .SRMODE("LSR_OVER_CE"), .REGSET("RESET")) f11 (.CLK(clk), .CE(ce), .LSR(lsr), .DI(d[3]), .Q(q[11]));
endmodule
