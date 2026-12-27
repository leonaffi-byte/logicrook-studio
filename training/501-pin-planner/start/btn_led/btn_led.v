module btn_led (
    input        clk,
    input        rst,
    input        btn,
    output reg [1:0] led
);
    reg [21:0] count;

    always @(posedge clk) begin
        if (rst) begin
            count <= 22'd0;
            led   <= 2'b00;
        end else begin
            count  <= count + 22'd1;
            led[0] <= count[21];
            led[1] <= btn;
        end
    end
endmodule
