// x4 input gearing on a bottom pad: edge clock sync (STOP constant: a straight path), divider by 4 with word slip, IDDRX4B, its word registered
module top(input clk, input pi, input [1:0] d, output [7:0] y);
reg rst = 0, al = 0; always @(posedge clk) begin rst <= d[0] & d[1]; al <= d[1] & ~d[0]; end	// registered: an async reset from logic would glitch
wire e, s; ECLKSYNCA es (.ECLKI(clk), .STOP(1'b0), .ECLKO(e));
CLKDIVC #(.DIV("4.0")) cd (.RST(rst), .CLKI(e), .ALIGNWD(al), .CDIVX(s));
wire [7:0] q; IDDRX4B ri (.D(pi), .ECLK(e), .SCLK(s), .RST(rst), .ALIGNWD(al), .Q0(q[0]), .Q1(q[1]), .Q2(q[2]), .Q3(q[3]), .Q4(q[4]), .Q5(q[5]), .Q6(q[6]), .Q7(q[7]));
reg [7:0] r = 0; always @(posedge s) r <= q ^ {r[6:0], r[7]}; assign y = r;
endmodule
