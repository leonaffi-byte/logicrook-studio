// Reject an outlier by selecting the median of three unsigned samples.
module median_three(
    input wire [11:0] a,
    input wire [11:0] b,
    input wire [11:0] c,
    output wire [11:0] median
);
    wire [11:0] lo = a < b ? a : b;
    wire [11:0] hi = a > b ? a : b;
    assign median = c < lo ? lo : c > hi ? hi : c;
endmodule
