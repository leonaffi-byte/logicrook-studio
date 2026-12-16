// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [17:0] a, b; wire [35:0] z;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c, cidx[1:0]}; b <= {din[3:0], din, cidx, load, din[1:0]}; dout <= z[35:20] ^ z[15:0]; end
	MULT18X18 m (.A(a), .B(b), .CLK(clk), .CEA(load), .RSTA(rst), .CEB(1'b1), .RSTB(1'b0), .CEOUT(1'b1), .RSTOUT(rst), .SIGNEDA(cidx[2]), .SIGNEDB(cidx[1]), .Z(z));
endmodule
`ifndef SYNTHESIS
module MULT18X18(input [17:0] A, B, input CLK, CEA, RSTA, CEB, RSTB, CEOUT, RSTOUT, SIGNEDA, SIGNEDB, output reg [35:0] Z = 0);
	parameter REGINPUTA = "REGISTER", REGINPUTB = "REGISTER", REGOUTPUT = "REGISTER", GSR = "ENABLED", RESETMODE = "SYNC";
	// the defaults: inputs (with their signs) and the product registered
	reg [18:0] ra = 0, rb = 0;
	wire [35:0] m = {{18{ra[18] & ra[17]}}, ra[17:0]} * {{18{rb[18] & rb[17]}}, rb[17:0]};
	always @(posedge CLK) begin if (RSTA) ra <= 0; else if (CEA) ra <= {SIGNEDA, A}; if (RSTB) rb <= 0; else if (CEB) rb <= {SIGNEDB, B};
		if (RSTOUT) Z <= 0; else if (CEOUT) Z <= m; end
endmodule
`endif
