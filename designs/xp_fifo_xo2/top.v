// FIFO8KB, x9 in and out, one clock, all four flags (thresholds low enough to be reached), output register enabled by ORE, a separate read pointer reset
module top(input clk, input [3:0] d, output [7:0] y);
reg [8:0] w = 0; reg we = 0, re = 0, rst = 0, prst = 0;
always @(posedge clk) begin w <= {w[4:0], d}; we <= d[0] | d[3]; re <= d[1] & d[2]; rst <= &d; prst <= d == 4'b0110; end	// registered: an async reset from logic would glitch
wire [17:0] q; wire ef, ff, ae, af;
FIFO8KB #(.DATA_WIDTH_W(9), .DATA_WIDTH_R(9), .REGMODE("OUTREG"), .CSDECODE_W("0b11"), .CSDECODE_R("0b11"),
	.AEPOINTER("0b00000000010010"), .AFPOINTER("0b00000001001000"), .FULLPOINTER("0b00000010010000")) f (
	.DI0(w[0]), .DI1(w[1]), .DI2(w[2]), .DI3(w[3]), .DI4(w[4]), .DI5(w[5]), .DI6(w[6]), .DI7(w[7]), .DI8(w[8]),
	.DI9(1'b0), .DI10(1'b0), .DI11(1'b0), .DI12(1'b0), .DI13(1'b0), .DI14(1'b0), .DI15(1'b0), .DI16(1'b0), .DI17(1'b0),
	.CSW0(1'b1), .CSW1(1'b1), .CSR0(1'b1), .CSR1(1'b1), .WE(we), .RE(re), .ORE(d[2]), .CLKW(clk), .CLKR(clk), .RST(rst), .RPRST(prst),
	.FULLI(1'b0), .EMPTYI(1'b0),
	.DO0(q[0]), .DO1(q[1]), .DO2(q[2]), .DO3(q[3]), .DO4(q[4]), .DO5(q[5]), .DO6(q[6]), .DO7(q[7]), .DO8(q[8]),
	.EF(ef), .FF(ff), .AEF(ae), .AFF(af));
reg [7:0] r = 0; always @(posedge clk) r <= {ef, ff, ae, af, q[3:0] ^ q[7:4] ^ {4{q[8]}}}; assign y = r;
endmodule
