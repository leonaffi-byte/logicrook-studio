// a DDR memory byte group (the DDRDLLA on the DQSBUFM's ECLK, as the vendor flow requires): DDRDLLA, DQSBUFM, IDDRX2DQA, ODDRX2DQA, TSHX2DQA, ODDRX2DQSB, TSHX2DQSA, in the DQS group of pad N1 (iodb: LDQS32) on the left side
// pin: dqs N1
// pin: dq  L4
// pin: clk M1
module top(input clk, input rst, stop, input [3:0] d, input [1:0] t, input [1:0] rd, input [2:0] rs, output lock, valid, burst, inout dqs, inout dq, output reg [3:0] q);
	initial q = 0;
	wire eclk, sclk, ddrdel, dqsi, dqs_o, dqs_t, dq_i, dq_o, dq_t, dqsr90, dqsw, dqsw270;
	wire [2:0] rp, wp; wire [3:0] w; wire qwl;
	reg [3:0] rr = 0; reg [1:0] rt = 0;
	ECLKSYNCB s (.ECLKI(clk), .STOP(stop), .ECLKO(eclk));
	CLKDIVF #(.DIV("2.0")) c (.CLKI(eclk), .RST(rst), .ALIGNWD(1'b0), .CDIVX(sclk));
	DDRDLLA #(.FORCE_MAX_DELAY("NO")) dll (.CLK(eclk), .RST(rst), .UDDCNTLN(1'b1), .FREEZE(1'b0), .LOCK(lock), .DDRDEL(ddrdel));
	DQSBUFM #(.DQS_LI_DEL_ADJ("PLUS"), .DQS_LI_DEL_VAL(4), .DQS_LO_DEL_ADJ("MINUS"), .DQS_LO_DEL_VAL(2)) b (.DQSI(dqsi), .READ1(rd[1]), .READ0(rd[0]), .READCLKSEL2(rs[2]), .READCLKSEL1(rs[1]), .READCLKSEL0(rs[0]), .DDRDEL(ddrdel), .ECLK(eclk), .SCLK(sclk), .RST(rst), .DYNDELAY7(1'b0), .DYNDELAY6(1'b0), .DYNDELAY5(1'b0), .DYNDELAY4(1'b0), .DYNDELAY3(1'b0), .DYNDELAY2(1'b0), .DYNDELAY1(1'b0), .DYNDELAY0(1'b0), .PAUSE(1'b0), .RDLOADN(1'b1), .RDMOVE(1'b0), .RDDIRECTION(1'b0), .WRLOADN(1'b1), .WRMOVE(1'b0), .WRDIRECTION(1'b0), .DQSR90(dqsr90), .DQSW(dqsw), .DQSW270(dqsw270), .RDPNTR2(rp[2]), .RDPNTR1(rp[1]), .RDPNTR0(rp[0]), .WRPNTR2(wp[2]), .WRPNTR1(wp[1]), .WRPNTR0(wp[0]), .DATAVALID(valid), .BURSTDET(burst));
	BB bq (.I(dqs_o), .T(dqs_t), .O(dqsi), .B(dqs));
	BB bd (.I(dq_o), .T(dq_t), .O(dq_i), .B(dq));
	IDDRX2DQA #(.GSR("DISABLED")) i (.D(dq_i), .DQSR90(dqsr90), .ECLK(eclk), .SCLK(sclk), .RST(rst), .RDPNTR2(rp[2]), .RDPNTR1(rp[1]), .RDPNTR0(rp[0]), .WRPNTR2(wp[2]), .WRPNTR1(wp[1]), .WRPNTR0(wp[0]), .Q0(w[0]), .Q1(w[1]), .Q2(w[2]), .Q3(w[3]), .QWL(qwl));
	ODDRX2DQA #(.GSR("DISABLED")) o (.D0(rr[0]), .D1(rr[1]), .D2(rr[2]), .D3(rr[3]), .DQSW270(dqsw270), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(dq_o));
	TSHX2DQA #(.GSR("DISABLED")) ot (.T0(rt[0]), .T1(rt[1]), .DQSW270(dqsw270), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(dq_t));
	ODDRX2DQSB #(.GSR("DISABLED")) qo (.D0(rr[0]), .D1(rr[1]), .D2(rr[2]), .D3(rr[3]), .DQSW(dqsw), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(dqs_o));
	TSHX2DQSA #(.GSR("DISABLED")) qt (.T0(rt[0]), .T1(rt[1]), .DQSW(dqsw), .ECLK(eclk), .SCLK(sclk), .RST(rst), .Q(dqs_t));
	always @(posedge sclk) begin rr <= d; rt <= t; q <= w; end
endmodule
