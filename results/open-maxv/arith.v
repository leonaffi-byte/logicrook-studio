// Carry chains and clock enables: adder, subtracter, comparator, counters.
module arith(input clk, rst_n, en, load_n, add,
             input [7:0] a, b,
             output reg [7:0] acc, output reg [11:0] count,
             output [7:0] diff, output less, carry, output reg [4:0] slow);
  reg [23:0] wide = 0;
  wire [8:0] sum = acc + a + add;
  assign carry = sum[8];
  assign diff = a - b;
  assign less = $signed(a) < $signed(b);
  initial acc = 0;
  initial count = 12'hff0;
  initial slow = 0;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) acc <= 0;
    else if (en) acc <= sum[7:0];
  always @(posedge clk) if (!load_n) count <= count - 3;
  always @(posedge clk) begin
    wide <= wide + {a, b};
    if (wide[4]) slow <= slow + wide[23];
  end
endmodule
