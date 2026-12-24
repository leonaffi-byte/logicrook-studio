module top(
    input a,
    input b,
    input c,
    input ce_n,
    output y0,
    output y1
);
    wire shared = a & b;
    assign y0 = ~ce_n ? (shared | c) : 1'bz;
    assign y1 = ~ce_n ? ~(shared | ~c) : 1'bz;
endmodule
