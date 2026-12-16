// Encode a nibble as a printable decimal or hexadecimal digit.
module hex_ascii(
    input wire [3:0] nibble,
    input wire lowercase,
    output wire [7:0] ascii
);
    assign ascii = nibble < 10 ? nibble + 48 : nibble + (lowercase ? 87 : 55);
endmodule
