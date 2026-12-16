// ISC licence, see LICENSE. Smoke test design of tests/smoke/run.sh: small, one clock, carry chain and LUT logic, every output known after reset.
module counter (input clk, input rst, input en, output reg [7:0] q, output reg tick);
	reg [15:0] lfsr;
	always @(posedge clk)
		if (rst) begin
			q <= 0;
			lfsr <= 16'hace1;
			tick <= 0;
		end else begin
			lfsr <= {lfsr[14:0], lfsr[15] ^ lfsr[13] ^ lfsr[12] ^ lfsr[10]};
			if (en)
				q <= q + lfsr[3:0];
			tick <= &q[3:0] ^ lfsr[7];
		end
endmodule
