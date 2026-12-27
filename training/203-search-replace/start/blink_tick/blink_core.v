module blink_core (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output reg  led
);
    always @(posedge clk) begin
        if (rst)
            led <= 1'b0;
        else if (en)
            led <= ~led;
    end
endmodule
