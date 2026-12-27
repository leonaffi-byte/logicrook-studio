module bus_watch (
    input  wire       clk,
    output wire [7:0] led
);
    reg [7:0] count = 8'd0;
    reg [1:0] phase = 2'd0;
    reg       strobe = 1'b0;

    always @(posedge clk) begin
        count <= count + 8'd1;
        if (count == 8'hFF)
            phase <= phase + 2'd1;
        strobe <= (count[3:0] == 4'h7);
    end

    assign led = {strobe, phase, count[4:0]};
endmodule
