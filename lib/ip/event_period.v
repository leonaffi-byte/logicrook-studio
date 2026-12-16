// Measure clocks between event strobes. Ignore the first strobe. Saturate long intervals.
module event_period(
    input wire clk,
    input wire rst,
    input wire strobe,
    output reg [15:0] period,
    output reg valid
);
    reg started;
    reg [15:0] elapsed;
    always @(posedge clk) begin
        if (rst) begin
            elapsed <= 0;
            started <= 0;
            period <= 0;
            valid <= 0;
        end else begin
            valid <= strobe && started;
            if (strobe) begin
                if (started) period <= elapsed;
                started <= 1;
                elapsed <= 1;
            end else if (!(&elapsed)) elapsed <= elapsed + 1'b1;
        end
    end
endmodule
