// 32-bit register with independent byte write enables.
module byte_write_register(
    input wire clk,
    input wire rst,
    input wire [31:0] data_in,
    input wire [3:0] enables,
    output reg [31:0] data_out
);
    integer i;
    always @(posedge clk) begin
        if (rst) begin
            data_out <= 0;
        end else begin
            for (i=0; i<4; i=i+1)
                if (enables[i]) data_out[8*i +: 8] <= data_in[8*i +: 8];
        end
    end
endmodule
