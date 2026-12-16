// One 20 ms frame per 20000 microsecond enables. Set width_us in microseconds and hold per frame.
module servo_pulse(
    input wire clk,
    input wire rst,
    input wire tick_us,
    input wire [14:0] width_us,
    output reg pulse
);
    reg [14:0] phase;
    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            pulse <= 0;
        end else begin
            if (tick_us) begin
                pulse <= phase < width_us;
                phase <= phase == 19999 ? 0 : phase + 1'b1;
            end
        end
    end
endmodule
