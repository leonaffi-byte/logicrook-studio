// SB_SPI core 0, every input from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [25:0] sr = 0;
	wire [24:0] sig;
	reg [24:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 26'd0 : {sr[24:0], sin ^ sr[25]};
		misr <= rst ? 25'd0 : {misr[23:0], misr[24]} ^ sig;
	end
	assign q = misr[24];
	SB_SPI #(.BUS_ADDR74("0b0000")) spi0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), .SBADRI7(sr[9]), .SBADRI6(sr[8]), .SBADRI5(sr[7]), .SBADRI4(sr[6]), .SBADRI3(sr[5]), .SBADRI2(sr[4]), .SBADRI1(sr[3]), .SBADRI0(sr[2]), .SBDATI7(sr[17]), .SBDATI6(sr[16]), .SBDATI5(sr[15]), .SBDATI4(sr[14]), .SBDATI3(sr[13]), .SBDATI2(sr[12]), .SBDATI1(sr[11]), .SBDATI0(sr[10]),
		.MI(sr[18]), .SI(sr[19]), .SCKI(sr[20]), .SCSNI(sr[21]), .SBDATO7(sig[7]), .SBDATO6(sig[6]), .SBDATO5(sig[5]), .SBDATO4(sig[4]), .SBDATO3(sig[3]), .SBDATO2(sig[2]), .SBDATO1(sig[1]), .SBDATO0(sig[0]),
		.SBACKO(sig[8]), .SPIIRQ(sig[9]), .SPIWKUP(sig[10]), .SO(sig[11]), .SOE(sig[12]), .MO(sig[13]), .MOE(sig[14]), .SCKO(sig[15]), .SCKOE(sig[16]),
		.MCSNO3(sig[20]), .MCSNO2(sig[19]), .MCSNO1(sig[18]), .MCSNO0(sig[17]), .MCSNOE3(sig[24]), .MCSNOE2(sig[23]), .MCSNOE1(sig[22]), .MCSNOE0(sig[21]));
endmodule
