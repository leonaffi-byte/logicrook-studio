// Correct one error in Hamming (7,4). Multiple errors can be miscorrected.
module hamming_decode(
    input wire [6:0] encoded,
    output wire [3:0] data_out,
    output wire [2:0] syndrome
);
    wire [6:0] fixed = encoded ^ (7'b1 << (syndrome - 1'b1));
    assign syndrome[0] = ^(encoded & 7'b1010101);
    assign syndrome[1] = ^(encoded & 7'b1100110);
    assign syndrome[2] = ^(encoded & 7'b1111000);
    assign data_out = {fixed[6:4],fixed[2]};
endmodule
