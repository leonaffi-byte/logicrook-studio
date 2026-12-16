// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] a, b; wire [17:0] z;
	always @(posedge clk) begin a <= {din, load}; b <= {cidx, din[7:2]}; dout <= z[17:2] ^ {a[6:0], b}; end
	MULT9X9 #(.REGINPUTA("REGISTER"), .REGINPUTB("REGISTER"), .REGOUTPUT("REGISTER"), .RESETMODE("SYNC")) m (.A(a), .B(b), .CLK(clk), .CEA(load), .RSTA(rst),
		.CEB(1'b1), .RSTB(1'b0), .CEOUT(1'b1), .RSTOUT(rst), .SIGNEDA(din[0]), .SIGNEDB(1'b0), .Z(z));
endmodule
`ifndef SYNTHESIS
module MULT9X9(input [8:0] A, B, input CLK, CEA, RSTA, CEB, RSTB, CEOUT, RSTOUT, SIGNEDA, SIGNEDB, output [17:0] Z);
	parameter REGINPUTA = "", REGINPUTB = "", REGOUTPUT = "", RESETMODE = "", GSR = "";
	reg [9:0] ra = 0, rb = 0; reg [17:0] rz = 0;
	wire [9:0] a = REGINPUTA == "REGISTER" ? ra : {SIGNEDA, A}, b = REGINPUTB == "REGISTER" ? rb : {SIGNEDB, B};
	wire [17:0] m = {{9{a[9] & a[8]}}, a[8:0]} * {{9{b[9] & b[8]}}, b[8:0]};
	always @(posedge CLK) begin if (RSTA) ra <= 0; else if (CEA) ra <= {SIGNEDA, A}; if (RSTB) rb <= 0; else if (CEB) rb <= {SIGNEDB, B};
		if (RSTOUT) rz <= 0; else if (CEOUT) rz <= m; end
	assign Z = REGOUTPUT == "REGISTER" ? rz : m;
endmodule
`endif
