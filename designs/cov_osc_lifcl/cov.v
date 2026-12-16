// coverage design for the Nexus check (ISC), scripts/gen_nexus_cover.py
module cov (input clk, input rst, input [7:0] din, input load, input [2:0] cidx, output reg [15:0] dout);
	wire hf, lf; (* keep *) OSCA #(.HF_CLK_DIV("3"), .LF_OUTPUT_EN("ENABLED"))
		u(.HFOUTEN(load), .HFSDSCEN(1'b0), .HFCLKOUT(hf), .LFCLKOUT(lf));
	reg [7:0] a = 0, b = 0;
	always @(posedge hf) a <= a + din[0];
	always @(posedge lf) b <= b + 1;
	always @(posedge clk) dout <= {a, b};
endmodule
