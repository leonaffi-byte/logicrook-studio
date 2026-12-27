module wide_bus (
    input  wire       clk,
    output wire [4:0] led
);
    reg [23:0] count = 24'd0;
    reg [15:0] frame = 16'd0;
    reg        tick  = 1'b0;

    always @(posedge clk) begin
        count <= count + 24'd1;
        tick  <= (count[7:0] == 8'h3F);
        if (count[7:0] == 8'hFF)
            frame <= frame + 16'd1;
    end

    assign led = {tick, count[3:0]};
endmodule
