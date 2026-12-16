// SEDGA: not in Yosys' cells_bb.v (lib/ecp5/cells_extra_bb.v); nextpnr writes it with patches/nextpnr-ecp5/fix-dlldeld-sedga.patch
module top(input clk, input en, st, fe, output reg [2:0] q);
	initial q = 0;
	wire a, b, c;
	SEDGA #(.SED_CLK_FREQ("19.4"), .CHECKALWAYS("ENABLED")) u (.SEDENABLE(en), .SEDSTART(st), .SEDFRCERR(fe), .SEDDONE(a), .SEDINPROG(b), .SEDERR(c));
	always @(posedge clk) q <= {a, b, c};
endmodule
