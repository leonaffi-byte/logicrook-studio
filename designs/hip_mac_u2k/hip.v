// two SB_MAC16: 16x16 multiplier with registers, two 8x8 multipliers with add and subtract
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [63:0] sr = 0;
	wire [63:0] sig;
	reg [63:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 64'd0 : {sr[62:0], sin ^ sr[63]};
		misr <= rst ? 64'd0 : {misr[62:0], misr[63]} ^ sig;
	end
	assign q = misr[63];

	SB_MAC16 #(.A_REG(1'b1), .B_REG(1'b1), .PIPELINE_16x16_MULT_REG2(1'b1), .TOPOUTPUT_SELECT(2'b11), .BOTOUTPUT_SELECT(2'b11), .A_SIGNED(1'b1), .B_SIGNED(1'b0))
		m0 (.CLK(clk), .CE(sr[63] | rst), .A(sr[15:0]), .B(sr[31:16]), .C(16'd0), .D(16'd0), .ADDSUBTOP(1'b0), .ADDSUBBOT(1'b0), .AHOLD(1'b0), .BHOLD(1'b0), .CHOLD(1'b0), .DHOLD(1'b0), .IRSTTOP(1'b0), .IRSTBOT(1'b0), .ORSTTOP(1'b0), .ORSTBOT(1'b0), .OLOADTOP(1'b0), .OLOADBOT(1'b0), .OHOLDTOP(1'b0), .OHOLDBOT(1'b0), .CI(1'b0), .ACCUMCI(1'b0), .SIGNEXTIN(1'b0), .O(sig[31:0]));
	SB_MAC16 #(.TOP_8x8_MULT_REG(1'b1), .BOT_8x8_MULT_REG(1'b1), .TOPADDSUB_UPPERINPUT(1'b1), .TOPADDSUB_LOWERINPUT(2'b10), .BOTADDSUB_UPPERINPUT(1'b1), .BOTADDSUB_LOWERINPUT(2'b10), .TOPOUTPUT_SELECT(2'b00),
		.BOTOUTPUT_SELECT(2'b00), .MODE_8x8(1'b1), .BOTADDSUB_CARRYSELECT(2'b00), .TOPADDSUB_CARRYSELECT(2'b00))
		m1 (.CLK(clk), .CE(sr[62] | rst), .A(sr[47:32]), .B(sr[61:46]), .C(sr[15:0]), .D(sr[31:16]), .ADDSUBTOP(sr[60]), .ADDSUBBOT(sr[59]), .AHOLD(1'b0), .BHOLD(1'b0), .CHOLD(1'b0), .DHOLD(1'b0), .IRSTTOP(1'b0), .IRSTBOT(1'b0), .ORSTTOP(1'b0), .ORSTBOT(1'b0), .OLOADTOP(1'b0), .OLOADBOT(1'b0), .OHOLDTOP(1'b0), .OHOLDBOT(1'b0), .CI(1'b0), .ACCUMCI(1'b0), .SIGNEXTIN(1'b0), .O(sig[63:32]));
endmodule
