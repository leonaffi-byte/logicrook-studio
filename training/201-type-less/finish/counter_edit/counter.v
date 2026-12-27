module counter (
    input  wire       clk,
    input  wire       rst,
    input  wire       step_en,
    output reg  [7:0] val_out,
    output wire       msb_out,
    output wire       lsb_out
);
    always @(posedge clk) begin
        if (rst) begin
            val_out <= 8'd0;
        end else begin
            if (step_en) val_out <= val_out + 8'd1;
        end
    end

    assign msb_out = val_out[7];
    assign lsb_out = val_out[0];

endmodule
