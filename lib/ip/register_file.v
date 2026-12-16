// Four 16-bit registers. Synchronous read with write forwarding on collisions.
module register_file(
    input wire clk,
    input wire rst,
    input wire we,
    input wire [1:0] wa,
    input wire [15:0] wd,
    input wire [1:0] ra,
    output reg [15:0] rd
);
    reg [15:0] mem [0:3];
    integer i;
    always @(posedge clk) begin
        if (rst) begin
            rd <= 0;
            for (i=0; i<4; i=i+1) mem[i] <= 0;
        end else begin
            if (we) mem[wa] <= wd;
            rd <= we && wa == ra ? wd : mem[ra];
        end
    end
endmodule
