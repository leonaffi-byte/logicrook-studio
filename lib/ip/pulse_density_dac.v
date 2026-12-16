// First-order pulse-density modulator for unsigned 12-bit samples.
module pulse_density_dac(
    input wire clk,
    input wire rst,
    input wire [11:0] sample,
    output reg bit_out
);
    reg [11:0] error;
    always @(posedge clk) begin
        if (rst) begin
            bit_out <= 0;
            error <= 0;
        end else begin
            {bit_out, error} <= {1'b0,error} + sample;
        end
    end
endmodule
