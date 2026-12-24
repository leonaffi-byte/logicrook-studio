module top(
    input a,
    input b,
    input c,
    input oe,
    output y0,
    output y1,
    output y2
);
    wire shared = a & b;
    assign y0 = oe ? (shared | c) : 1'bz;
    assign y1 = ~(shared | ~c);
    assign y2 = a ^ b;
endmodule
