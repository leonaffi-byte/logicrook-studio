// SB_I2C core 1, every input from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [20:0] sr = 0;
	wire [14:0] sig;
	reg [14:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 21'd0 : {sr[19:0], sin ^ sr[20]};
		misr <= rst ? 15'd0 : {misr[13:0], misr[14]} ^ sig;
	end
	assign q = misr[14];
	SB_I2C #(.I2C_SLAVE_INIT_ADDR("0b1111100010"), .BUS_ADDR74("0b0011")) i2c0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), .SBADRI7(sr[9]), .SBADRI6(sr[8]), .SBADRI5(sr[7]), .SBADRI4(sr[6]), .SBADRI3(sr[5]), .SBADRI2(sr[4]), .SBADRI1(sr[3]), .SBADRI0(sr[2]), .SBDATI7(sr[17]), .SBDATI6(sr[16]), .SBDATI5(sr[15]), .SBDATI4(sr[14]), .SBDATI3(sr[13]), .SBDATI2(sr[12]), .SBDATI1(sr[11]), .SBDATI0(sr[10]),
		.SCLI(sr[18]), .SDAI(sr[19]), .SBDATO7(sig[7]), .SBDATO6(sig[6]), .SBDATO5(sig[5]), .SBDATO4(sig[4]), .SBDATO3(sig[3]), .SBDATO2(sig[2]), .SBDATO1(sig[1]), .SBDATO0(sig[0]),
		.SBACKO(sig[8]), .I2CIRQ(sig[9]), .I2CWKUP(sig[10]), .SCLO(sig[11]), .SCLOE(sig[12]), .SDAO(sig[13]), .SDAOE(sig[14]));
endmodule
