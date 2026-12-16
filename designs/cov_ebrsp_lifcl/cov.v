// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [10:0] a = 0; wire [17:0] q;
	always @(posedge clk) begin a <= a + 1; dout <= {q[8:0], q[8:2]}; end
	SP16K #(.DATA_WIDTH("X9"), .OUTREG("BYPASSED"), .RESETMODE("SYNC"), .GSR("DISABLED"), .CSDECODE("010"), .ASYNC_RST_RELEASE("SYNC"), .INIT_DATA("STATIC"),
		.INITVAL_00({16{20'b0_101011010_0_011100101}})) m (.DI({9'd0, din ^ a[7:0], load}), .AD({a[10:8], din, 3'b000}), .CLK(clk), .CE(1'b1), .WE(load),
		.CS({1'b0, cidx[2], 1'b0}), .RST(rst), .DO(q));
endmodule
`ifndef SYNTHESIS
module SP16K(input [17:0] DI, input [13:0] AD, input CLK, CE, WE, input [2:0] CS, input RST, output reg [17:0] DO = 0);
	parameter DATA_WIDTH = "", OUTREG = "", RESETMODE = "", GSR = "", CSDECODE = "", ASYNC_RST_RELEASE = "", INIT_DATA = "";
	parameter [319:0] INITVAL_00 = 0;
	reg [8:0] m [0:2047]; integer i;
	initial for (i = 0; i < 2048; i = i + 1) m[i] = i < 32 ? INITVAL_00[i * 10 +: 9] : 0;
	// X9 only: the port works when CS equals CSDECODE ("010" here); a write keeps DO; the reset clears DO when the port is enabled, as tools/nexus_ebr_sim.v's DP16K port
	wire sel = CE && CS == 3'b010;
	always @(posedge CLK) if (sel) begin if (WE) m[AD[13:3]] <= DI[8:0]; if (RST) DO <= 0; else if (!WE) DO <= {9'd0, m[AD[13:3]]}; end
endmodule
`endif
