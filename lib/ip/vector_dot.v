// Signed dot product of two three-component vectors with full guard bits.
module vector_dot(
    input wire signed [7:0] ax,
    input wire signed [7:0] ay,
    input wire signed [7:0] az,
    input wire signed [7:0] bx,
    input wire signed [7:0] by,
    input wire signed [7:0] bz,
    output wire signed [17:0] value
);
    assign value = ax * bx + ay * by + az * bz;
endmodule
