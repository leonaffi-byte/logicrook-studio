// Decode a 4 KiB aligned window. Word index selects a register. Require aligned accesses.
module address_decoder(
    input wire [31:0] address,
    input wire [19:0] base_page,
    output wire hit,
    output wire [9:0] index_out
);
    assign hit = address[31:12] == base_page && address[1:0] == 0;
    assign index_out = address[11:2];
endmodule
