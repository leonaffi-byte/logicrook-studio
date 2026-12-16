// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [7:0] x, y; wire [15:0] w = x * y;
	always @(posedge clk) begin x <= din; y <= {din[3:0], cidx, load}; dout <= w; end
endmodule
