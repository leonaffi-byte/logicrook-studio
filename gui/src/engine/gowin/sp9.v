// Zero-filled single-port BSRAM, 2048 x 9, bypass output, normal write.
// The converter requires RESET tied low and OCE tied high. In normal mode
// writing a word leaves the registered read data unchanged.
module FPGAFLOW_GW_SP9(
    input CLK, CE, OCE, RESET, WRE,
    input [2:0] BLKSEL,
    input [13:0] AD,
    input [35:0] DI,
    output reg [8:0] DO
);
    reg [8:0] ram [0:2047];
    integer i;
    initial for (i = 0; i < 2048; i = i + 1)
        ram[i] = 9'b0;
    always @(posedge CLK)
        if (CE && BLKSEL == 3'b0) begin
            if (WRE)
                ram[AD[13:3]] <= DI[8:0];
            else
                DO <= ram[AD[13:3]];
        end
endmodule
