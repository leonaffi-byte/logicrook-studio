module sample_buf(
    input        clk,
    input        rst,
    input        we,
    input  [7:0] din,
    output reg [7:0] dout
);
    reg [7:0] mem [0:255];
    reg [7:0] addr;
    integer k;
    initial for (k = 0; k < 256; k = k + 1) mem[k] = 8'd0;

    always @(posedge clk) begin
        if (rst) begin
            addr <= 8'd0;
            dout <= 8'd0;
        end else begin
            if (we)
                mem[addr] <= din;
            dout <= mem[addr];
            addr <= addr + 8'd1;
        end
    end
endmodule
