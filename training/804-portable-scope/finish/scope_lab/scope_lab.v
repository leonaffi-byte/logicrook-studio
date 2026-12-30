// Target: Digilent Basys 3 (OpenXC7). Customized 8-probe ff_scope with bit-mask trigger.
module scope_lab #(parameter integer CLKS_PER_BIT=868)(
    input wire clk, output wire [15:0] led, output wire uart_tx
);
    wire sample_clk = clk;
    reg [3:0] power_on = 4'd0;
    wire rst = ~&power_on;

    // Example internal circuit: 4-bit counter, 2-bit FSM state, strobe pulse and busy flag.
    reg [3:0] count = 4'd0;
    reg [1:0] state = 2'd0;
    reg pulse = 1'b0;
    reg busy_flag = 1'b0;
    reg arm = 1'b1;
    wire busy, overrun;

    always @(posedge sample_clk) begin
        if (rst) begin
            power_on  <= power_on + 1'b1;
            count     <= 4'd0;
            state     <= 2'd0;
            pulse     <= 1'b0;
            busy_flag <= 1'b0;
            arm       <= 1'b1;
        end else begin
            arm       <= 1'b0;
            count     <= count + 4'd1;
            pulse     <= (count == 4'h9);          // high when count becomes 4'hA
            busy_flag <= (count >= 4'h8 && count <= 4'hC);
            if (count == 4'hF)
                state <= state + 2'd1;
        end
    end

    wire [7:0] probes = {busy_flag, pulse, state, count};
    assign led = {8'd0, probes};

    // Trigger on pulse == 1 (bit 6) while ignoring all other bits, with 32 pre-trigger samples.
    ff_scope #(.PRE(32), .PERIOD_PS(10000), .CLKS_PER_BIT(CLKS_PER_BIT)) analyzer(
        .clk(sample_clk), .rst(rst), .arm(arm),
        .probes(probes),
        .trigger_mask(8'b0100_0000),
        .trigger_value(8'b0100_0000),
        .uart_tx(uart_tx), .busy(busy), .overrun(overrun)
    );
endmodule
