// Unsigned magnitude and sign of a signed 16-bit sample, including -32768.
module absolute_magnitude(
    input wire signed [15:0] sample,
    output wire [15:0] magnitude,
    output wire negative
);
    assign negative = sample[15];
    assign magnitude = negative ? -sample : sample;
endmodule
