// DSP inference cases for lattice_dsp_nexus: every module has clk, a 64-bit input i and a 64-bit output o
module preA (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32];
	always @(posedge clk) o <= (a + c) * b;
endmodule
module preB (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32];
	always @(posedge clk) o <= b * (a + c);
endmodule
module preSub (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32];
	always @(posedge clk) o <= (a - c) * b;
endmodule
module preSgn (input clk, input [63:0] i, output reg [63:0] o);
	wire signed [11:0] a = i[11:0], c = i[27:16], b = i[43:32];
	always @(posedge clk) o <= (a + c) * b;
endmodule
module preWrap (input clk, input [63:0] i, output reg [63:0] o);
	wire [7:0] a = i[7:0], c = i[15:8], b = i[23:16]; wire [7:0] s = a + c;
	always @(posedge clk) o <= s * b;
endmodule
module preShared (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32]; wire [16:0] s = a + c;
	always @(posedge clk) o <= {s, 47'b0} ^ (s * b);
endmodule
module preEn (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32];
	always @(posedge clk) if (i[63]) o <= (a + c) * b;
endmodule
module preRst (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32];
	always @(posedge clk) if (i[62]) o <= 0; else o <= (a + c) * b;
endmodule
module preNeg (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], c = i[31:16], b = i[47:32];
	always @(negedge clk) o <= (a + c) * b;
endmodule
module mac (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], b = i[31:16];
	initial o = 0; always @(posedge clk) o <= o[35:0] + a * b;
endmodule
module macComb (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], b = i[31:16]; wire [35:0] c = i[63:28];
	always @(posedge clk) o <= c + a * b;
endmodule
module macTrunc (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], b = i[31:16]; wire [15:0] m = a * b; wire [35:0] c = i[63:28];
	always @(posedge clk) o <= c + m;
endmodule
module macShared (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], b = i[31:16]; wire [31:0] m = a * b; wire [35:0] c = i[63:28];
	always @(posedge clk) o <= {c + m, 28'b0} ^ m;
endmodule
module macSub (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], b = i[31:16]; wire [35:0] c = i[63:28];
	always @(posedge clk) o <= c - a * b;
endmodule
module macSubA (input clk, input [63:0] i, output reg [63:0] o);
	wire [15:0] a = i[15:0], b = i[31:16]; wire [35:0] c = i[63:28];
	always @(posedge clk) o <= a * b - c;
endmodule
module macSgn (input clk, input [63:0] i, output reg [63:0] o);
	wire signed [15:0] a = i[15:0], b = i[31:16]; wire signed [35:0] c = i[63:28];
	always @(posedge clk) o <= c + a * b;
endmodule
module macMix (input clk, input [63:0] i, output reg [63:0] o);
	wire signed [15:0] a = i[15:0], b = i[31:16]; wire [35:0] c = i[63:28]; wire signed [31:0] m = a * b;
	always @(posedge clk) o <= c + m;
endmodule
module dot (input clk, input [63:0] i, output reg [63:0] o);
	wire [7:0] a0 = i[7:0], b0 = i[15:8], a1 = i[23:16], b1 = i[31:24], a2 = i[39:32], b2 = i[47:40], a3 = i[55:48], b3 = i[63:56];
	always @(posedge clk) o <= a0 * b0 + a1 * b1 + a2 * b2 + a3 * b3;
endmodule
module dotShared (input clk, input [63:0] i, output reg [63:0] o);
	wire [7:0] a0 = i[7:0], b0 = i[15:8], a1 = i[23:16], b1 = i[31:24], a2 = i[39:32], b2 = i[47:40], a3 = i[55:48], b3 = i[63:56];
	wire [15:0] m0 = a0 * b0;
	always @(posedge clk) o <= {m0 + a1 * b1 + a2 * b2 + a3 * b3, 16'b0} ^ m0;
endmodule
module dotTrunc (input clk, input [63:0] i, output reg [63:0] o);
	wire [7:0] a0 = i[7:0], b0 = i[15:8], a1 = i[23:16], b1 = i[31:24], a2 = i[39:32], b2 = i[47:40], a3 = i[55:48], b3 = i[63:56];
	wire [7:0] m0 = a0 * b0, m1 = a1 * b1, m2 = a2 * b2, m3 = a3 * b3;
	always @(posedge clk) o <= m0 + m1 + m2 + m3;
endmodule
module dotSgn (input clk, input [63:0] i, output reg [63:0] o);
	wire signed [7:0] a0 = i[7:0], b0 = i[15:8], a1 = i[23:16], b1 = i[31:24], a2 = i[39:32], b2 = i[47:40], a3 = i[55:48], b3 = i[63:56];
	always @(posedge clk) o <= a0 * b0 + a1 * b1 + a2 * b2 + a3 * b3;
endmodule
module mulRegShift (input clk, input [63:0] i, output reg [63:0] o);
	reg [17:0] x, y;
	always @(posedge clk) begin x <= i[17:0]; y <= {y[9:0], i[25:18]}; o <= x * y; end
endmodule
