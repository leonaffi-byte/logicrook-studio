// every SB_RAM40_4K variant, each in another mode of width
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
	SB_RAM40_4K #(.WRITE_MODE(0), .READ_MODE(0)) ram0 (.RDATA(sig[15:0]), .RADDR(sr[10:0]), .RCLK(clk), .RCLKE(sr[11] | rst), .RE(sr[12] | rst),
		.WADDR(sr[25:15]), .WCLK(clk), .WCLKE(sr[26]), .WE(sr[27]), .WDATA(sr[43:28]), .MASK(sr[59:44]));
	SB_RAM40_4KNR #(.WRITE_MODE(1), .READ_MODE(1)) ram1 (.RDATA(sig[31:16]), .RADDR(sr[11:1]), .RCLKN(clk), .RCLKE(sr[12] | rst), .RE(sr[13] | rst),
		.WADDR(sr[26:16]), .WCLK(clk), .WCLKE(sr[27]), .WE(sr[28]), .WDATA(sr[44:29]), .MASK(sr[60:45]));
	SB_RAM40_4KNW #(.WRITE_MODE(2), .READ_MODE(2)) ram2 (.RDATA(sig[47:32]), .RADDR(sr[12:2]), .RCLK(clk), .RCLKE(sr[13] | rst), .RE(sr[14] | rst),
		.WADDR(sr[27:17]), .WCLKN(clk), .WCLKE(sr[28]), .WE(sr[29]), .WDATA(sr[45:30]), .MASK(sr[61:46]));
	SB_RAM40_4KNRNW #(.WRITE_MODE(3), .READ_MODE(3)) ram3 (.RDATA(sig[63:48]), .RADDR(sr[13:3]), .RCLKN(clk), .RCLKE(sr[14] | rst), .RE(sr[15] | rst),
		.WADDR(sr[28:18]), .WCLKN(clk), .WCLKE(sr[29]), .WE(sr[30]), .WDATA(sr[46:31]), .MASK(sr[62:47]));
endmodule
