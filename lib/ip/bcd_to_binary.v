// Decode three packed decimal digits. Check valid before accepting output.
module bcd_to_binary(
    input wire [11:0] bcd,
    output wire [9:0] binary,
    output wire valid
);
    assign valid = bcd[11:8]<10 && bcd[7:4]<10 && bcd[3:0]<10;
    assign binary = 100*bcd[11:8] + 10*bcd[7:4] + bcd[3:0];
endmodule
