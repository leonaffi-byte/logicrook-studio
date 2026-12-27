module led_div (
    input  wire clk,
    input  wire rst,
    output wire led
);
    wire tick;

    prescaler u_pre (
        .clk  (clk),
        .rst  (rst),
        .tick (tick)
    );

    reg state;
    always @(posedge clk) begin
        if (rst)
            state <= 1'b0;
        else if (tick)
            state <= ~state;
    end

    assign led = state;
endmodule
