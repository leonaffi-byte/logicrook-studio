// Floor square root of an unsigned 16-bit integer using eight radix-two stages.
module integer_sqrt(
    input wire [15:0] radicand,
    output wire [7:0] root
);
    integer i;
    reg [17:0] rem, acc;
    always @* begin
        rem = 0;
        acc = 0;
        for (i=7; i>=0; i=i-1) begin
            rem = {rem[15:0], radicand[2*i +: 2]};
            acc = acc << 1;
            if (rem >= (acc << 1) + 1) begin
                rem = rem - (acc << 1) - 1;
                acc = acc + 1;
            end
        end
    end
    assign root = acc[7:0];
endmodule
