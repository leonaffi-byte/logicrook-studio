// Fold a 16-bit phase word into a symmetric unsigned triangle wave.
module triangle_wave(
    input wire [15:0] phase,
    output wire [14:0] amplitude
);
    assign amplitude = phase[15] ? ~phase[14:0] : phase[14:0];
endmodule
