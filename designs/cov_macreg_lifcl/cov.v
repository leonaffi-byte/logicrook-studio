// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [17:0] a, b; reg [53:0] c; wire [53:0] z;
	always @(posedge clk) begin a <= {din, din ^ 8'h3c, cidx[1:0]}; b <= {din[3:0], din, cidx, load, din[1:0]}; c <= {c[45:0], din}; dout <= z[53:38] ^ z[15:0] ^ z[31:16]; end
	MULTADDSUB18X18 #(.REGINPUTA("REGISTER"), .REGINPUTB("REGISTER"), .REGINPUTC("REGISTER"), .REGADDSUB("REGISTER"), .REGLOADC("REGISTER"), .REGLOADC2("REGISTER"),
		.REGCIN("REGISTER"), .REGPIPELINE("REGISTER"), .REGOUTPUT("REGISTER"), .RESETMODE("SYNC")) m (.A(a), .B(b), .C(c), .CLK(clk), .CEA(load), .RSTA(rst),
		.CEB(1'b1), .RSTB(1'b0), .CEC(din[7]), .RSTC(1'b0), .SIGNED(cidx[2]), .RSTPIPE(rst), .CEPIPE(1'b1), .RSTCTRL(1'b0), .CECTRL(1'b1), .RSTCIN(1'b0),
		.CECIN(1'b1), .LOADC(cidx[1]), .ADDSUB(cidx[0]), .Z(z), .RSTOUT(rst), .CEOUT(din[6]), .CIN(din[5]));
endmodule
`ifndef SYNTHESIS
module MULTADDSUB18X18(input [17:0] A, B, input [53:0] C, input CLK, CEA, RSTA, CEB, RSTB, CEC, RSTC, SIGNED, RSTPIPE, CEPIPE, RSTCTRL, CECTRL, RSTCIN, CECIN,
	input LOADC, ADDSUB, RSTOUT, CEOUT, CIN, output reg [53:0] Z = 0);
	parameter REGINPUTA = "", REGINPUTB = "", REGINPUTC = "", REGADDSUB = "", REGLOADC = "", REGLOADC2 = "", REGCIN = "", REGPIPELINE = "", REGOUTPUT = "", RESETMODE = "", GSR = "";
	// every register on: inputs (the sign with them), C twice, the product, add/sub with the sign twice, load twice, carry in twice, the sum
	reg [18:0] ra = 0, rb = 0; reg [53:0] c1 = 0, c2 = 0; reg [35:0] p = 0; reg [1:0] as1 = 0, as2 = 0; reg l1 = 0, l2 = 0, ci1 = 0, ci2 = 0;
	wire [35:0] m = {{18{ra[18] & ra[17]}}, ra[17:0]} * {{18{rb[18] & rb[17]}}, rb[17:0]};
	wire [53:0] me = {{18{as2[1] & p[35]}}, p};
	always @(posedge CLK) begin
		if (RSTA) ra <= 0; else if (CEA) ra <= {SIGNED, A};
		if (RSTB) rb <= 0; else if (CEB) rb <= {SIGNED, B};
		if (RSTC) begin c1 <= 0; c2 <= 0; end else if (CEC) begin c1 <= C; c2 <= c1; end
		if (RSTPIPE) p <= 0; else if (CEPIPE) p <= m;
		if (RSTCTRL) begin as1 <= 0; as2 <= 0; l1 <= 0; l2 <= 0; end else if (CECTRL) begin as1 <= {SIGNED, ADDSUB}; as2 <= as1; l1 <= LOADC; l2 <= l1; end
		if (RSTCIN) begin ci1 <= 0; ci2 <= 0; end else if (CECIN) begin ci1 <= CIN; ci2 <= ci1; end
		if (RSTOUT) Z <= 0; else if (CEOUT) Z <= (l2 ? c2 : Z) + ci2 + (as2[0] ? -me : me);
	end
endmodule
`endif
