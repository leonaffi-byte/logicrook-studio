// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [8:0] a0, a1, a2, a3, b0, b1, b2, b3; reg [53:0] c; wire [53:0] z;
	always @(posedge clk) begin a0 <= {din, load}; a1 <= a0 ^ 9'h0a5; a2 <= {a1[3:0], a1[8:4]}; a3 <= a2; b0 <= {cidx, din[5:0]}; b1 <= b0 ^ {a0[4:0], 4'h3}; b2 <= b1;
		b3 <= b2 ^ 9'h1c3; c <= {c[45:0], din}; dout <= z[53:38] ^ z[15:0] ^ z[31:16]; end
	MULTADDSUB9X9WIDE #(.REGINPUTAB0("REGISTER"), .REGINPUTAB1("BYPASS"), .REGINPUTAB2("REGISTER"), .REGINPUTAB3("REGISTER"), .REGINPUTC("REGISTER"),
		.REGADDSUB("REGISTER"), .REGLOADC("REGISTER"), .REGLOADC2("REGISTER"), .REGPIPELINE("REGISTER"), .REGOUTPUT("REGISTER"), .RESETMODE("SYNC")) m (
		.A0(a0), .B0(b0), .A1(a1), .B1(b1), .A2(a2), .B2(b2), .A3(a3), .B3(b3), .C(c), .CLK(clk), .CEA0A1(load), .CEA2A3(1'b1), .RSTA0A1(rst), .RSTA2A3(1'b0),
		.CEB0B1(1'b1), .CEB2B3(din[7]), .RSTB0B1(1'b0), .RSTB2B3(rst), .CEC(din[6]), .RSTC(1'b0), .CECTRL(1'b1), .RSTCTRL(1'b0), .SIGNED(cidx[2]), .RSTPIPE(rst),
		.CEPIPE(1'b1), .RSTOUT(rst), .CEOUT(din[5]), .LOADC(cidx[1]), .ADDSUB({cidx[0], din[4], cidx[1], din[3]}), .Z(z));
endmodule
`ifndef SYNTHESIS
module MULTADDSUB9X9WIDE(input [8:0] A0, B0, A1, B1, A2, B2, A3, B3, input [53:0] C, input CLK, CEA0A1, CEA2A3, RSTA0A1, RSTA2A3, CEB0B1, CEB2B3, RSTB0B1, RSTB2B3,
	input CEC, RSTC, CECTRL, RSTCTRL, SIGNED, RSTPIPE, CEPIPE, RSTOUT, CEOUT, LOADC, input [3:0] ADDSUB, output reg [53:0] Z = 0);
	parameter REGINPUTAB0 = "", REGINPUTAB1 = "", REGINPUTAB2 = "", REGINPUTAB3 = "", REGINPUTC = "", REGADDSUB = "", REGLOADC = "", REGLOADC2 = "", REGPIPELINE = "",
		REGOUTPUT = "", RESETMODE = "", GSR = "";
	// every register on but the inputs of product 1 (REGINPUTAB1 BYPASS); the sign goes with each operand
	reg [9:0] ra0 = 0, ra1 = 0, ra2 = 0, ra3 = 0, rb0 = 0, rb1 = 0, rb2 = 0, rb3 = 0; reg [17:0] p0 = 0, p1 = 0, p2 = 0, p3 = 0;
	reg [53:0] c1 = 0, c2 = 0; reg [4:0] as1 = 0, as2 = 0; reg l1 = 0, l2 = 0;
	wire [9:0] a0 = ra0, b0 = rb0, a1 = REGINPUTAB1 == "REGISTER" ? ra1 : {SIGNED, A1}, b1 = REGINPUTAB1 == "REGISTER" ? rb1 : {SIGNED, B1}, a2 = ra2, b2 = rb2, a3 = ra3, b3 = rb3;
	function [17:0] mul(input [9:0] a, b); mul = {{9{a[9] & a[8]}}, a[8:0]} * {{9{b[9] & b[8]}}, b[8:0]}; endfunction
	wire sg = as2[4];
	wire [18:0] e0 = {sg & p0[17], p0}, e1 = {sg & p1[17], p1}, e2 = {sg & p2[17], p2}, e3 = {sg & p3[17], p3};
	wire [18:0] s0 = as2[2] ? e0 - e1 : e0 + e1, s1 = as2[3] ? e2 - e3 : e2 + e3;
	wire [53:0] x0 = {{35{sg & s0[18]}}, s0}, x1 = {{35{sg & s1[18]}}, s1};
	always @(posedge CLK) begin
		if (RSTA0A1) begin ra0 <= 0; ra1 <= 0; end else if (CEA0A1) begin ra0 <= {SIGNED, A0}; ra1 <= {SIGNED, A1}; end
		if (RSTA2A3) begin ra2 <= 0; ra3 <= 0; end else if (CEA2A3) begin ra2 <= {SIGNED, A2}; ra3 <= {SIGNED, A3}; end
		if (RSTB0B1) begin rb0 <= 0; rb1 <= 0; end else if (CEB0B1) begin rb0 <= {SIGNED, B0}; rb1 <= {SIGNED, B1}; end
		if (RSTB2B3) begin rb2 <= 0; rb3 <= 0; end else if (CEB2B3) begin rb2 <= {SIGNED, B2}; rb3 <= {SIGNED, B3}; end
		if (RSTPIPE) begin p0 <= 0; p1 <= 0; p2 <= 0; p3 <= 0; end else if (CEPIPE) begin p0 <= mul(a0, b0); p1 <= mul(a1, b1); p2 <= mul(a2, b2); p3 <= mul(a3, b3); end
		if (RSTC) begin c1 <= 0; c2 <= 0; end else if (CEC) begin c1 <= C; c2 <= c1; end
		if (RSTCTRL) begin as1 <= 0; as2 <= 0; l1 <= 0; l2 <= 0; end else if (CECTRL) begin as1 <= {SIGNED, ADDSUB}; as2 <= as1; l1 <= LOADC; l2 <= l1; end
		if (RSTOUT) Z <= 0; else if (CEOUT) Z <= (l2 ? c2 : Z) + (as2[0] ? -x1 : x1) + (as2[1] ? -x0 : x0);
	end
endmodule
`endif
