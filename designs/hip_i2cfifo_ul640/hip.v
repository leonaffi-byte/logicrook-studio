// both SB_I2C_FIFO cores, every input from the fabric
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [27:0] sr = 0;
	wire [49:0] sig;
	reg [49:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 28'd0 : {sr[26:0], sin ^ sr[27]};
		misr <= rst ? 50'd0 : {misr[48:0], misr[49]} ^ sig;
	end
	assign q = misr[49];
	SB_I2C_FIFO #(.I2C_SLAVE_ADDR("0b1111100001")) i2c0 (.CLKI(clk), .CSI(sr[0]), .WEI(sr[1]), .STBI(sr[2]), .ADRI3(sr[6]), .ADRI2(sr[5]), .ADRI1(sr[4]), .ADRI0(sr[3]), .DATI9(sr[16]), .DATI8(sr[15]), .DATI7(sr[14]), .DATI6(sr[13]), .DATI5(sr[12]), .DATI4(sr[11]), .DATI3(sr[10]), .DATI2(sr[9]), .DATI1(sr[8]), .DATI0(sr[7]), .SCLI(sr[17]), .SDAI(sr[18]), .FIFORST(sr[19]),
		.DATO9(sig[9]), .DATO8(sig[8]), .DATO7(sig[7]), .DATO6(sig[6]), .DATO5(sig[5]), .DATO4(sig[4]), .DATO3(sig[3]), .DATO2(sig[2]), .DATO1(sig[1]), .DATO0(sig[0]), .ACKO(sig[10]), .I2CIRQ(sig[11]), .I2CWKUP(sig[12]), .SCLO(sig[13]), .SCLOE(sig[14]), .SDAO(sig[15]), .SDAOE(sig[16]), .SRWO(sig[17]),
		.TXFIFOAEMPTY(sig[18]), .TXFIFOEMPTY(sig[19]), .TXFIFOFULL(sig[20]), .RXFIFOAFULL(sig[21]), .RXFIFOFULL(sig[22]), .RXFIFOEMPTY(sig[23]), .MRDCMPL(sig[24]));
	SB_I2C_FIFO #(.I2C_SLAVE_ADDR("0b1111100010")) i2c1 (.CLKI(clk), .CSI(sr[3]), .WEI(sr[4]), .STBI(sr[5]), .ADRI3(sr[9]), .ADRI2(sr[8]), .ADRI1(sr[7]), .ADRI0(sr[6]), .DATI9(sr[19]), .DATI8(sr[18]), .DATI7(sr[17]), .DATI6(sr[16]), .DATI5(sr[15]), .DATI4(sr[14]), .DATI3(sr[13]), .DATI2(sr[12]), .DATI1(sr[11]), .DATI0(sr[10]), .SCLI(sr[20]), .SDAI(sr[21]), .FIFORST(sr[22]),
		.DATO9(sig[34]), .DATO8(sig[33]), .DATO7(sig[32]), .DATO6(sig[31]), .DATO5(sig[30]), .DATO4(sig[29]), .DATO3(sig[28]), .DATO2(sig[27]), .DATO1(sig[26]), .DATO0(sig[25]), .ACKO(sig[35]), .I2CIRQ(sig[36]), .I2CWKUP(sig[37]), .SCLO(sig[38]), .SCLOE(sig[39]), .SDAO(sig[40]), .SDAOE(sig[41]), .SRWO(sig[42]),
		.TXFIFOAEMPTY(sig[43]), .TXFIFOEMPTY(sig[44]), .TXFIFOFULL(sig[45]), .RXFIFOAFULL(sig[46]), .RXFIFOFULL(sig[47]), .RXFIFOEMPTY(sig[48]), .MRDCMPL(sig[49]));
endmodule
