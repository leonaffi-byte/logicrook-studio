// Fold a network-order word into a running ones-complement sum. Complement the last sum for the checksum.
module internet_checksum(
    input wire [15:0] sum_in,
    input wire [15:0] word_in,
    output wire [15:0] sum_out
);
    wire [16:0] total = sum_in + word_in;
    assign sum_out = total[15:0] + total[16];
endmodule
