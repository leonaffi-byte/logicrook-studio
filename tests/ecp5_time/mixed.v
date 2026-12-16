// mixed.v   what the benchmark designs do not use: two clocks with paths between them, a falling-edge flip-flop, block RAM with
// output registers and in 36-bit mode (PDPW16KD), multipliers with input, output and all registers. Only timing matters here.
module mixed(input clk1, input clk2, input d, input e, output reg q1, output reg q2);
	reg [9:0] a, b;
	reg neg, x1, x2, cross;
	wire doa, dob, dop;
	wire [2:0] pall, pin, pout;
	wire [17:0] z = 18'b0;

	DP16KD #(.DATA_WIDTH_A(18), .DATA_WIDTH_B(18), .REGMODE_A("OUTREG"), .REGMODE_B("OUTREG")) ebr (
		.CLKA(clk1), .CEA(1'b1), .OCEA(1'b1), .WEA(a[4]), .DIA0(a[0]), .ADA4(a[1]), .ADA5(a[2]), .ADA6(a[3]), .DOA0(doa),
		.CLKB(clk2), .CEB(1'b1), .OCEB(1'b1), .WEB(b[4]), .DIB0(b[0]), .ADB4(b[1]), .ADB5(b[2]), .ADB6(b[3]), .DOB0(dob));
	PDPW16KD #(.DATA_WIDTH_W(36), .DATA_WIDTH_R(36), .REGMODE("OUTREG")) pdp (
		.CLKW(clk1), .CEW(1'b1), .BE0(1'b1), .BE1(1'b1), .BE2(1'b1), .BE3(1'b1), .DI0(a[5]), .ADW0(a[6]),
		.CLKR(clk2), .CER(1'b1), .OCER(1'b1), .ADR5(b[5]), .DO0(dop));
	MULT18X18D #(.REG_INPUTA_CLK("CLK0"), .REG_INPUTB_CLK("CLK0"), .REG_OUTPUT_CLK("CLK0")) mall (.CLK0(clk1), .CE0(1'b1),
		.A0(a[0]), .A1(a[1]), .A2(a[2]), .B0(a[3]), .B1(a[4]), .B2(a[5]), .P0(pall[0]), .P1(pall[1]), .P2(pall[2]));
	MULT18X18D #(.REG_INPUTA_CLK("CLK0"), .REG_INPUTB_CLK("CLK0")) min (.CLK0(clk2), .CE0(1'b1),
		.A0(b[0]), .A1(b[1]), .A2(b[2]), .B0(b[3]), .B1(b[4]), .B2(b[5]), .P0(pin[0]), .P1(pin[1]), .P2(pin[2]));
	MULT18X18D #(.REG_OUTPUT_CLK("CLK0")) mout (.CLK0(clk2), .CE0(1'b1),
		.A0(b[6]), .A1(b[7]), .A2(b[8]), .B0(b[9]), .B1(b[0]), .B2(b[1]), .P0(pout[0]), .P1(pout[1]), .P2(pout[2]));

	always @(negedge clk1) neg <= a[8] ^ a[9];
	always @(posedge clk1) begin
		a <= {a[8:0], d};
		if (e) x1 <= 1'b0;	// reset and enable: LSR and CE endpoints
		else if (a[7]) x1 <= neg ^ doa;
		q1 <= x1 ^ ^pall;
	end
	always @(posedge clk2) begin
		b <= {b[8:0], d};
		cross <= x1 ^ a[3];	// clk1 -> clk2
		x2 <= dob ^ dop ^ cross;
		q2 <= x2 ^ ^pin ^ ^pout;
	end
endmodule
