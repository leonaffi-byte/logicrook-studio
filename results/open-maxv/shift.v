// Forty registers use four LABs. Four independent LUTs fit beside them.
module shift(input clk, rst_n, en, d, input [3:0] a,
             output q, output [3:0] flags);
  reg [39:0] pipe = 0;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) pipe <= 0;
    else if (en) pipe <= {pipe[38:0], d};
  assign q = pipe[39];
  assign flags = {^a, &a, |a, a[3] ? a[2] : a[1]};
endmodule
