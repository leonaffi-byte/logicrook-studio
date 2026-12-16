// Convert an unsigned byte to three packed BCD digits with shift and add three.
module binary_to_bcd(
    input wire [7:0] binary,
    output wire [11:0] bcd
);
    integer i;
    reg [11:0] digits;
    always @* begin
        digits = 0;
        for (i=7; i>=0; i=i-1) begin
            if (digits[3:0] >= 5) digits[3:0] = digits[3:0] + 3;
            if (digits[7:4] >= 5) digits[7:4] = digits[7:4] + 3;
            digits = {digits[10:0], binary[i]};
        end
    end
    assign bcd = digits;
endmodule
