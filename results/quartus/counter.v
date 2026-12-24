module top(input clk, output [1:0] led);
reg [23:0] count = 0;
always @(posedge clk) count <= count + 24'd1;
assign led = count[23:22];
endmodule
