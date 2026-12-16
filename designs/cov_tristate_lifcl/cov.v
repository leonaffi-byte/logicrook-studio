// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout, inout tio);
	reg d = 0; wire oe = din[0]; assign tio = oe ? d : 1'bz;
	always @(posedge clk) begin d <= din[1]; dout <= {dout[14:0], tio}; end
endmodule
