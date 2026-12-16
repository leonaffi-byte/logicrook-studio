// Capture a 64-bit timebase atomically and read either half on a later clock.
module atomic_snapshot(
    input wire clk,
    input wire rst,
    input wire capture,
    input wire [63:0] counter,
    input wire high,
    output reg [31:0] data_out
);
    reg [63:0] snapshot;
    always @(posedge clk) begin
        if (rst) begin
            snapshot <= 0;
            data_out <= 0;
        end else begin
            if (capture) snapshot <= counter;
            data_out <= high ? snapshot[63:32] : snapshot[31:0];
        end
    end
endmodule
