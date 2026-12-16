// tristate pads from behavioural Verilog ($tribuf, nextpnr makes the pad), an enable straight from a pad, an enable from a flip-flop; read back
module top(input clk, input e, input d, input [1:0] x, inout [1:0] io, output z, output reg [1:0] q);
	initial q = 0;
	reg oe = 0, dr = 0;
	assign io[0] = oe ? dr : 1'bz;
	assign io[1] = e ? d : 1'bz;
	assign z = x[0] ? x[1] : 1'bz;
	always @(posedge clk) begin
		oe <= d;
		dr <= x[0];
		q <= io;
	end
endmodule
