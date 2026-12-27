module quad_demo (
    input  wire               clk,
    input  wire               rst,
    input  wire        [1:0]  ab,
    output wire signed [15:0] position,
    output wire               invalid
);
    quadrature_decoder u_dec (
        .clk      (clk),
        .rst      (rst),
        .ab       (ab),
        .position (position),
        .invalid  (invalid)
    );
endmodule
