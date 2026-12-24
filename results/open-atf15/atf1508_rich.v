module top(input a, b, e, rst, set, clk, clk2, inout io_p, output reg q1, q2, q3, output y);
    reg buried;
    always @(posedge clk or negedge rst) if (!rst) q1 <= 0; else q1 <= io_p ^ a;
    always @(posedge clk2 or negedge rst) if (!rst) q2 <= 0; else q2 <= q2 ^ b;
    always @(posedge clk or posedge set) if (set) q3 <= 1; else q3 <= buried ^ a;
    always @(posedge clk or negedge rst) if (!rst) buried <= 0; else buried <= buried ^ (a & b);
    assign io_p = e ? (a ^ b) : 1'bz;
    assign y = buried ^ q1 ^ q2 ^ q3 ^ e;
endmodule
