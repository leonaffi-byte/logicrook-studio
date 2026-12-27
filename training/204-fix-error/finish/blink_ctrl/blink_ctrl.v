module blink_ctrl (
    input  wire       clk,
    input  wire       rst,
    input  wire       enable,
    output reg        led,
    output reg  [7:0] pulse_cnt
);
    reg [7:0] div_cnt;

    always @(posedge clk) begin
        if (rst) begin
            div_cnt   <= 8'd0;
            pulse_cnt <= 8'd0;
            led       <= 1'b0;
        end else if (enable) begin
            if (div_cnt == 8'd99) begin
                div_cnt   <= 8'd0;
                pulse_cnt <= pulse_cnt + 8'd1;
                led       <= ~led;
            end else begin
                div_cnt <= div_cnt + 8'd1;
            end
        end
    end
endmodule
