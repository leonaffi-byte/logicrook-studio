// Blend unsigned bytes with a weight from 0 to 256. Round to nearest.
module linear_interpolation(
    input wire [7:0] a,
    input wire [7:0] b,
    input wire [8:0] weight,
    output wire [7:0] y
);
    wire [16:0] sum = a * (9'd256 - weight) + b * weight + 17'd128;
    assign y = sum[15:8];
endmodule
