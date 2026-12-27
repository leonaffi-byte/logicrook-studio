module counter (
    input  wire       clk,
    input  wire       rst,
    input  wire       step_en,
    output reg  [7:0] val_out,
    output wire       msb_out,
    output wire       lsb_out
);


    assign msb_out = val_out[7];

endmodule
