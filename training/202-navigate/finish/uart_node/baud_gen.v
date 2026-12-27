// Baud rate tick generator
module baud_gen #(
    parameter DIVISOR = 104
) (
    input  wire clk,
    input  wire rst,
    output reg  baud_tick
);
    reg [15:0] count;

    always @(posedge clk) begin
        if (rst) begin
            count     <= 16'd0;
            baud_tick <= 1'b0;
        end else if (count == DIVISOR - 1) begin
            count     <= 16'd0;
            baud_tick <= 1'b1;
        end else begin
            count     <= count + 16'd1;
            baud_tick <= 1'b0;
        end
    end
endmodule
