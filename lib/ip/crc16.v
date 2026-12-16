// CRC-16/IBM-3740 byte update. Seed 0xffff. Final XOR 0x0.
module crc16(
    input wire [15:0] crc_in,
    input wire [7:0] data_in,
    output wire [15:0] crc_out
);
    reg [15:0] state;
    integer i;
    always @* begin
        state = crc_in ^ {data_in,8'b0};
        for (i=0; i<8; i=i+1)
            state = (state << 1) ^ (state[15] ? 16'h1021 : 16'd0);
    end
    assign crc_out = state;
endmodule
