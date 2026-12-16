// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire [8:0] q; PDPSC16K #(.DATA_WIDTH_W("X9"), .DATA_WIDTH_R("X9"), .OUTREG("USED"), .RESETMODE("SYNC"), .ASYNC_RST_RELEASE("SYNC"), .GSR("DISABLED"), .CSDECODE_W("111"), .CSDECODE_R("111"), .ECC("DISABLED"))
		u(.DI({27'b0, din[0], din}), .ADW({2'b0, cidx, din[7:0], 1'b0}), .ADR({2'b0, din, cidx, 1'b0}), .CLK(clk), .CEW(load), .CER(1'b1), .CSW(3'b111), .CSR(3'b111), .RST(rst), .DO({nc, q}));
	wire [26:0] nc;
	always @(posedge clk) dout <= q;
endmodule
`ifndef SYNTHESIS
module PDPSC16K(input [35:0] DI, input [13:0] ADW, ADR, input CLK, CEW, CER, input [2:0] CSW, CSR, input RST, output [35:0] DO);
	parameter DATA_WIDTH_W = "", DATA_WIDTH_R = "", OUTREG = "", RESETMODE = "", ASYNC_RST_RELEASE = "", GSR = "", CSDECODE_W = "", CSDECODE_R = "", ECC = "";
	reg [8:0] m [0:2047]; reg [8:0] q = 0, r = 0; integer i;
	initial for (i = 0; i < 2048; i = i + 1) m[i] = 0;
	always @(posedge CLK) begin if (CEW) m[ADW[13:3]] <= DI[8:0]; if (CER) begin q <= RST ? 9'd0 : m[ADR[13:3]]; r <= RST ? 9'd0 : q; end end
	assign DO = {27'b0, OUTREG == "USED" ? r : q};
endmodule
`endif
