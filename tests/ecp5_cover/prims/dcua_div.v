// DCUA: a SerDes channel, reference clock from EXTREFB, PCS clock through PCSCLKDIV and a clock buffer
// device: um-25k CABGA381
module top(input clk, input refp, refn, input rst, input [7:0] d, output reg [7:0] q, output [1:0] lol, output reg [1:0] r);
	initial begin q = 0; r = 0; end
	wire rc, txc, rxc, cdiv1, g; wire [23:0] rd;
	(* LOC = "EXTREF0" *) EXTREFB #(.REFCK_PWDNB("0b1"), .REFCK_RTERM("0b1"), .REFCK_DCBIAS_EN("0b0")) x (.REFCLKP(refp), .REFCLKN(refn), .REFCLKO(rc));
	(* LOC = "DCU0" *) DCUA #(.D_MACROPDB("0b1"), .D_IB_PWDNB("0b1"), .D_TXPLL_PWDNB("0b1"), .D_REFCK_MODE("0b001"), .D_TX_MAX_RATE("2.5"), .D_TX_VCO_CK_DIV("0b000"), .D_BITCLK_LOCAL_EN("0b1"), .CH0_UC_MODE("0b1"), .CH0_PCIE_MODE("0b0"), .CH0_RX_GEAR_MODE("0b0"), .CH0_TX_GEAR_MODE("0b0")) u (
		.D_REFCLKI(rc), .D_FFC_MACRO_RST(rst), .D_FFC_DUAL_RST(rst), .D_FFC_TRST(rst),
		.CH0_FFC_RRST(rst), .CH0_FFC_LANE_TX_RST(rst), .CH0_FFC_LANE_RX_RST(rst), .CH0_FF_TXI_CLK(txc), .CH0_FF_RXI_CLK(rxc), .CH0_FF_TX_D_0(d[0]), .CH0_FF_TX_D_1(d[1]), .CH0_FF_TX_D_2(d[2]), .CH0_FF_TX_D_3(d[3]), .CH0_FF_TX_D_4(d[4]), .CH0_FF_TX_D_5(d[5]), .CH0_FF_TX_D_6(d[6]), .CH0_FF_TX_D_7(d[7]),
		.CH0_FF_RX_D_0(rd[0]), .CH0_FF_RX_D_1(rd[1]), .CH0_FF_RX_D_2(rd[2]), .CH0_FF_RX_D_3(rd[3]), .CH0_FF_RX_D_4(rd[4]), .CH0_FF_RX_D_5(rd[5]), .CH0_FF_RX_D_6(rd[6]), .CH0_FF_RX_D_7(rd[7]),
		.CH0_FF_TX_PCLK(txc), .CH0_FF_RX_PCLK(rxc), .D_FFS_PLOL(lol[0]), .CH0_FFS_RLOL(lol[1]));
	PCSCLKDIV #(.GSR("DISABLED")) dv (.CLKI(txc), .RST(rst), .SEL2(1'b0), .SEL1(1'b0), .SEL0(1'b0), .CDIV1(cdiv1));
	DCCA b (.CLKI(cdiv1), .CE(1'b1), .CLKO(g));
	always @(posedge rxc) q <= rd[7:0];
	always @(posedge g) r <= lol;
endmodule
