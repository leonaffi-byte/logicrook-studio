module pulse_lab (
    input  wire       clk,
    output wire [7:0] led
);
    reg [7:0] count = 8'd0;
    reg [1:0] phase = 2'd0;
    reg       pulse = 1'b0;
    reg       burst = 1'b0;

    always @(posedge clk) begin
        count <= count + 8'd1;
        if (count == 8'hFF)
            phase <= phase + 2'd1;
        pulse <= (count == 8'h3F);
        burst <= (count >= 8'h40 && count < 8'h50);
    end

    assign led = {burst, pulse, phase, count[3:0]};
endmodule
