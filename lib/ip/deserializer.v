// Collect eight enabled bits MSB first. Pulse valid on the eighth bit.
module deserializer(
    input wire clk,
    input wire rst,
    input wire serial_in,
    input wire enable,
    output reg [7:0] data_out,
    output reg valid
);
    reg [2:0] index_in;
    reg [6:0] shift;
    always @(posedge clk) begin
        if (rst) begin
            index_in <= 0;
            shift <= 0;
            data_out <= 0;
            valid <= 0;
        end else begin
            valid <= enable && (&index_in);
            if (enable) begin
                shift <= {shift[5:0],serial_in};
                index_in <= index_in + 1'b1;
                if (&index_in) data_out <= {shift,serial_in};
            end
        end
    end
endmodule
