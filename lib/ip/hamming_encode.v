// Hamming (7,4) with even parity in positions 1, 2 and 4.
module hamming_encode(
    input wire [3:0] data_in,
    output wire [6:0] encoded
);
    assign encoded[6:4] = data_in[3:1];
    assign encoded[3] = ^data_in[3:1];
    assign encoded[2] = data_in[0];
    assign encoded[1] = data_in[0] ^ data_in[2] ^ data_in[3];
    assign encoded[0] = data_in[0] ^ data_in[1] ^ data_in[3];
endmodule
