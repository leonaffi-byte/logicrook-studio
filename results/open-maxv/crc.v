// Wide registered logic: a parallel CRC and a multiplier feed one checksum.
module crc #(parameter N = 1) (input clk, rst_n, input [7:0] d,
                               output reg [7:0] q);
  reg [31:0] state [0:N-1];
  reg [15:0] product;
  integer i, k;
  reg [31:0] next;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      for (k = 0; k < N; k = k + 1) state[k] <= k;
      product <= 0;
      q <= 0;
    end else begin
      for (k = 0; k < N; k = k + 1) begin
        next = state[k] ^ {k ? state[k-1][31:24] : d, 24'h0};
        for (i = 0; i < 8; i = i + 1)
          next = {next[30:0], 1'b0} ^ (next[31] ? 32'h04C11DB7 : 32'h0);
        state[k] <= next;
      end
      product <= state[0][7:0] * state[N-1][15:8];
      q <= q ^ product[15:8] ^ product[7:0] ^ state[N-1][31:24];
    end
endmodule
