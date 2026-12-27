module top (
    input  wire       clk_25m,
    input  wire       rst,
    output wire       pll_locked,
    output reg  [7:0] led
);
    wire clk_50m;
    wire locked;

    sys_pll u_pll (
        .clk_in  (clk_25m),
        .reset   (rst),
        .clk_out (clk_50m),
        .locked  (locked)
    );

    assign pll_locked = locked;
    wire sys_rst = rst | ~locked;

    reg [23:0] cnt;
    always @(posedge clk_50m) begin
        if (sys_rst) begin
            cnt <= 24'd0;
            led <= 8'd0;
        end else begin
            cnt <= cnt + 24'd1;
            led <= cnt[23:16];
        end
    end
endmodule
