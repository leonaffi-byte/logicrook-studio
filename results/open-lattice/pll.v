module top(input clk, output sample);
    wire feedback, fast;
    PLL #(
        .V2I_PP_ICTRL("0b11111"), .IPI_CMPN("0b0011"), .V2I_1V_EN("ENABLED"),
        .V2I_KVCO_SEL("60"), .KP_VCO("0b00011"), .PLLPD_N("USED"), .PLLRESET_ENA("ENABLED"),
        .REF_INTEGER_MODE("ENABLED"), .REF_MMD_DIG("1"), .REF_MMD_PULS_CTL("0b0000"),
        .SEL_FBK("FBKCLK5"), .ENCLK_CLKOS5("ENABLED"), .DIVF("19"), .DELF("19"),
        .CLKMUX_FB("CMUX_CLKOS5"), .FBK_INTEGER_MODE("ENABLED"), .FBK_MASK("0b00000000"),
        .FBK_MMD_DIG("1"), .CRIPPLE("3P"), .CSET("8P"), .V2I_PP_RES("9K"),
        .IPP_CTRL("0b0110"), .IPI_CMP("0b1001"), .BW_CTL_BIAS("0b1111"), .IPP_SEL("0b0111"),
        .ENCLK_CLKOP("ENABLED"), .DIVA("9"), .PHIA("0"), .DELA("9")
    ) pll(.REFCK(clk), .PLLRESET(1'b0), .CLKOS5(feedback), .FBKCK(feedback), .CLKOP(fast));
    reg [9:0] state=0;
    always @(posedge fast) state<=state+1;
    assign sample=state[9];
endmodule
