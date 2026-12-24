module top(input clk, output led);
  reg [5:0] q = 0;
  always @(posedge clk)
    q <= {q[4:0], ~(q[5] ^ q[4])};
  assign led = q[5];
endmodule
