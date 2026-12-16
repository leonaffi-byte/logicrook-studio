// Decode one NRZI sample per enable. A transition is zero. Assume line starts low.
module nrzi_decoder(
    input wire clk,
    input wire rst,
    input wire level,
    input wire enable,
    output reg bit_out
);
    reg previous;
    always @(posedge clk) begin
        if (rst) begin
            previous <= 0;
            bit_out <= 0;
        end else begin
            if (enable) begin
                previous <= level;
                bit_out <= level == previous;
            end
        end
    end
endmodule
