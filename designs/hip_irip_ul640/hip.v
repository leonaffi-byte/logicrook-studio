// SB_IR_IP, every input from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [17:0] sr = 0;
	wire [11:0] sig;
	reg [11:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 18'd0 : {sr[16:0], sin ^ sr[17]};
		misr <= rst ? 12'd0 : {misr[10:0], misr[11]} ^ sig;
	end
	assign q = misr[11];

	SB_IR_IP ir (.CLKI(clk), .CSI(sr[0]), .WEI(sr[1]), .EXE(sr[2]), .LEARN(sr[3]), .IRIN(sr[4]), .DENI(sr[5]), .ADRI3(sr[9]), .ADRI2(sr[8]), .ADRI1(sr[7]), .ADRI0(sr[6]), .WDATA7(sr[17]), .WDATA6(sr[16]), .WDATA5(sr[15]), .WDATA4(sr[14]), .WDATA3(sr[13]), .WDATA2(sr[12]), .WDATA1(sr[11]), .WDATA0(sr[10]),
		.IROUT(sig[0]), .BUSY(sig[1]), .DRDY(sig[2]), .ERR(sig[3]), .RDATA7(sig[11]), .RDATA6(sig[10]), .RDATA5(sig[9]), .RDATA4(sig[8]), .RDATA3(sig[7]), .RDATA2(sig[6]), .RDATA1(sig[5]), .RDATA0(sig[4]));
endmodule
