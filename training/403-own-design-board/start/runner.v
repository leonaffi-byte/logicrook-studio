module runner(
    input  wire       sys_clk, reset,
    input  wire [7:0] dip,
    output reg  [7:0] lights
);
    localparam [7:0] START = 8'b0000_0001;
    reg [2:0] div;
    wire fast = dip[0];
    wire rev  = dip[1];
    wire step = fast ? 1'b1 : (div[1:0] == 2'd3);

    always @(posedge sys_clk) begin
        if (reset) begin
            div    <= 3'd0;
            lights <= START;
        end else begin
            div <= div + 3'd1;
            if (step) begin
                if (rev)
                    lights <= {lights[0], lights[7:1]};
                else
                    lights <= {lights[6:0], lights[7]};
            end
        end
    end
endmodule
