// Emit a byte MSB first starting on load. A new load restarts transmission.
module serializer(
    input wire clk,
    input wire rst,
    input wire [7:0] data_in,
    input wire load,
    output reg serial_out,
    output reg valid
);
    reg [6:0] shift;
    reg [2:0] remaining;
    always @(posedge clk) begin
        if (rst) begin
            remaining <= 0;
            serial_out <= 0;
            valid <= 0;
            shift <= 0;
        end else begin
            valid <= load || remaining != 0;
            if (load) begin
                {serial_out, shift} <= data_in;
                remaining <= 7;
            end else if (remaining != 0) begin
                {serial_out, shift} <= {shift,1'b0};
                remaining <= remaining - 1'b1;
            end
        end
    end
endmodule
