// Three synchronized 8-bit PWM channels. Output bit zero is red.
module rgb_pwm(
    input wire clk,
    input wire rst,
    input wire [7:0] red,
    input wire [7:0] green,
    input wire [7:0] blue,
    output reg [2:0] rgb
);
    reg [7:0] phase;
    always @(posedge clk) begin
        if (rst) begin
            phase <= 0;
            rgb <= 0;
        end else begin
            phase <= phase + 1'b1;
            rgb <= {phase < blue, phase < green, phase < red};
        end
    end
endmodule
