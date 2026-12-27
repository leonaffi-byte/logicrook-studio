`timescale 1ns/1ps

module tb_pwm;
    reg        clk = 1'b0;
    reg        rst = 1'b1;
    reg  [3:0] duty = 0;
    wire       out;

    always #10 clk = ~clk; // 50 MHz

    pwm dut (
        .clk  (clk),
        .rst  (rst),
        .duty (duty),
        .out  (out)
    );

    integer cyc;
    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_pwm);
        rst = 1'b1;
        repeat (4) @(posedge clk);
        rst = 1'b0;
        for (cyc = 0; cyc < 128; cyc = cyc + 1) begin
            duty = 4;
            if (cyc >= 64) duty = 12;
            @(posedge clk);
        end
        $display("PASS: simulation completed 128 cycles");
        $finish;
    end
endmodule
