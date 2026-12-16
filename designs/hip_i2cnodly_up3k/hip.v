// both SB_I2C cores, every input from the fabric, SDA delays off
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [23:0] sr = 0;
	wire [29:0] sig;
	reg [29:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 24'd0 : {sr[22:0], sin ^ sr[23]};
		misr <= rst ? 30'd0 : {misr[28:0], misr[29]} ^ sig;
	end
	assign q = misr[29];
	(* SDA_INPUT_DELAYED = 0, SDA_OUTPUT_DELAYED = 0 *) SB_I2C #(.I2C_SLAVE_INIT_ADDR("0b1111100001"), .BUS_ADDR74("0b0001")) i2c0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), .SBADRI7(sr[9]), .SBADRI6(sr[8]), .SBADRI5(sr[7]), .SBADRI4(sr[6]), .SBADRI3(sr[5]), .SBADRI2(sr[4]), .SBADRI1(sr[3]), .SBADRI0(sr[2]), .SBDATI7(sr[17]), .SBDATI6(sr[16]), .SBDATI5(sr[15]), .SBDATI4(sr[14]), .SBDATI3(sr[13]), .SBDATI2(sr[12]), .SBDATI1(sr[11]), .SBDATI0(sr[10]),
		.SCLI(sr[18]), .SDAI(sr[19]), .SBDATO7(sig[7]), .SBDATO6(sig[6]), .SBDATO5(sig[5]), .SBDATO4(sig[4]), .SBDATO3(sig[3]), .SBDATO2(sig[2]), .SBDATO1(sig[1]), .SBDATO0(sig[0]),
		.SBACKO(sig[8]), .I2CIRQ(sig[9]), .I2CWKUP(sig[10]), .SCLO(sig[11]), .SCLOE(sig[12]), .SDAO(sig[13]), .SDAOE(sig[14]));
	(* SDA_INPUT_DELAYED = 0, SDA_OUTPUT_DELAYED = 0 *) SB_I2C #(.I2C_SLAVE_INIT_ADDR("0b1111100010"), .BUS_ADDR74("0b0011")) i2c1 (.SBCLKI(clk), .SBRWI(sr[3]), .SBSTBI(sr[4]), .SBADRI7(sr[12]), .SBADRI6(sr[11]), .SBADRI5(sr[10]), .SBADRI4(sr[9]), .SBADRI3(sr[8]), .SBADRI2(sr[7]), .SBADRI1(sr[6]), .SBADRI0(sr[5]), .SBDATI7(sr[20]), .SBDATI6(sr[19]), .SBDATI5(sr[18]), .SBDATI4(sr[17]), .SBDATI3(sr[16]), .SBDATI2(sr[15]), .SBDATI1(sr[14]), .SBDATI0(sr[13]),
		.SCLI(sr[21]), .SDAI(sr[22]), .SBDATO7(sig[22]), .SBDATO6(sig[21]), .SBDATO5(sig[20]), .SBDATO4(sig[19]), .SBDATO3(sig[18]), .SBDATO2(sig[17]), .SBDATO1(sig[16]), .SBDATO0(sig[15]),
		.SBACKO(sig[23]), .I2CIRQ(sig[24]), .I2CWKUP(sig[25]), .SCLO(sig[26]), .SCLOE(sig[27]), .SDAO(sig[28]), .SDAOE(sig[29]));
endmodule
