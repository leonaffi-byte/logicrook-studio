// both SB_SPI cores, every input from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [28:0] sr = 0;
	wire [49:0] sig;
	reg [49:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 29'd0 : {sr[27:0], sin ^ sr[28]};
		misr <= rst ? 50'd0 : {misr[48:0], misr[49]} ^ sig;
	end
	assign q = misr[49];
	SB_SPI #(.BUS_ADDR74("0b0000")) spi0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), .SBADRI7(sr[9]), .SBADRI6(sr[8]), .SBADRI5(sr[7]), .SBADRI4(sr[6]), .SBADRI3(sr[5]), .SBADRI2(sr[4]), .SBADRI1(sr[3]), .SBADRI0(sr[2]), .SBDATI7(sr[17]), .SBDATI6(sr[16]), .SBDATI5(sr[15]), .SBDATI4(sr[14]), .SBDATI3(sr[13]), .SBDATI2(sr[12]), .SBDATI1(sr[11]), .SBDATI0(sr[10]),
		.MI(sr[18]), .SI(sr[19]), .SCKI(sr[20]), .SCSNI(sr[21]), .SBDATO7(sig[7]), .SBDATO6(sig[6]), .SBDATO5(sig[5]), .SBDATO4(sig[4]), .SBDATO3(sig[3]), .SBDATO2(sig[2]), .SBDATO1(sig[1]), .SBDATO0(sig[0]),
		.SBACKO(sig[8]), .SPIIRQ(sig[9]), .SPIWKUP(sig[10]), .SO(sig[11]), .SOE(sig[12]), .MO(sig[13]), .MOE(sig[14]), .SCKO(sig[15]), .SCKOE(sig[16]),
		.MCSNO3(sig[20]), .MCSNO2(sig[19]), .MCSNO1(sig[18]), .MCSNO0(sig[17]), .MCSNOE3(sig[24]), .MCSNOE2(sig[23]), .MCSNOE1(sig[22]), .MCSNOE0(sig[21]));
	SB_SPI #(.BUS_ADDR74("0b0010")) spi1 (.SBCLKI(clk), .SBRWI(sr[3]), .SBSTBI(sr[4]), .SBADRI7(sr[12]), .SBADRI6(sr[11]), .SBADRI5(sr[10]), .SBADRI4(sr[9]), .SBADRI3(sr[8]), .SBADRI2(sr[7]), .SBADRI1(sr[6]), .SBADRI0(sr[5]), .SBDATI7(sr[20]), .SBDATI6(sr[19]), .SBDATI5(sr[18]), .SBDATI4(sr[17]), .SBDATI3(sr[16]), .SBDATI2(sr[15]), .SBDATI1(sr[14]), .SBDATI0(sr[13]),
		.MI(sr[21]), .SI(sr[22]), .SCKI(sr[23]), .SCSNI(sr[24]), .SBDATO7(sig[32]), .SBDATO6(sig[31]), .SBDATO5(sig[30]), .SBDATO4(sig[29]), .SBDATO3(sig[28]), .SBDATO2(sig[27]), .SBDATO1(sig[26]), .SBDATO0(sig[25]),
		.SBACKO(sig[33]), .SPIIRQ(sig[34]), .SPIWKUP(sig[35]), .SO(sig[36]), .SOE(sig[37]), .MO(sig[38]), .MOE(sig[39]), .SCKO(sig[40]), .SCKOE(sig[41]),
		.MCSNO3(sig[45]), .MCSNO2(sig[44]), .MCSNO1(sig[43]), .MCSNO0(sig[42]), .MCSNOE3(sig[49]), .MCSNOE2(sig[48]), .MCSNOE1(sig[47]), .MCSNOE0(sig[46]));
endmodule
