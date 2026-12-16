// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire [17:0] doa, dob; reg [9:0] a = 0;
	wire [9:0] aa = {a[9:3], cidx}, ab = {a[3:0], din[5:0]};
	DP16K #(.DATA_WIDTH_A("X9"), .DATA_WIDTH_B("X9"), .OUTREG_A("BYPASSED"), .OUTREG_B("BYPASSED"), .RESETMODE_A("SYNC"), .RESETMODE_B("SYNC"), .GSR("DISABLED"), .ASYNC_RST_RELEASE_A("SYNC"), .ASYNC_RST_RELEASE_B("SYNC"), .CSDECODE_A("111"), .CSDECODE_B("111"))
		u(.DIA({9'b0, din[0], din}), .DIB({9'b0, din, din[1]}), .ADA({1'b0, aa, 3'b0}), .ADB({1'b0, ab, 3'b0}), .CLKA(clk), .CLKB(clk), .CEA(1'b1), .CEB(din[6]), .WEA(load), .WEB(din[7]), .CSA(3'b111), .CSB(3'b111), .RSTA(1'b0), .RSTB(rst), .DOA(doa), .DOB(dob));
	always @(posedge clk) begin a <= a + 1; dout <= {doa[7:0], dob[7:0]}; end
endmodule
`ifndef SYNTHESIS
module DP16K(input [17:0] DIA, DIB, input [13:0] ADA, ADB, input CLKA, CLKB, CEA, CEB, WEA, WEB, input [2:0] CSA, CSB, input RSTA, RSTB, output reg [17:0] DOA, DOB);
	parameter DATA_WIDTH_A = "", DATA_WIDTH_B = "", OUTREG_A = "", OUTREG_B = "", RESETMODE_A = "", RESETMODE_B = "", GSR = "", ASYNC_RST_RELEASE_A = "", ASYNC_RST_RELEASE_B = "", CSDECODE_A = "", CSDECODE_B = "";
	reg [8:0] m [0:2047]; integer i;
	initial begin DOA = 0; DOB = 0; for (i = 0; i < 2048; i = i + 1) m[i] = 0; end
	always @(posedge CLKA) if (CEA) begin if (WEA) m[ADA[13:3]] <= DIA[8:0]; if (RSTA) DOA <= 0; else if (!WEA) DOA <= m[ADA[13:3]]; end
	always @(posedge CLKB) if (CEB) begin if (WEB) m[ADB[13:3]] <= DIB[8:0]; if (RSTB) DOB <= 0; else if (!WEB) DOB <= m[ADB[13:3]]; end
endmodule
`endif
