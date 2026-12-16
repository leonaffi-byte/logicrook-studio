// Digital input model for the complementary PL clock pair. The model asserts
// high only for I=1, IB=0. Equal levels are outside the valid input contract.
// No common-mode, threshold, termination, or skew behavior is represented.
module IBUFDS(
    input wire I, IB,
    output wire O
);
    parameter DIFF_TERM = "FALSE";
    parameter IBUF_LOW_PWR = "TRUE";
    parameter IOSTANDARD = "DEFAULT";
    assign O = I & ~IB;
endmodule
