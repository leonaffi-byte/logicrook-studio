// ffmodes.v (ISC): flip-flop modes for the ECP5 check: negative edge, asynchronous and synchronous reset and set,
// clock enable with and without priority over reset. Pseudo-random inputs (the generic testbench); the resets r1, r2
// fire now and then and come from flip-flops (a combinational asynchronous reset could glitch, in the bitstream's
// simulation as on a chip).
module top(input clk, input [3:0] d, input [5:0] e, output reg [7:0] q);
	reg r1 = 0, r2 = 0;
	always @(posedge clk) begin r1 <= &e[2:0]; r2 <= &e[5:3]; end
	wire ce = e[1];
	reg a = 0, b = 1, c = 0, f = 1, g = 0, h = 1, i = 0, j = 0;
	always @(negedge clk) a <= d[0];	// negative edge
	always @(posedge clk or posedge r1) if (r1) b <= 1; else b <= d[1];	// asynchronous set
	always @(posedge clk or posedge r1) if (r1) c <= 0; else if (ce) c <= d[2];	// asynchronous reset, clock enable
	always @(posedge clk) if (r2) f <= 1; else f <= d[3] ^ a;	// synchronous set
	always @(posedge clk) if (r2) g <= 0; else if (ce) g <= d[0] ^ b;	// synchronous reset over clock enable
	always @(posedge clk) if (ce) begin if (r2) h <= 1; else h <= d[1] ^ c; end	// clock enable over reset
	always @(negedge clk or posedge r2) if (r2) i <= 0; else if (ce) i <= d[2] ^ f;	// negative edge, asynchronous reset
	always @(negedge clk) if (!r1) j <= d[3] ^ g; else j <= 0;	// negative edge, synchronous reset
	always @(posedge clk) q <= {j, i, h, g, f, c, b, a};
endmodule
