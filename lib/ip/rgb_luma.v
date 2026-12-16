// Full-range grayscale with integer weights 77, 150 and 29. Round to nearest.
module rgb_luma(
    input wire [7:0] r,
    input wire [7:0] g,
    input wire [7:0] b,
    output wire [7:0] luma
);
    wire [15:0] weighted = 77*r + 150*g + 29*b + 128;
    assign luma = weighted[15:8];
endmodule
