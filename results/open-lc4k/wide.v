module top(input clk0, clk1, clk2, clk3, d, output reg [31:0] q);
    always @(posedge clk0) q[7:0] <= {q[6:0], d ^ q[7]};
    always @(posedge clk1) q[15:8] <= {q[14:8], d ^ q[15]};
    always @(posedge clk2) q[23:16] <= {q[22:16], d ^ q[23]};
    always @(posedge clk3) q[31:24] <= {q[30:24], d ^ q[31]};
endmodule
