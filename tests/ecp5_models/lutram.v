// lutram.v (ISC): distributed RAM with initial contents as Yosys infers it (16 words, TRELLIS_DPR16X4), for the ECP5 model tests
// (run.sh): asynchronous read, writes on the rising edge or (NEG) the falling edge.
`ifdef NEG
`define EDGE negedge
`else
`define EDGE posedge
`endif
module top(input clk, input [3:0] wad, rad, input [7:0] d, input w, output reg [7:0] q, output [7:0] o);
	reg [7:0] mem [0:15];
	integer i;
	initial begin
		q = 0;
		for (i = 0; i < 16; i = i + 1) mem[i] = (i * 32'd2654435761) >> 11;
	end
	reg wr = 0;
	always @(posedge clk) wr <= w & d[0];
	reg [3:0] wa = 0, ra = 0;
	reg [7:0] dr = 0;
	always @(posedge clk) begin wa <= wad; ra <= rad; dr <= d; end
	always @(`EDGE clk) if (wr) mem[wa] <= dr;
	assign o = mem[ra];
	always @(posedge clk) q <= mem[ra];
endmodule
