module tick_gen #(
    parameter PERIOD = 12
) (
    input  wire clk,
    input  wire rst,
    output reg  clk_tick
);
    reg [7:0] cnt;

    always @(posedge clk) begin
        if (rst) begin
            cnt       <= 8'd0;
            clk_tick <= 1'b0;
        end else if (cnt == PERIOD - 1) begin
            cnt       <= 8'd0;
            clk_tick <= 1'b1;
        end else begin
            cnt       <= cnt + 8'd1;
            clk_tick <= 1'b0;
        end
    end
endmodule
