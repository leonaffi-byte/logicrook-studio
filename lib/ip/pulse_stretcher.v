// Retriggerable pulse. A trigger holds the output high for four clocks.
module pulse_stretcher(
    input wire clk,
    input wire rst,
    input wire trigger,
    output reg active
);
    reg [2:0] history;
    always @(posedge clk) begin
        if (rst) begin
            history <= 0;
            active <= 0;
        end else begin
            history <= {history[1:0], trigger};
            active <= trigger | (|history);
        end
    end
endmodule
