module counter(
    input clk,
    input rst,
    output reg [3:0] count
);
    reg [3:0] next_val;

    always @(*) begin
        next_val = count + 4'd1;
    end

    always @(posedge clk) begin
        if (rst)
            count <= 4'd0;
        else
            count <= next_val;
    end
endmodule
