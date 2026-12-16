// tristate.v (ISC): pads that are both driven and read, for tristate.sh: does the check see a wrong output enable or a swapped read-back? Macros from
// params.vh: BADOE takes each enable from the next pad's enable register, a live net; BADRB swaps the read-back of pads 2 and 3, NORB reads nothing back: the pads are only ever driven or released.
module top(input clk, input [3:0] d, e, inout [3:0] io, output reg [3:0] q, r);
	initial begin q = 0; r = 0; end
	reg [3:0] dr = 0, oe = 0;
`ifdef BADOE
	wire [3:0] en = {oe[0], oe[3:1]};
`else
	wire [3:0] en = oe;
`endif
`ifdef BADRB
	wire [3:0] rb = {io[2], io[3], io[1:0]};
`else
	wire [3:0] rb = io;
`endif
	genvar i;
	generate
		for (i = 0; i < 4; i = i + 1) assign io[i] = en[i] ? dr[i] : 1'bz;
	endgenerate
	always @(posedge clk) begin
		dr <= d;
		oe <= e;
`ifdef NORB
		q <= dr;
`else
		q <= rb;
`endif
		r <= dr ^ oe;
	end
endmodule
