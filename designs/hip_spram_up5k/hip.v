// all four SB_SPRAM256KA: written at a counter's address, read back 5 addresses behind it
// ISC licence, see LICENSE. Hard IP test design, tests/hardip/README.md. Stimulus: shift register fed from sin; every
// output of the IP has its own position in the signature register, which leaves on q.
module hip (input clk, input rst, input sin, output q);
	reg [15:0] sr = 0;
	wire [63:0] sig;
	reg [63:0] misr = 0;
	always @(posedge clk) begin
		sr <= rst ? 16'd0 : {sr[14:0], sin ^ sr[15]};
		misr <= rst ? 64'd0 : {misr[62:0], misr[63]} ^ sig;
	end
	assign q = misr[63];

	reg [14:0] cnt = 0;
	always @(posedge clk) cnt <= cnt + 1;
	wire we = cnt[0];
	wire [13:0] a = we ? cnt[14:1] : cnt[14:1] - 14'd5;
	wire [15:0] d = sr ^ cnt[14:0];
	wire cs = ~&cnt[8:5];
	wire sb = &cnt[14:11];
	wire sl = &cnt[14:12] & ~cnt[11];
	wire po = ~(&cnt[14:12] & cnt[11:10] == 2'b01);
	SB_SPRAM256KA ram0 (.ADDRESS(a), .DATAIN({d[0:0], d[15:1]}), .MASKWREN(sr[3:0] | 4'd1), .WREN(we), .CHIPSELECT(cs), .CLOCK(clk),
		.STANDBY(sb & sr[4]), .SLEEP(sl & sr[8]), .POWEROFF(po | sr[12]), .DATAOUT(sig[15:0]));
	SB_SPRAM256KA ram1 (.ADDRESS(a ^ 14'h1555), .DATAIN({d[1:0], d[15:2]}), .MASKWREN(sr[3:0] | 4'd2), .WREN(we), .CHIPSELECT(cs | sr[1]), .CLOCK(clk),
		.STANDBY(sb & sr[5]), .SLEEP(sl & sr[9]), .POWEROFF(po | sr[13]), .DATAOUT(sig[31:16]));
	SB_SPRAM256KA ram2 (.ADDRESS(~a), .DATAIN({d[2:0], d[15:3]}), .MASKWREN(sr[3:0] | 4'd4), .WREN(we), .CHIPSELECT(cs | sr[2]), .CLOCK(clk),
		.STANDBY(sb & sr[6]), .SLEEP(sl & sr[10]), .POWEROFF(po | sr[14]), .DATAOUT(sig[47:32]));
	SB_SPRAM256KA ram3 (.ADDRESS({a[6:0], a[13:7]}), .DATAIN({d[3:0], d[15:4]}), .MASKWREN(sr[3:0] | 4'd8), .WREN(we), .CHIPSELECT(cs | sr[3]), .CLOCK(clk),
		.STANDBY(sb & sr[7]), .SLEEP(sl & sr[11]), .POWEROFF(po | sr[15]), .DATAOUT(sig[63:48]));
endmodule
