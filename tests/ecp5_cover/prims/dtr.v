// DTR: die temperature read-out, registered
module top(input clk, input start, output reg [7:0] q);
	initial q = 0;
	wire [7:0] t;
	DTR u (.STARTPULSE(start), .DTROUT7(t[7]), .DTROUT6(t[6]), .DTROUT5(t[5]), .DTROUT4(t[4]), .DTROUT3(t[3]), .DTROUT2(t[2]), .DTROUT1(t[1]), .DTROUT0(t[0]));
	always @(posedge clk) q <= t;
endmodule
