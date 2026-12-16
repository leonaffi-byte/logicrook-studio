// Count zeros before the most significant set bit. Return 16 on zero.
module leading_zeros(
    input wire [15:0] word_in,
    output wire [4:0] count
);
    integer i;
    reg [4:0] result;
    always @* begin
        result = 16;
        for (i=0; i<16; i=i+1)
            if (word_in[i]) result = 15-i;
    end
    assign count = result;
endmodule
