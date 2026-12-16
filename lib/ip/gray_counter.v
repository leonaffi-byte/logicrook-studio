// Registered Gray sequence for an 8-bit modulo counter. Enable advances one code.
module gray_counter(
    input wire clk,
    input wire rst,
    input wire enable,
    output reg [7:0] gray
);
    reg [7:0] binary;
    wire [7:0] next_count = binary + 1'b1;
    always @(posedge clk) begin
        if (rst) begin
            binary <= 0;
            gray <= 0;
        end else begin
            if (enable) begin
                binary <= next_count;
                gray <= next_count ^ (next_count >> 1);
            end
        end
    end
endmodule
