// SB_SPI core 1 with SO, MO, SCK and one chip select on tristate pads, MI and SCSN on input pads
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q, inout mosi, inout miso, inout sck, output csn, input scsn);
	reg [18:0] sr = 0;
	wire [12:0] sig;
	reg [12:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 19'd0 : {sr[17:0], sin ^ sr[18]};
		misr <= rst ? 13'd0 : {misr[11:0], misr[12]} ^ sig;
	end
	assign q = misr[12];

	wire so, soe, mo, moe, scko, sckoe, scki, cs, csoe, si, mi;
	SB_IO #(.PIN_TYPE(6'b101001)) pmo (.PACKAGE_PIN(mosi), .OUTPUT_ENABLE(moe), .D_OUT_0(mo), .D_IN_0(si));
	SB_IO #(.PIN_TYPE(6'b101001)) pso (.PACKAGE_PIN(miso), .OUTPUT_ENABLE(soe), .D_OUT_0(so), .D_IN_0(mi));
	SB_IO #(.PIN_TYPE(6'b101001)) psck (.PACKAGE_PIN(sck), .OUTPUT_ENABLE(sckoe), .D_OUT_0(scko), .D_IN_0(scki));
	SB_IO #(.PIN_TYPE(6'b011001)) pcs (.PACKAGE_PIN(csn), .D_OUT_0(cs));
	SB_SPI #(.BUS_ADDR74("0b0010")) spi0 (.SBCLKI(clk), .SBRWI(sr[0]), .SBSTBI(sr[1]), .SBADRI7(sr[9]), .SBADRI6(sr[8]), .SBADRI5(sr[7]), .SBADRI4(sr[6]), .SBADRI3(sr[5]), .SBADRI2(sr[4]), .SBADRI1(sr[3]), .SBADRI0(sr[2]), .SBDATI7(sr[17]), .SBDATI6(sr[16]), .SBDATI5(sr[15]), .SBDATI4(sr[14]), .SBDATI3(sr[13]), .SBDATI2(sr[12]), .SBDATI1(sr[11]), .SBDATI0(sr[10]), .MI(mi), .SI(si), .SCKI(scki), .SCSNI(scsn), .SBDATO7(sig[7]), .SBDATO6(sig[6]), .SBDATO5(sig[5]), .SBDATO4(sig[4]), .SBDATO3(sig[3]), .SBDATO2(sig[2]), .SBDATO1(sig[1]), .SBDATO0(sig[0]),
		.SBACKO(sig[8]), .SPIIRQ(sig[9]), .SPIWKUP(sig[10]), .SO(so), .SOE(soe), .MO(mo), .MOE(moe), .SCKO(scko), .SCKOE(sckoe), .MCSNO0(cs), .MCSNOE0(csoe));
	assign sig[12:11] = {so ^ soe ^ mo ^ moe, scko ^ sckoe ^ cs ^ csoe};
endmodule
