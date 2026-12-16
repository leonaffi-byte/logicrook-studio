// CCU2C: an 8-bit adder with carry in and out from a direct chain, INJECT1 both ways
module top(input clk, input [7:0] a, b, input ci, output [7:0] s, output co, output reg q);
	initial q = 0;
	wire [4:0] c;
	CCU2C #(.INIT0(16'h1000), .INIT1(16'h1000), .INJECT1_0("YES"), .INJECT1_1("NO")) c0 (.A0(ci), .B0(ci), .C0(1'b0), .D0(1'b1), .A1(1'b0), .B1(1'b0), .C1(1'b0), .D1(1'b1), .CIN(1'b0), .COUT(c[0]));
	genvar i;
	generate for (i = 0; i < 4; i = i + 1) begin : g
		CCU2C #(.INIT0(16'h9666), .INIT1(16'h9666), .INJECT1_0("NO"), .INJECT1_1("NO")) x (.A0(a[2*i]), .B0(b[2*i]), .C0(1'b0), .D0(1'b1), .A1(a[2*i+1]), .B1(b[2*i+1]), .C1(1'b0), .D1(1'b1), .CIN(c[i]), .COUT(c[i+1]), .S0(s[2*i]), .S1(s[2*i+1]));
	end endgenerate
	assign co = c[4];
	always @(posedge clk) q <= ^s;
endmodule
