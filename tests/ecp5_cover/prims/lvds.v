// differential buffers, ILVDS, OLVDS: true pad in the LPF, on the banks that have them (2, 3, 6, 7 for true LVDS outputs)
// pin: a M1 LVDS
// pin: y J1 LVDS
module top(input clk, input a, an, input d, output y, yn, output reg q);
	initial q = 0;
	wire i;
	ILVDS u0 (.A(a), .AN(an), .Z(i));
	OLVDS u1 (.A(d ^ i), .Z(y), .ZN(yn));
	always @(posedge clk) q <= i;
endmodule
