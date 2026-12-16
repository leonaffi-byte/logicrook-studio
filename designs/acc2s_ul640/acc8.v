// benchmark design (ISC): NCH (default 8) leaky 24-bit integrators with thresholds and a selectable readout - carry-chain heavy
module acc8 #(parameter NCH = 8) (input clk, input rst, input [7:0] din, input [2:0] sel, input [7:0] thr, output reg [NCH-1:0] hit, output reg [7:0] dout);
	reg [23:0] acc [0:NCH-1];
	reg [7:0] d [0:NCH-1];
	reg [15:0] cnt;
	integer i;
	always @(posedge clk) begin
		cnt <= rst ? 16'd0 : cnt + 16'd1;
		d[0] <= din;
		for (i = 1; i < NCH; i = i + 1)
			d[i] <= d[i - 1] + cnt[i % 8 +: 8];
		for (i = 0; i < NCH; i = i + 1) begin
			acc[i] <= rst ? 24'd0 : acc[i] + {d[i], d[i][7:0], 8'd0} - (acc[i] >> (i % 4 + 2));
			hit[i] <= acc[i][23:16] > (thr ^ ((29 * i) & 255));
		end
		dout <= acc[sel % NCH][23:16] - acc[(sel ^ 3'd5) % NCH][15:8];	// % NCH: in range for NCH < 8
	end
endmodule
