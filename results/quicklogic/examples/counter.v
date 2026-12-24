// EOS S3 PD64. External clock and reset, four outputs.
module counter (input wire clk, input wire rst, input wire en, output reg [3:0] q);
  always @(posedge clk or posedge rst)
    if (rst) q <= 4'd0;
    else if (en) q <= q + 4'd1;
endmodule
