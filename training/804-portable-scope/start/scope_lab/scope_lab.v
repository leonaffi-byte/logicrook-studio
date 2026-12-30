// Target: Digilent Basys 3 (OpenXC7). UART 115200 8N1. Edit the sample bus and trigger below.
module scope_lab #(parameter integer CLKS_PER_BIT=868)(
    input wire clk, output wire [15:0] led, output wire uart_tx
);
    wire sample_clk=clk;
    reg [3:0] power_on=0;
    wire rst=~&power_on;
    reg [7:0] counter;
    reg arm;
    wire busy,overrun;
    always @(posedge sample_clk) begin
        if (rst) begin
            power_on <= power_on + 1'b1;
            counter <= 0;
            arm <= 1;
        end else begin
            counter <= counter + 1'b1;
            arm <= 0;
        end
    end
    wire [15:0] activity={8'd0,counter};
    assign led=activity;
    ff_scope #(.PRE(64),.PERIOD_PS(10000),.CLKS_PER_BIT(CLKS_PER_BIT)) analyzer(
        .clk(sample_clk),.rst(rst),.arm(arm),
        .probes(counter),.trigger_mask(8'hff),.trigger_value(8'h50),
        .uart_tx(uart_tx),.busy(busy),.overrun(overrun)
    );
endmodule
