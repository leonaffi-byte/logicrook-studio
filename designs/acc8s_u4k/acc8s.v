// benchmark design (ISC): acc8 with 8 channels behind a serial input, for packages with few pins (7 IOs)
module acc8s (input clk, input rst, input sdi, output reg [3:0] sdo);
	reg [23:0] sr;
	wire [7:0] hit;
	wire [7:0] dout;
	always @(posedge clk) begin
		sr <= {sr[22:0], sdi};
		sdo <= hit[7:4] ^ hit[3:0] ^ dout[3:0] ^ dout[7:4];
	end
	acc8 #(.NCH(8)) a (.clk(clk), .rst(rst), .din(sr[7:0]), .sel(sr[10:8]), .thr(sr[18:11]), .hit(hit), .dout(dout));
endmodule
