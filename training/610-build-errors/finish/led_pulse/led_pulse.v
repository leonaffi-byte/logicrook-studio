module led_pulse (
    input            clk,
    input            rst,
    output reg [2:0] led,
    output reg       pulse
);
    reg [7:0] cnt;

    always @(posedge clk) begin
        if (rst) begin
            cnt   <= 8'd0;
            led   <= 3'd0;
            pulse <= 1'b0;
        end else begin
            cnt   <= cnt + 8'd1;
            led   <= cnt[7:5];
            pulse <= (cnt == 8'hff);
        end
    end
endmodule
