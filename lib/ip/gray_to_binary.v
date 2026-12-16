// Decode a 16-bit reflected Gray word with a parallel prefix XOR.
module gray_to_binary(
    input wire [15:0] gray,
    output wire [15:0] binary
);
    wire [15:0] p1 = gray ^ (gray >> 1);
    wire [15:0] p2 = p1 ^ (p1 >> 2);
    wire [15:0] p4 = p2 ^ (p2 >> 4);
    assign binary = p4 ^ (p4 >> 8);
endmodule
