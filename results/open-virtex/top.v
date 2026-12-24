// Counter with enable and reset, a pattern register with asynchronous reset, and a bidirectional pin.
module top(input clk, input rst, input en, input [3:0] step, inout io,
           output reg [7:0] count, output reg [3:0] ring, output seen);
  reg out = 0;
  initial begin count = 0; ring = 4'b0001; end
  always @(posedge clk) if (rst) count <= 0; else if (en) count <= count + step;
  always @(posedge clk or posedge rst) if (rst) ring <= 4'b0001; else ring <= {ring[2:0], ring[3]};
  always @(posedge clk) out <= count[7];
  assign io = out ? ring[0] : 1'bz;
  assign seen = io & en;
endmodule
