// carrychain.v   an N-bit adder between registers: the carry chain sets the path, 71 ps of FCI -> FCO per slice (2 bits)
module carrychain #(parameter N = 8) (input clk, input d, output reg q);
	reg [N-1:0] a, s;
	always @(posedge clk) begin
		a <= {a[N-2:0], d};
		s <= s + a;
		q <= s[N-1];
	end
endmodule
