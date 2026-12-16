// EHXPLLL, all four outputs, settings as ecppll writes them
module top(input clk, input rst, input [3:0] d, output lock, output reg [3:0] q);
	initial q = 0;
	wire op, os, os2, os3;
	(* ICP_CURRENT="12" *) (* LPF_RESISTOR="8" *) (* MFG_ENABLE_FILTEROPAMP="1" *) (* MFG_GMCREF_SEL="2" *)
	EHXPLLL #(.PLLRST_ENA("ENABLED"), .INTFB_WAKE("DISABLED"), .STDBY_ENABLE("DISABLED"), .DPHASE_SOURCE("DISABLED"), .OUTDIVIDER_MUXA("DIVA"), .OUTDIVIDER_MUXB("DIVB"), .OUTDIVIDER_MUXC("DIVC"), .OUTDIVIDER_MUXD("DIVD"),
		.CLKI_DIV(1), .CLKFB_DIV(4), .CLKOP_ENABLE("ENABLED"), .CLKOP_DIV(6), .CLKOP_CPHASE(2), .CLKOP_FPHASE(0), .CLKOS_ENABLE("ENABLED"), .CLKOS_DIV(12), .CLKOS_CPHASE(5), .CLKOS_FPHASE(0),
		.CLKOS2_ENABLE("ENABLED"), .CLKOS2_DIV(24), .CLKOS2_CPHASE(0), .CLKOS2_FPHASE(0), .CLKOS3_ENABLE("ENABLED"), .CLKOS3_DIV(6), .CLKOS3_CPHASE(0), .CLKOS3_FPHASE(0), .FEEDBK_PATH("CLKOP"))
	u (.CLKI(clk), .CLKFB(op), .RST(rst), .STDBY(1'b0), .PHASESEL0(1'b0), .PHASESEL1(1'b0), .PHASEDIR(1'b1), .PHASESTEP(1'b1), .PHASELOADREG(1'b1), .PLLWAKESYNC(1'b0), .ENCLKOP(1'b0), .ENCLKOS(1'b0), .ENCLKOS2(1'b0), .ENCLKOS3(1'b0), .CLKOP(op), .CLKOS(os), .CLKOS2(os2), .CLKOS3(os3), .LOCK(lock));
	always @(posedge op) q[0] <= d[0];
	always @(posedge os) q[1] <= d[1];
	always @(posedge os2) q[2] <= d[2];
	always @(posedge os3) q[3] <= d[3];
endmodule
