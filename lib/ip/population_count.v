// Count set bits in a 16-bit word using a tree of pairwise sums.
module population_count(
    input wire [15:0] data_in,
    output wire [4:0] ones
);
    wire [1:0] pairs [0:7];
    wire [2:0] nibbles [0:3];
    wire [3:0] halves [0:1];
    genvar i;
    generate
        for (i=0; i<8; i=i+1) assign pairs[i] = data_in[2*i] + data_in[2*i+1];
        for (i=0; i<4; i=i+1) assign nibbles[i] = pairs[2*i] + pairs[2*i+1];
        for (i=0; i<2; i=i+1) assign halves[i] = nibbles[2*i] + nibbles[2*i+1];
    endgenerate
    assign ones = halves[0] + halves[1];
endmodule
