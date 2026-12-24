module top(
    input a,
    input b,
    input c,
    output y0,
    output y1
);
    assign y0 = (a & b) | (~a & c);
    assign y1 = a ^ b;
endmodule
