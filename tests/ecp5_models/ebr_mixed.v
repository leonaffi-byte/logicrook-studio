// ebr_mixed.v (ISC): one block RAM with different port widths as Yosys infers it, for the ECP5 model tests (run.sh): writes
// 2^WL units of U bits at once, reads 2^RL units, initial contents. Macros from the case's params.vh: U, AW (address bits
// of a unit), WL, RL. Addresses pseudo-random or recently used. The read and the write never touch one word in a cycle.
module top(input clk, input [`AW-1:0] aa, ab, input [(`U << `WL) - 1:0] da, input [7:0] c, output reg [(`U << `RL) - 1:0] qb);
	localparam U = `U, WL = `WL, RL = `RL, TOPL = WL > RL ? WL : RL;
	reg [U-1:0] mem [0:(1 << `AW) - 1];
	integer i;
	initial begin
		qb = 0;
		for (i = 0; i < (1 << `AW); i = i + 1) mem[i] = (i * 32'd2654435761) >> 7;
	end
	reg [`AW-1:0] la = 0, lb = 0;
	reg [1:0] n = 0;
	always @(posedge clk) begin
		n <= n + 1;
		if (n == 0) begin la <= aa; lb <= ab; end
	end
	wire [`AW-1:0] a = c[0] & c[1] ? la : aa, b0 = c[1] ^ c[2] ? lb : ab;
	wire [`AW-1:0] b = (b0 >> TOPL) == (a >> TOPL) ? {~b0[`AW-1], b0[`AW-2:0]} : b0;
	wire we = c[3] & c[4], enb = c[0] | c[4];
	integer k, l;
	always @(posedge clk) if (we) for (k = 0; k < (1 << WL); k = k + 1) mem[(a >> WL << WL) | k] <= da[k * U +: U];
	always @(posedge clk) if (enb) for (l = 0; l < (1 << RL); l = l + 1) qb[l * U +: U] <= mem[(b >> RL << RL) | l];
endmodule
