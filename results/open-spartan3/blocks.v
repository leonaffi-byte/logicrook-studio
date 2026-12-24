// A block RAM with start contents and a multiplier. Same ports as top.v, so the same pin files fit.
module top(input clk, input rst, input en, input [3:0] step, inout io,
           output reg [7:0] count, output reg [3:0] ring, output seen);
  reg signed [17:0] wave [0:1023], sample;
  reg [9:0] at = 0;
  reg signed [25:0] product = 0;
  integer i;
  initial begin
    count = 0; ring = 0;
    for (i = 0; i < 1024; i = i + 1) wave[i] = i * (1023 - i) - 131072;
  end
  always @(posedge clk) begin
    at <= at + step + 1;
    if (en) wave[at] <= {count, at};
    sample <= wave[at];
    if (rst) product <= 0; else product <= sample * $signed({1'b0, at[3:0], step});
    {count, ring} <= product[25:14] ^ product[11:0];
  end
  assign io = en ? 1'bz : count[0];
  assign seen = io ^ ring[0];
endmodule
