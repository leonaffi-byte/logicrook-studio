module shared_pin (
    input  wire clk,
    input  wire rst,
    input  wire enable,
    input  wire value,
    output wire bus
);
    reg tx_en;
    reg tx_val;

    always @(posedge clk) begin
        if (rst) begin
            tx_en  <= 1'b0;
            tx_val <= 1'b0;
        end else begin
            tx_en  <= enable;
            tx_val <= value;
        end
    end

    assign bus = tx_en ? tx_val : 1'bz;
endmodule
