// Count accepted bytes including the final transfer. Wrap at 65536.
module packet_length(
    input wire clk,
    input wire rst,
    input wire valid,
    input wire ready,
    input wire last,
    output reg [15:0] length,
    output reg done
);
    reg [15:0] count;
    always @(posedge clk) begin
        if (rst) begin
            length <= 0;
            done <= 0;
            count <= 0;
        end else begin
            done <= valid && ready && last;
            if (valid && ready) begin
                if (last) begin
                    length <= count + 1'b1;
                    count <= 0;
                end else count <= count + 1'b1;
            end
        end
    end
endmodule
