module blinky (
    input  wire       clk,
    input  wire       rst,
    input  wire       btn,
    output reg  [3:0] led
);
    reg [23:0] cnt;
    always @(posedge clk) begin
        if (rst) begin
            cnt <= 24'd0;
            led <= 4'd0;
        end else begin
            cnt <= cnt + 24'd1;
            led <= btn ? ~cnt[23:20] : cnt[23:20];
        end
    end
endmodule
