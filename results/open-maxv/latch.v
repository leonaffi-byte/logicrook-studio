// Registers with both set and clear, and latches.
module latch(input clk, input set, input clear, input en, input open, input rst_n,
             input [3:0] d, output reg [3:0] q, output reg [3:0] held,
             output reg safe, output reg flag);
  always @(posedge clk or posedge clear or posedge set)
    if (clear) q <= 0;
    else if (set) q <= 4'hf;
    else if (en) q <= d;
  always @*
    if (open) held = d;
  always @*
    if (!rst_n) safe = 0;
    else if (!open) safe = d[0] ^ d[1];
  always @(negedge clk or negedge rst_n or posedge set)
    if (!rst_n) flag <= 0;
    else if (set) flag <= 1;
    else flag <= ^d;
endmodule
