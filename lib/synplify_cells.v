// cells Synplify's Verilog netlist (.vm) uses that nextpnr does not know, mapped to iCE40 primitives
module GND (output Y); assign Y = 1'b0; endmodule
module VCC (output Y); assign Y = 1'b1; endmodule
module SB_RAM256x16 (output [15:0] RDATA, input [7:0] RADDR, input RCLK, input RCLKE, input RE,
		input [7:0] WADDR, input WCLK, input WCLKE, input [15:0] WDATA, input WE, input [15:0] MASK);
	parameter INIT_0 = 256'h0, INIT_1 = 256'h0, INIT_2 = 256'h0, INIT_3 = 256'h0, INIT_4 = 256'h0, INIT_5 = 256'h0,
		INIT_6 = 256'h0, INIT_7 = 256'h0, INIT_8 = 256'h0, INIT_9 = 256'h0, INIT_A = 256'h0, INIT_B = 256'h0,
		INIT_C = 256'h0, INIT_D = 256'h0, INIT_E = 256'h0, INIT_F = 256'h0;
	SB_RAM40_4K #(.READ_MODE(0), .WRITE_MODE(0),
		.INIT_0(INIT_0), .INIT_1(INIT_1), .INIT_2(INIT_2), .INIT_3(INIT_3), .INIT_4(INIT_4), .INIT_5(INIT_5),
		.INIT_6(INIT_6), .INIT_7(INIT_7), .INIT_8(INIT_8), .INIT_9(INIT_9), .INIT_A(INIT_A), .INIT_B(INIT_B),
		.INIT_C(INIT_C), .INIT_D(INIT_D), .INIT_E(INIT_E), .INIT_F(INIT_F)) ram (
		.RDATA(RDATA), .RADDR({3'b0, RADDR}), .RCLK(RCLK), .RCLKE(RCLKE), .RE(RE),
		.WADDR({3'b0, WADDR}), .WCLK(WCLK), .WCLKE(WCLKE), .WDATA(WDATA), .WE(WE), .MASK(MASK));
endmodule
