module top(
    input a,
    input b,
    input c,
    output y_hi,
    output y_lo
);
    wire f = (a & b) | (~a & c);
    assign y_hi = f;
    assign y_lo = ~f;
endmodule
