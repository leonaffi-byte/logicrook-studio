// Instantaneous squared magnitude of signed quadrature inputs.
module iq_power(
    input wire signed [11:0] i_sample,
    input wire signed [11:0] q_sample,
    output wire [23:0] power
);
    assign power = i_sample * i_sample + q_sample * q_sample;
endmodule
