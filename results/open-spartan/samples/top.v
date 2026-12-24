// Top-level sample design exercising multi-file Verilog synthesis and 8-bit LED output.
module top(
  input wire clk,
  input wire rst,
  input wire en,
  output wire [7:0] led
);
  counter_core u_cnt(
    .clk(clk),
    .rst(rst),
    .en(en),
    .q(led)
  );
endmodule
