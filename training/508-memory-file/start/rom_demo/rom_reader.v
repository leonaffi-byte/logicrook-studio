module rom_reader (
    input  wire        clk,
    input  wire        rst,
    output reg  [3:0]  addr,
    output reg  [15:0] data
);
    reg [15:0] rom [0:15];
    initial $readmemh("rom_init.hex", rom);

    always @(posedge clk) begin
        if (rst) begin
            addr <= 4'd0;
            data <= 16'd0;
        end else begin
            data <= rom[addr];
            addr <= addr + 4'd1;
        end
    end
endmodule
