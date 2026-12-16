// Decode one ASCII hex digit. Flag invalid characters.
module ascii_hex(
    input wire [7:0] ascii,
    output wire [3:0] nibble,
    output wire valid
);
    wire digit = ascii >= 48 && ascii <= 57;
    wire [7:0] lower = ascii | 8'h20;
    wire letter = lower >= 97 && lower <= 102;
    assign valid = digit || letter;
    assign nibble = digit ? ascii - 48 : letter ? lower - 87 : 0;
endmodule
