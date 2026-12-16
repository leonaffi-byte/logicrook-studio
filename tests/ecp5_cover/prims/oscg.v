// OSCG: a counter on the internal oscillator
module top(input clk, input d, output reg [7:0] c, output reg q);
	initial begin c = 0; q = 0; end
	wire o;
	OSCG #(.DIV(4)) u (.OSC(o));
	always @(posedge o) c <= c + 1;
	always @(posedge clk) q <= d ^ c[0];
endmodule
