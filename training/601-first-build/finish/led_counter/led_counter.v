module led_counter(
    input  clk,
    input  rst,
    output [3:0] led
);
    reg [11:0] count;

    always @(posedge clk) begin
        if (rst)
            count <= 12'd0;
        else
            count <= count + 12'd1;
    end

    assign led = count[11:8];
endmodule
