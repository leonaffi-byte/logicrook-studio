// Rotate 32 bits left or right by a variable amount with wraparound.
module barrel_rotator(
    input wire [31:0] data_in,
    input wire [4:0] distance,
    input wire right,
    output wire [31:0] data_out
);
    assign data_out = right ? (data_in >> distance) | (data_in << (32-distance))
                             : (data_in << distance) | (data_in >> (32-distance));
endmodule
