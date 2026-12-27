// 16-bit arithmetic chain targeting 100 MHz
module sum_chain (
    input             clk,
    input             rst,
    input      [7:0]  din,
    output reg [15:0] dout
);
    reg  [15:0] a, b, c, d;
    reg  [15:0] pipe_reg;

    wire [15:0] s1  = a + b;
    wire [15:0] s2  = s1 + (s1 << 3) + c;
    wire [15:0] s3  = s2 + (s2 >> 2) + d;
    wire [15:0] mid = pipe_reg;
    wire [15:0] s4  = mid + (mid << 3);
    wire [15:0] s5  = s4 + (s4 >> 2) + (mid << 1);
    wire [15:0] s6  = s5 + (s5 >> 3);

    always @(posedge clk) begin
        if (rst) begin
            a <= 16'd0; b <= 16'd0; c <= 16'd0; d <= 16'd0;
            pipe_reg <= 16'd0;
            dout <= 16'd0;
        end else begin
            a <= {din, din ^ 8'h5a};
            b <= a + 16'h0101;
            c <= b ^ 16'h3c5a;
            d <= c + 16'h0011;
            pipe_reg <= s3;
            dout <= s6;
        end
    end
endmodule
