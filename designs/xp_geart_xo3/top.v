// 7:1 output gearing on a top pad: edge clock sync with STOP in use, divider by 3.5, ODDRX71A fed from registers on the divided clock
module top(input clk, input [7:0] d, output po, output [1:0] y);
reg stop = 0, rst = 0; always @(posedge clk) begin stop <= &d[7:5]; rst <= d[7] & d[6] & ~d[5]; end	// registered: no glitches
wire e, s; ECLKSYNCA es (.ECLKI(clk), .STOP(stop), .ECLKO(e));
CLKDIVC #(.DIV("3.5")) cd (.RST(1'b0), .CLKI(e), .ALIGNWD(1'b0), .CDIVX(s));
reg [6:0] w = 0; always @(posedge s) w <= d[6:0] ^ {w[5:0], w[6]}; assign y = w[1:0];
ODDRX71A ro (.D0(w[0]), .D1(w[1]), .D2(w[2]), .D3(w[3]), .D4(w[4]), .D5(w[5]), .D6(w[6]), .ECLK(e), .SCLK(s), .RST(rst), .Q(po));
endmodule
