// EOS S3 PD64. Input a[0] is unused and one output is constant.
module partial (input wire clk, input wire rst, input wire [2:0] a,
                output reg [1:0] y, output wire one);
  assign one = 1'b1;
  always @(posedge clk or posedge rst)
    if (rst) y <= 2'd0;
    else y <= {y[0], a[1] ^ a[2]};
endmodule
