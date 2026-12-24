module gray(input wire clk, input wire [1:0] step, output wire lamp);
  reg [4:0] n = 0;
  wire [4:0] g = n ^ (n >> 1);
  always @(posedge clk) n <= n + {3'b0, step};
  assign lamp = g[4] ^ g[2] ^ g[0];
endmodule
