// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	reg [15:0] p; wire [15:0] w = din * {load, cidx, din[3:0]};
	always @(posedge clk) if (rst) p <= 0; else p <= w;
	always @(posedge clk) dout <= p;
endmodule
