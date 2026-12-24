// Reusable 8-bit synchronous counter core with enable and active-high reset.
module counter_core(
  input wire clk,
  input wire rst,
  input wire en,
  output reg [7:0] q
);
  always @(posedge clk) begin
    if (rst)
      q <= 8'h00;
    else if (en)
      q <= q + 8'd1;
  end
endmodule
