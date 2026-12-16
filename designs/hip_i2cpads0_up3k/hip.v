// SB_I2C core 0 with its SCL and SDA on tristate pads
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, inout scl, inout sda);
	reg [20:0] sr = 0;
	wire [11:0] sig;
	reg [11:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 21'd0 : {sr[19:0], sin ^ sr[20]};
		misr <= rst ? 12'd0 : {misr[10:0], misr[11]} ^ sig;
	end
	assign q = misr[11];

	wire scli, sdai, sclo, scloe, sdao, sdaoe;
	SB_IO #(.PIN_TYPE(6'b101001), .PULLUP(1'b0)) pscl (.PACKAGE_PIN(scl), .OUTPUT_ENABLE(scloe), .D_OUT_0(sclo), .D_IN_0(scli));
	SB_IO #(.PIN_TYPE(6'b101001), .PULLUP(1'b0)) psda (.PACKAGE_PIN(sda), .OUTPUT_ENABLE(sdaoe), .D_OUT_0(sdao), .D_IN_0(sdai));
	SB_I2C #(.I2C_SLAVE_INIT_ADDR("0b1111100001"), .BUS_ADDR74("0b0001")) i2c0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), .SBADRI7(sr[9]), .SBADRI6(sr[8]), .SBADRI5(sr[7]), .SBADRI4(sr[6]), .SBADRI3(sr[5]), .SBADRI2(sr[4]), .SBADRI1(sr[3]), .SBADRI0(sr[2]), .SBDATI7(sr[17]), .SBDATI6(sr[16]), .SBDATI5(sr[15]), .SBDATI4(sr[14]), .SBDATI3(sr[13]), .SBDATI2(sr[12]), .SBDATI1(sr[11]), .SBDATI0(sr[10]), .SCLI(scli), .SDAI(sdai), .SBDATO7(sig[7]), .SBDATO6(sig[6]), .SBDATO5(sig[5]), .SBDATO4(sig[4]), .SBDATO3(sig[3]), .SBDATO2(sig[2]), .SBDATO1(sig[1]), .SBDATO0(sig[0]),
		.SBACKO(sig[8]), .I2CIRQ(sig[9]), .I2CWKUP(sig[10]), .SCLO(sclo), .SCLOE(scloe), .SDAO(sdao), .SDAOE(sdaoe));
	assign sig[11] = sclo ^ scloe ^ sdao ^ sdaoe;
endmodule
