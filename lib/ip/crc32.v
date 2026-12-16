// CRC-32/ISO-HDLC byte update. Seed 0xffffffff. Final XOR 0xffffffff.
module crc32(
    input wire [31:0] crc_in,
    input wire [7:0] data_in,
    output wire [31:0] crc_out
);
    reg [31:0] state;
    integer i;
    always @* begin
        state = crc_in ^ data_in;
        for (i=0; i<8; i=i+1)
            state = (state >> 1) ^ (state[0] ? 32'hedb88320 : 32'd0);
    end
    assign crc_out = state;
endmodule
