// GW5A-25A combinational product. Preadder, feedback, cascade and C are disabled.
// Static A and B drive the signed multiplier. Unsigned inputs need one extra bit.
(* techmap_celltype = "$mul" *)
module _fpga_gw5a_mul (A, B, Y);
    parameter A_WIDTH = 1, B_WIDTH = 1, Y_WIDTH = 1;
    parameter A_SIGNED = 0, B_SIGNED = 0;
    parameter _TECHMAP_CONSTMSK_A_ = 0, _TECHMAP_CONSTMSK_B_ = 0;
    input [A_WIDTH-1:0] A;
    input [B_WIDTH-1:0] B;
    output [Y_WIDTH-1:0] Y;

    localparam AW = A_WIDTH + !A_SIGNED;
    localparam BW = B_WIDTH + !B_SIGNED;
    wire _TECHMAP_FAIL_ = (A_SIGNED != B_SIGNED) ||
        (A_WIDTH < 8 || B_WIDTH < 8 || Y_WIDTH < 9 || Y_WIDTH > 45) ||
        (AW > 27 || BW > 27 || (AW > 18 && BW > 18)) ||
        (&_TECHMAP_CONSTMSK_A_) || (&_TECHMAP_CONSTMSK_B_);

    wire [26:0] ae = A_SIGNED ? $signed(A) : $signed({1'b0, A});
    wire [26:0] be = B_SIGNED ? $signed(B) : $signed({1'b0, B});
    wire [47:0] p;
    MULTALU27X18 #(.C_SEL(1'b0)) _TECHMAP_REPLACE_ (
        .A(BW > 18 ? be : ae), .B(BW > 18 ? ae[17:0] : be[17:0]),
        .DOUT(p), .C(48'b0), .D(26'b0), .SIA(27'b0), .CASI(48'b0),
        .ACCSEL(1'b0), .PSEL(1'b0), .ASEL(1'b0), .PADDSUB(1'b0),
        .CSEL(1'b0), .CASISEL(1'b0), .ADDSUB(2'b0),
        .CLK(2'b0), .CE(2'b0), .RESET(2'b0)
    );
    assign Y = p;
endmodule
