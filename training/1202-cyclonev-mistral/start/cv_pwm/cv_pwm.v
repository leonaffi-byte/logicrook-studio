// cv_pwm: Breathing LED (PWM) controller for Intel Cyclone V (DE10-Nano: 8 LEDs)
// Target: Terasic DE10-Nano (5CSEBA6U23I7 U23) at 50 MHz
module cv_pwm #(
    parameter integer STEP_BITS = 15,
    parameter integer LEDS      = 8
) (
    input  wire            clk,
    output wire [LEDS-1:0] led
);
    // Power-on reset held for 16 clock cycles after configuration.
    reg [3:0] por_cnt = 4'd0;
    wire      rst = ~&por_cnt;
    always @(posedge clk)
        if (rst) por_cnt <= por_cnt + 4'd1;

    reg [7:0]           pwm  = 8'd0;
    reg [7:0]           duty = 8'd0;
    reg                 up   = 1'b1;
    reg [STEP_BITS-1:0] step = {STEP_BITS{1'b0}};

    always @(posedge clk) begin
        if (rst) begin
            pwm  <= 8'd0;
            duty <= 8'd0;
            up   <= 1'b1;
            step <= {STEP_BITS{1'b0}};
        end else begin
            pwm  <= pwm + 8'd1;
            step <= step + 1'b1;
            if (&step) begin
                if (up && duty == 8'hFF)       up <= 1'b0;
                else if (!up && duty == 8'h00) up <= 1'b1;
                else duty <= up ? duty + 8'd1 : duty - 8'd1;
            end
        end
    end

    assign led = {LEDS{pwm < duty}};
endmodule
