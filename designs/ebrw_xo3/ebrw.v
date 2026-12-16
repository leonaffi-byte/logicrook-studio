// benchmark and check design (ISC): block RAM at every width of the 8k EBR, written and read at changing addresses, with
// initial contents: x1, x2, x4, x9, x18 simple dual port, and x9 single port in read-old and read-new mode. FEW=1 leaves out
// all but x9 and x18, for the parts with 2 EBRs. The outputs are registered and xored, every read can be seen.
module ebrw #(parameter FEW = 0) (input clk, input rst, input [8:0] din, input [3:0] sel, output reg [8:0] dout);
	reg [12:0] wa = 0, ra = 0;
	wire we = sel[0];
	always @(posedge clk)
		if (rst) begin wa <= 0; ra <= 0; end
		else begin wa <= wa + 1 + din[0]; ra <= ra + 3 + sel[1]; end
	integer i;
	// x9, x18: always present
	reg [8:0] m9 [0:1023]; reg [8:0] q9 = 0;
	reg [17:0] m18 [0:511]; reg [17:0] q18 = 0;
	initial begin
		for (i = 0; i < 1024; i = i + 1) m9[i] = (i * 37 + 11) & 511;
		for (i = 0; i < 512; i = i + 1) m18[i] = (i * 1021 + 5) & 262143;
	end
	always @(posedge clk) begin
		if (we) m9[wa[9:0]] <= din;
		q9 <= m9[ra[9:0]];
		if (we) m18[wa[8:0]] <= {din, din ^ 9'h155};
		q18 <= m18[ra[8:0]];
	end
	wire [8:0] mix;
	generate if (FEW) assign mix = 0; else begin
		reg m1 [0:8191]; reg q1 = 0;
		reg [1:0] m2 [0:4095]; reg [1:0] q2 = 0;
		reg [3:0] m4 [0:2047]; reg [3:0] q4 = 0;
		reg [8:0] mo [0:1023]; reg [8:0] qo = 0;
		reg [8:0] mn [0:1023]; reg [8:0] qn = 0;
		integer j;
		initial begin
			for (j = 0; j < 8192; j = j + 1) m1[j] = (j * 5 + 1) >> 3;
			for (j = 0; j < 4096; j = j + 1) m2[j] = (j * 3 + 2) >> 1;
			for (j = 0; j < 2048; j = j + 1) m4[j] = j * 7 + 3;
			for (j = 0; j < 1024; j = j + 1) begin mo[j] = j * 11 + 7; mn[j] = j * 13 + 9; end
		end
		always @(posedge clk) begin
			if (we) m1[wa] <= din[0];
			q1 <= m1[ra];
			if (we) m2[wa[11:0]] <= din[1:0];
			q2 <= m2[ra[11:0]];
			if (we) m4[wa[10:0]] <= din[3:0];
			q4 <= m4[ra[10:0]];
			if (sel[2]) mo[ra[9:0]] <= din;	// one port: read the old value
			qo <= mo[ra[9:0]];
			if (sel[3]) begin mn[ra[9:0]] <= din; qn <= din; end	// one port: read the new value
			else qn <= mn[ra[9:0]];
		end
		assign mix = {q1, q2, q4, 2'b0} ^ qo ^ qn;
	end endgenerate
	always @(posedge clk) dout <= q9 ^ q18[8:0] ^ q18[17:9] ^ mix;
endmodule
