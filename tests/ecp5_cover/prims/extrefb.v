// EXTREFB: SerDes reference clock input to a counter
// device: um-25k CABGA381
module top(input clk, input refp, refn, input d, output reg [3:0] c, output reg q);
	initial begin c = 0; q = 0; end
	wire o;
	(* LOC = "EXTREF0" *) EXTREFB #(.REFCK_PWDNB("0b1"), .REFCK_RTERM("0b1"), .REFCK_DCBIAS_EN("0b0")) u (.REFCLKP(refp), .REFCLKN(refn), .REFCLKO(o));
	always @(posedge o) c <= c + 1;
	always @(posedge clk) q <= d ^ c[0];
endmodule
